"""Memory-aware autoscaling of the app's processes, run by the gateway.

With `launch(replicas="auto")` the app starts as one process. When events keep
waiting while every process is busy, and the memory one more copy of the app
needs (its observed peak plus a margin) is free, the gateway asks the app's
process to start a replica. The replica is kept only if it improves sustained
throughput, and is retired when idle or when memory runs low. Real events are
never replayed to calibrate.

With GRADIO_AUTOSCALE_MIN_REPLICAS=0 the app also scales to zero: after
GRADIO_AUTOSCALE_ZERO_IDLE_SECONDS without an event its last process is
stopped, which frees its memory, and the gateway, which keeps serving the
page, starts one again for the next event (see `Pool.retire_idle` and
`Pool.wake`).

With `launch(autoscale_group="name")` the apps of a group make room for each
other: one that starts a process from zero, and finds less free memory than
its process needed before, asks idle apps of its group to scale to zero first
(see `gradio.processing.group`).
"""

from __future__ import annotations

import os
import statistics
import threading
import time
from typing import TYPE_CHECKING, Any

from gradio.processing.group import Group, GroupBusyError
from gradio.processing.memory import Memory, admission

if TYPE_CHECKING:
    from gradio.blocks import Blocks
    from gradio.processing.gateway import Link, Pool


def _setting(name: str, default: float) -> float:
    return float(os.environ.get(f"GRADIO_AUTOSCALE_{name}", default))


class Autoscaler:
    def __init__(self, pool: Pool, blocks: Blocks, group: str | None = None):
        self.pool = pool
        self.blocks = blocks
        if group and os.name == "nt":
            print("autoscale_group is not supported on Windows, so it is ignored.")
            group = None
        self.max_replicas = int(_setting("MAX_REPLICAS", 4))
        self.min_samples = 3
        self.backlog_seconds = _setting("BACKLOG_SECONDS", 0.5)
        self.idle_seconds = _setting("IDLE_SECONDS", 60)
        self.cooldown_seconds = _setting("COOLDOWN_SECONDS", 60)
        self.trial_seconds = _setting("TRIAL_SECONDS", 10)
        self.trial_events = int(_setting("TRIAL_EVENTS", 12))
        # An app in a group scales to zero unless told not to: that is how
        # it makes room for the others
        self.min_replicas = 0 if _setting("MIN_REPLICAS", 0 if group else 1) < 1 else 1
        self.reserve_fraction = _setting("RESERVE_FRACTION", 0.15)
        self.group_protect_seconds = _setting("GROUP_PROTECT_SECONDS", 30)
        self.group_wait_seconds = _setting("GROUP_WAIT_SECONDS", 120)
        self.zero_idle_seconds = _setting("ZERO_IDLE_SECONDS", 300)
        if self.min_replicas == 0 and os.name == "nt":
            print(
                "GRADIO_AUTOSCALE_MIN_REPLICAS=0 is not supported on Windows, so the "
                "app keeps one process."
            )
            self.min_replicas = 1
        pool.floor = self.min_replicas
        self.memory = Memory()
        if self.memory.telemetry_error:
            print(
                f'replicas="auto" cannot read GPU memory ({self.memory.telemetry_error}), '
                "so it will not add replicas."
            )
        self.lock = threading.RLock()
        self.samples: list[float] = []
        self.events: list[dict] = []
        self.peaks: dict[int, dict[str, int]] = {}
        self.snapshot: dict[str, Any] = {}
        self.starting = False
        self.backlog_since: float | None = None
        self.cooldown_until = 0.0
        self.last_activity = time.monotonic()
        self.trial: dict[str, Any] | None = None
        # Per process count: seconds with every process busy and events
        # waiting, and the events that finished then
        self.load: dict[int, list[float]] = {}
        self.saturated = False
        self.last_tick = time.monotonic()
        # When the app last went from no process to one
        self.started_at = time.monotonic()
        self.group: Group | None = None
        if group:
            command = pool.command or {}
            script = os.path.basename(next(iter(command.get("argv", [])[1:]), "app"))
            self.group = Group(
                group,
                f"{script} (port {getattr(blocks, 'server_port', None)})",
                self.group_status,
                self.evict,
            )
        pool.autoscaler = self

    def record(self, reason: str, **extra) -> None:
        if self.events and self.events[-1]["reason"] == reason:
            return
        self.events.append({"time": time.time(), "reason": reason, **extra})
        self.events = self.events[-100:]

    def waiting(self) -> int:
        queues = self.blocks._queue.event_queue_per_concurrency_id.values()
        return sum(len(q.queue) for q in queues)

    def finished(self, link: Link, seconds: float) -> None:
        """An event ran on `link` from its first step to its last."""
        with self.lock:
            self.last_activity = time.monotonic()
            if (
                len(self.pool.serving()) == 1
                and not self.starting
                and link.completed > 1
            ):
                # A process's first event includes its warmup
                self.samples = [*self.samples, seconds][-20:]
            if self.saturated:
                self.load.setdefault(len(self.pool.serving()), [0.0, 0])[1] += 1
                if self.trial is not None:
                    self.trial["durations"].append(seconds)

    def throughput(self, count: int) -> float | None:
        busy, events = self.load.get(count, (0.0, 0))
        return events / busy if busy > 0 and events >= 3 else None

    def judge(self, trial: dict[str, Any], count: int) -> None:
        """Keeps the newest replica if, under load, throughput improved on that
        with one process fewer, without making requests much slower."""
        throughput = self.throughput(count) or 0.0
        before = self.throughput(count - 1) or (count - 1) / trial["baseline"]
        latency = statistics.median(trial["durations"])
        self.record(
            "Replica performance observed",
            processes=count,
            throughput=throughput,
            throughput_before=before,
            median_seconds=latency,
        )
        if throughput < before * 1.1 or latency > trial["baseline"] * 2.5:
            self.retire(
                self.pool.serving()[-1],
                "Extra replica did not improve sustained throughput/latency",
            )
        else:
            self.record("Extra replica retained: throughput improved")
            self.trial = None

    def replica_added(self, link: Link) -> None:
        with self.lock:
            self.starting = False
            if len(self.pool.serving()) <= 1 or not self.samples:
                # The app's only process (after a scale to zero): nothing to compare
                self.trial = None
                self.last_activity = self.started_at = time.monotonic()
                self.record("Process started", pid=link.address["pid"])
                return
            self.trial = {"baseline": statistics.median(self.samples), "durations": []}
            self.load.pop(len(self.pool.serving()), None)
            self.record("Replica ready", pid=link.address["pid"])

    def replica_failed(self) -> None:
        with self.lock:
            self.starting = False
            self.cooldown_until = time.monotonic() + self.cooldown_seconds
            self.record("Replica failed to start")

    def replica_lost(self, link: Link) -> None:
        with self.lock:
            self.pool.expected = max(
                self.pool.expected - 1, self.pool.floor, len(self.pool.links)
            )
            if not link.draining:
                self.record("Replica exited", pid=link.address["pid"])
            self.trial = None

    def retire(self, link: Link, reason: str) -> None:
        serving = self.pool.serving()
        if not serving or link is serving[0]:
            return
        self.trial = None
        self.cooldown_until = time.monotonic() + self.cooldown_seconds
        self.record(reason, pid=link.address["pid"])
        pool = self.pool

        def drained():
            pool.remove(link)
            pool.stop_process(link)

        pool.drain(link, drained)

    def tick(self) -> None:
        with self.lock:
            links = list(self.pool.links)
            snap = self.memory.sample([link.address["pid"] for link in links])
            self.snapshot = snap
            for link in links:
                pid = link.address["pid"]
                usage = snap["processes"].get(pid, {})
                peak = self.peaks.setdefault(pid, {"ram": 0, "gpu": 0})
                peak["ram"] = max(peak["ram"], usage.get("ram", 0))
                peak["gpu"] = max(peak["gpu"], usage.get("gpu", 0))
            now = time.monotonic()
            elapsed, self.last_tick = now - self.last_tick, now
            serving = self.pool.serving()
            waiting = self.waiting()
            busy = bool(serving) and all(link.active for link in serving)
            saturated = bool(waiting) and busy and len(serving) == len(links)
            if saturated and self.saturated:
                self.load.setdefault(len(serving), [0.0, 0])[0] += elapsed
            self.saturated = saturated
            self.backlog_since = (
                (self.backlog_since or now) if waiting and busy else None
            )
            if (
                len(serving) < self.max_replicas
                and not self.starting
                and self.trial is None
                and len(serving) == len(links)
                and len(self.samples) >= self.min_samples
                and self.backlog_since is not None
                and now - self.backlog_since >= self.backlog_seconds
                and now >= self.cooldown_until
            ):
                peaks = [self.peaks.get(link.address["pid"], {}) for link in serving]
                allowed, reason = admission(
                    snap,
                    max(peak.get("ram", 0) for peak in peaks),
                    max(peak.get("gpu", 0) for peak in peaks),
                    self.reserve_fraction,
                )
                self.record(reason)
                if allowed:
                    self.starting = True
                    self.pool.expected += 1
                    self.record("Initializing replica", replicas=len(serving) + 1)
                    self.pool.start_process()
            replicas = serving[1:]
            if replicas and not self.starting:
                ram_pressure = snap["available"] < max(1024**3, snap["total"] * 0.15)
                gpu_pressure = snap.get("gpu_available", float("inf")) < max(
                    1024**3, snap.get("gpu_total", 0) * 0.15
                )
                if ram_pressure or gpu_pressure:
                    self.retire(
                        replicas[-1], "Memory reserve depleted; draining extra replica"
                    )
                    return
            busy_seconds, events = self.load.get(len(serving), (0.0, 0))
            if (
                self.trial is not None
                and busy_seconds >= self.trial_seconds
                and events >= self.trial_events
            ):
                self.judge(self.trial, len(serving))
            if (
                replicas
                and not self.starting
                and now - self.last_activity > self.idle_seconds
                and not waiting
                and not any(link.active for link in serving)
            ):
                self.retire(replicas[-1], "Idle replica retired")
            elif (
                self.min_replicas == 0
                and len(links) == 1
                and len(serving) == 1
                and not self.starting
                and self.trial is None
                and now - self.last_activity > self.zero_idle_seconds
                and not waiting
                and self.pool.retire_idle(serving[0])
            ):
                self.record("Idle: scaled to zero", pid=serving[0].address["pid"])
                print(
                    f"* No events for {self.zero_idle_seconds:g} s: stopped the app's "
                    "process. The next event starts one."
                )

    def fits(self) -> bool:
        """Whether the memory a process of the app needed so far is free now.
        True when that cannot be told, so that no app is stopped on a guess."""
        with self.lock:
            peaks = list(self.peaks.values())
        ram = max((peak["ram"] for peak in peaks), default=0)
        gpu = max((peak["gpu"] for peak in peaks), default=0)
        if ram <= 0:
            return True
        # A process that has just exited is not in a two second old sample
        self.memory.gpu = None
        snap = self.memory.sample([])
        if snap.get("error") or (
            snap["kind"] == "cuda" and "gpu_available" not in snap
        ):
            return True
        return admission(snap, ram, gpu, self.reserve_fraction)[0]

    def make_room(self, deadline: float) -> Any:
        """Before the app starts a process from zero: has idle apps of its
        group scale to zero if memory is short. Returns the group's lock, to
        close once the process has loaded (None for an app in no group), or
        raises GroupBusyError if the lock cannot be had by `deadline`."""
        if self.group is None:
            return None
        try:
            return self.group.make_room(
                self.fits, self.group_wait_seconds, self.record, deadline
            )
        except GroupBusyError as err:
            self.record("Not started: the group's lock was not free", error=str(err))
            raise

    def evictable(self) -> bool:
        """Whether the app holds memory that nothing is using: it has
        processes, none runs or awaits an event, and it did not just start."""
        links = list(self.pool.links)
        return (
            self.pool.floor == 0
            and bool(links)
            and not self.starting
            and not self.pool.waking
            and not self.waiting()
            and not any(link.active for link in links)
            and time.monotonic() - self.started_at >= self.group_protect_seconds
        )

    def group_status(self) -> dict[str, Any]:
        with self.lock:
            return {
                "app": self.group.label if self.group else None,
                "pid": os.getpid(),
                "processes": len(self.pool.links),
                "evictable": self.evictable(),
                "idle_seconds": time.monotonic() - self.last_activity,
            }

    def evict(self, app: str) -> bool:
        """Another app of the group needs memory: stops this app's processes
        if it is idle, and returns once they have exited."""
        with self.lock:
            if not self.evictable():
                return False
            # Replicas first: the launching process stops them, then itself
            stopped = 0
            for link in reversed(list(self.pool.links)):
                if not self.pool.retire_idle(link):
                    break
                stopped += 1
            if not stopped:
                return False
            self.trial = None
            self.record("Scaled to zero to make room for an app of the group", app=app)
            print(
                f"* {app or 'An app of the group'} needs memory and this app was "
                "idle: stopped its "
                f"process{'es' if stopped > 1 else ''}. The next event starts one."
            )
        deadline = time.monotonic() + 15
        while self.pool.leaving and time.monotonic() < deadline:
            time.sleep(0.05)
        return True

    def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception as err:  # noqa: BLE001 -- keep serving without scaling
                self.record(
                    "Telemetry failed; expansion disabled for this sample",
                    error=str(err),
                )
            time.sleep(0.25)

    def start(self) -> None:
        if self.group is not None:
            try:
                self.group.start()
            except OSError as err:
                print(f"autoscale_group could not be set up ({err}), so it is off.")
                self.group = None
        threading.Thread(target=self.run, daemon=True, name="gradio-autoscaler").start()

    def status(self) -> dict[str, Any]:
        with self.lock:
            return {
                "max_replicas": self.max_replicas,
                "min_replicas": self.min_replicas,
                "group": self.group.name if self.group else None,
                "waiting": self.waiting(),
                "trial_pending": self.trial is not None,
                "baseline_seconds": statistics.median(self.samples)
                if self.samples
                else None,
                "memory": self.snapshot,
                "peaks": self.peaks,
                "events": list(self.events),
            }
