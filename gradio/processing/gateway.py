"""The gateway process of the process executor: HTTP, the queue, SSE and files.

It never imports the app, and it does not rebuild it either. The app's
process sends what the gateway serves as data: its config, its API info and
its theme. The gateway turns the config's dependencies into an event table
for its queue, whose inputs and outputs are only ids (`AppBlock`), and
forwards "run event N" to one of the app's processes, which runs it, with
preprocessing, postprocessing and every component's logic.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import itertools
import json
import os
import pickle
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response

from gradio.processing import protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from gradio import route_utils
    from gradio.blocks import BlockFunction, Blocks
    from gradio.data_classes import PredictBodyInternal
    from gradio.routes import App

# How long a close waits for the app's process before the queue ends the event
CLOSE_STREAM_TIMEOUT = 5
# How long a request waits for an app process to start, after a scale to zero
WAKE_TIMEOUT = 300


class Link:
    """The connection to one of the app's processes. It lives on its own event
    loop, so that the server's loop only awaits futures; results arrive as
    soon as they are written whatever the server is doing."""

    def __init__(self, address: dict, pool: Pool, primary: bool):
        from gradio.utils import LRUCache

        self.address = address
        self.pool = pool
        self.primary = primary
        self.sessions: LRUCache[str, bool] = LRUCache(pool.session_capacity)
        self.last_heard = time.monotonic()
        self.closed = False
        self.unresponsive_after = float(
            os.environ.get("GRADIO_PROCESS_UNRESPONSIVE_SECONDS", "30")
        )
        self.ids = itertools.count()
        self.pending: dict[int, asyncio.Future] = {}
        self.writer: asyncio.StreamWriter | None = None
        self.server_loop: asyncio.AbstractEventLoop | None = None
        self.running = 0
        # HTTP requests and websockets being forwarded to the process
        self.requests = 0
        self.slots: dict[str, asyncio.Semaphore] = {}
        self.held: dict[str, asyncio.Semaphore] = {}
        # Events still working here between calls (WebRTC media)
        self.serving_events: set[str] = set()
        self.started: dict[str, float] = {}
        self.completed = 0
        self.draining = False
        self.on_drained: Any = None
        # Stopped on purpose (scale to zero): its exit is not the app's
        self.retired = False
        self.loop = asyncio.new_event_loop()
        threading.Thread(
            target=self.run_loop, daemon=True, name="gradio-gateway-link"
        ).start()

    def run_loop(self) -> None:
        """Runs the link's loop until `shut`, then closes it, so that a
        process that exits leaves no thread or file descriptor behind."""
        loop = self.loop
        try:
            loop.run_forever()
            # Calls that `fail_pending` failed get to raise their error
            for _ in range(3):
                loop.run_until_complete(asyncio.sleep(0))
            tasks = asyncio.all_tasks(loop)
            for task in tasks:
                task.cancel()
            loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
        finally:
            loop.close()

    def shut(self) -> None:
        """Closes the connection and ends the link's loop and thread. For a
        link whose process is gone, after `fail_pending`."""

        def stop():
            if self.writer is not None:
                self.writer.transport.abort()
            self.loop.stop()

        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(stop)

    def connect(self) -> None:
        asyncio.run_coroutine_threadsafe(self._connect(), self.loop).result()

    async def _connect(self) -> None:
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.address["port"]
        )
        writer.write(self.address["token"].encode())
        writer.writelines(protocol.encode({"fingerprint": self.pool.fingerprint}))
        self.writer = writer
        self.files = protocol.FileCopies()
        self.loop.create_task(self.read_loop(reader))
        self.loop.create_task(self.heartbeat())

    async def heartbeat(self) -> None:
        """Pings the app's process, whose loop answers. One whose loop is stuck
        gets no new sessions, and its calls fail, which frees their slots."""
        while self.writer is not None and not self.writer.is_closing():
            self.writer.writelines(protocol.encode(("ping",)))
            await asyncio.sleep(min(5, self.unresponsive_after / 3))
            if self.pending and not self.responsive:
                for rid in self.pending:
                    self.writer.writelines(protocol.encode(("cancel", rid)))
                self.fail_pending(
                    RuntimeError(
                        f"The app's process (pid {self.address['pid']}) has not "
                        f"responded for {self.unresponsive_after:g} seconds"
                    )
                )

    @property
    def active(self) -> bool:
        """Whether an event is running here, or a generator or stream is
        between steps, holding its slot here or working here meanwhile."""
        return (
            self.running > 0
            or self.requests > 0
            or bool(self.started)
            or bool(self.held)
            or bool(self.serving_events)
        )

    @property
    def responsive(self) -> bool:
        return (
            not self.closed
            and time.monotonic() - self.last_heard < self.unresponsive_after
        )

    async def read_loop(self, reader: asyncio.StreamReader) -> None:
        """Handles each message from the app's process. One that fails is
        reported and skipped; only a broken connection ends the loop."""
        import traceback

        while True:
            try:
                message = await protocol.read(reader)
            except (asyncio.IncompleteReadError, ConnectionError):
                break
            except Exception:  # noqa: BLE001 -- the stream can no longer be read
                traceback.print_exc()
                break
            self.last_heard = time.monotonic()
            try:
                self.handle(message)
            except Exception:  # noqa: BLE001 -- one bad message is not fatal
                traceback.print_exc()
        self.pool.lost(self)

    def handle(self, message: list) -> None:
        kind = message[0]
        if kind in ("result", "error"):
            future = self.pending.pop(message[1], None)
            if future is None or future.done():
                return
            if kind == "result":
                future.set_result(message[2])
            else:
                future.set_exception(protocol.restore_error(message[2]))
        elif kind in ("log", "progress") and self.server_loop is not None:
            self.server_loop.call_soon_threadsafe(self.pool.deliver, message)
        elif kind == "event_action" and self.server_loop is not None:
            self.server_loop.call_soon_threadsafe(
                self.pool.apply_event_actions, self, message[1], [message[2]]
            )
        elif kind == "replica":
            self.pool.add_replica(message[1])
        elif kind == "replica_failed":
            self.pool.replica_failed()
        elif kind == "reload":
            self.pool.reload(*message[1:])

    def send(self, message: Any) -> None:
        # The loop of a link whose process has exited is closed
        if self.writer is not None and not self.loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(
                    self.writer.writelines, protocol.encode(message)
                )

    async def _call(self, kind: str, payload: dict) -> Any:
        if self.writer is None:
            raise RuntimeError("The gateway is not connected to the app's process")
        rid = next(self.ids)
        future = self.loop.create_future()
        self.pending[rid] = future
        self.writer.writelines(protocol.encode((kind, rid, payload)))
        try:
            await self.writer.drain()
            return await future
        except asyncio.CancelledError:
            self.pending.pop(rid, None)
            self.writer.writelines(protocol.encode(("cancel", rid)))
            raise

    async def call(self, kind: str, payload: dict) -> Any:
        """Awaited on the server's loop; cancelling it cancels the call there."""
        self.server_loop = asyncio.get_running_loop()
        coroutine = self._call(kind, payload)
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        except RuntimeError:
            coroutine.close()
            raise RuntimeError("A replica of the app exited") from None
        return await asyncio.wrap_future(future)

    def slot(self, concurrency_id: str, limit: int) -> asyncio.Semaphore:
        """What lets an event of `concurrency_id` run in this process, which
        runs `limit` of them at once, as with threads."""
        if concurrency_id not in self.slots:
            self.slots[concurrency_id] = asyncio.Semaphore(limit)
        return self.slots[concurrency_id]

    def release(self, event_id: str | None) -> None:
        slot = self.held.pop(event_id, None) if event_id is not None else None
        if slot is not None:
            slot.release()

    def fail_pending(self, error: BaseException) -> None:
        def fail():
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(error)
            self.pending.clear()

        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(fail)


@dataclass(eq=False)
class Placement:
    """A stream event's process: the one its first call went to. Its later
    calls go there too when its function keeps working there between calls
    (`works_here`, WebRTC streams) or holds a slot there between chunks."""

    link: Link
    works_here: bool
    session_hash: str | None = None
    stream_id: str | None = None


class Pool:
    """The app's processes: the one that launched the app, and its replicas,
    which re-ran its script. A session stays on the process that first served
    it, since its state and generators live there; a new one goes to the
    least busy, and among equally busy ones to the one that was given the
    fewest sessions. Each process runs as many of an event at once as its
    `concurrency_limit` allows."""

    def __init__(self, blocks: Blocks, fingerprint: str, session_capacity: int):
        self.blocks = blocks
        self.fingerprint = fingerprint
        self.session_capacity = session_capacity
        self.links: list[Link] = []
        self.lock = threading.Lock()
        self.limits: dict[int, int | None] = {}
        self.reserved: dict[str, tuple[Link, str]] = {}
        self.placements: dict[str, Placement] = {}
        self.stream_placements: dict[str, Placement] = {}
        self.session_streams: dict[str, list[Placement]] = {}
        self.group_limits: dict[str, int] = {}
        self.expected = 1
        self.autoscaler: Any = None
        # The fewest processes the app runs: 0 lets it scale to zero
        self.floor = 1
        # The launching process, while it runs the app: it starts and stops
        # the replicas. After it has handed over (scale to zero) the gateway
        # starts the app's processes itself, with `command`.
        self.launcher: Link | None = None
        self.command: dict | None = None
        self.children: dict[int, subprocess.Popen] = {}
        self.leaving: set[Link] = set()
        self.waking = False
        self.wake_failures = 0
        # The attempt to start a process from zero that is under way: its
        # number, when it began, and the processes that have not reported yet
        self.wake_attempt = 0
        self.wake_started = 0.0
        self.starting_children: dict[int, subprocess.Popen] = {}
        self.replace_server_routes: Callable[[list], None] | None = None

    @property
    def primary(self) -> Link:
        return self.links[0]

    def touch(self) -> None:
        """Something asked for the app: it is not idle."""
        if self.autoscaler is not None:
            self.autoscaler.last_activity = time.monotonic()

    def start_process(self) -> None:
        """Starts one more process of the app, which reports back with
        `add_replica` or `replica_failed`."""
        launcher = self.launcher
        if launcher is not None and not launcher.closed:
            launcher.send(("spawn_replica",))
        else:
            threading.Thread(
                target=self._spawn, args=(self.wake_attempt,), daemon=True
            ).start()

    def _spawn(self, attempt: int) -> None:
        """Runs the app's script again from the gateway, as
        `Worker.start_replica` does from the launching process."""
        from gradio.processing.group import GroupBusyError

        # A process that is being stopped may still hold its memory
        deadline = time.monotonic() + 15
        while self.leaving and time.monotonic() < deadline:
            time.sleep(0.05)
        command = self.command
        if command is None:
            self.replica_failed(attempt)
            return
        # From zero, in a group: idle apps of the group make room first, and
        # the group's lock is held until this process has loaded. Without the
        # lock the process is not started: another app may be loading into
        # the memory this one counted as free.
        room = None
        if not self.links and self.autoscaler is not None:
            try:
                room = self.autoscaler.make_room(self.wake_started + WAKE_TIMEOUT)
            except GroupBusyError as err:
                print(f"* The app's process was not started: {err}")
                self.replica_failed(attempt)
                return
        try:
            if self.waking and attempt != self.wake_attempt:
                # Given up on (`cancel_wake`) while it waited for room
                return
            self._run(command, room, attempt)
        finally:
            if room is not None:
                room.close()

    def _run(self, command: dict, room: Any, attempt: int) -> None:
        from gradio import client_state

        read, write = os.pipe()
        try:
            process = subprocess.Popen(
                command["argv"],
                env={
                    **command["env"],
                    "GRADIO_PROCESS_REPLICA_FD": str(write),
                    "GRADIO_PROCESS_STATE_SECRET": client_state._process_secret.hex(),
                },
                pass_fds=[write],
            )
        except OSError as err:
            os.close(read)
            os.close(write)
            print(f"The app's process could not be started: {err}")
            self.replica_failed(attempt)
            return
        os.close(write)
        self.children[process.pid] = process
        self.starting_children[process.pid] = process
        address = None
        with os.fdopen(read) as lines:
            for line in lines:
                address = json.loads(line)
                self.starting_children.pop(process.pid, None)
                self.add_replica(address)
                if room is not None:
                    room.close()
        process.wait()
        self.starting_children.pop(process.pid, None)
        self.children.pop(process.pid, None)
        if address is None:
            self.replica_failed(attempt)

    def cancel_wake(self) -> None:
        """Gives up on a start from zero that has taken WAKE_TIMEOUT: its
        process, which has not reported, is stopped, and the next request
        starts another."""
        with self.lock:
            if not self.waking or self.links:
                return
            self.waking = False
            self.wake_failures += 1
            self.wake_attempt += 1
            stalled = list(self.starting_children.values())
        print(
            f"* The app's process did not start within {WAKE_TIMEOUT} seconds: "
            "stopped it."
        )
        threading.Thread(target=reap, args=(stalled,), daemon=True).start()

    def stop_process(self, link: Link) -> None:
        """Ends the process of `link`, which has been removed. The launching
        process cannot exit (a terminal or a container waits for it), so it
        replaces itself with a process that holds nothing (`Worker.hand_over`)."""
        pid = link.address["pid"]
        if link.primary:
            link.retired = True
            self.launcher = None
            self.leaving.add(link)
            link.send(("hand_over",))
        elif pid in self.children:
            self.leaving.add(link)
            self.children[pid].terminate()
        elif self.launcher is not None:
            self.leaving.add(link)
            self.launcher.send(("retire_replica", pid))

    def retire_idle(self, link: Link) -> bool:
        """Removes `link` and ends its process if nothing runs there. It is
        closed before that is checked, and `take` checks that it is open after
        counting its event as running there, so one of the two always sees
        the other: no event goes to a process that is being stopped."""
        with self.lock:
            if link.closed or link not in self.links:
                return False
            link.closed = True
            if link.active:
                link.closed = False
                return False
            link.draining = True
            link.sessions.clear()
            self.links.remove(link)
        self.scale_limits()
        self.stop_process(link)
        return True

    def wake(self) -> None:
        """Starts a process if the app has none (it scaled to zero, or its
        only process exited)."""
        with self.lock:
            if self.links or self.waking:
                return
            self.waking = True
            self.wake_attempt += 1
            self.wake_started = time.monotonic()
            self.expected = max(self.expected, 1)
        if self.autoscaler is not None:
            self.autoscaler.record("Starting a process for a request")
        print("* A request arrived: starting an app process.")
        self.start_process()

    async def ready(self) -> None:
        """With scale to zero: returns once the app has a process, starting
        one if it has none. Raises if it could not start."""
        if self.links or self.floor > 0:
            return
        from gradio.exceptions import Error

        failures = self.wake_failures
        while not self.links:
            # The time limit is the attempt's, not this request's: every
            # request that waits for it fails when it does, and the one after
            # starts a new attempt
            if (
                self.waking
                and time.monotonic() - self.wake_started > WAKE_TIMEOUT
                and not self.links
            ):
                self.cancel_wake()
                raise Error(
                    f"The app did not start a process within {WAKE_TIMEOUT} seconds."
                )
            if self.wake_failures != failures:
                raise Error(
                    "The app could not start a process to run this. See the "
                    "server's output for the reason."
                )
            self.wake()
            await asyncio.sleep(0.05)

    async def any_link(self) -> Link:
        """A process of the app, for what is not a session's: started first
        if the app has none."""
        self.touch()
        while self.floor == 0:
            await self.ready()
            with contextlib.suppress(IndexError):
                return self.primary
        return self.primary

    async def hold(self, choose: Callable[[Link], Link] | None = None) -> Link:
        """A process for a request that is forwarded to it, which counts as
        activity there until `release`, so that the process is not stopped as
        idle under a response that is still being sent (see `retire_idle`).
        `choose` picks the process, given the one `any_link` returns."""
        while True:
            link = await self.any_link()
            if choose is not None:
                link = choose(link)
            link.requests += 1
            if not link.closed or self.floor > 0:
                return link
            link.requests -= 1
            await asyncio.sleep(0)

    def release(self, link: Link) -> None:
        link.requests -= 1
        self.touch()
        if link.server_loop is not None and link.draining:
            link.server_loop.call_soon_threadsafe(self.check_drained, link)

    @contextlib.asynccontextmanager
    async def borrowed(self):
        """`hold` and `release` around a call to the app's process."""
        link = await self.hold()
        try:
            yield link
        finally:
            self.release(link)

    async def take(self, session_hash: str | None) -> Link:
        """`for_session`, for an event that is about to run there: it counts
        as running from the moment its process is chosen, so that the process
        is not stopped as idle meanwhile (see `retire_idle`). Starts a process
        first if the app has none."""
        self.touch()
        while self.floor == 0:
            await self.ready()
            # The last process may be stopped between any two of these steps
            with contextlib.suppress(ValueError):
                link = self.for_session(session_hash)
                link.running += 1
                if not link.closed:
                    return link
                link.running -= 1
            await asyncio.sleep(0)
        link = self.for_session(session_hash)
        link.running += 1
        return link

    def serving(self) -> list[Link]:
        """The processes that take new sessions: all but one being retired."""
        return [link for link in self.links if not link.draining]

    def add(self, link: Link) -> None:
        link.connect()
        with self.lock:
            if link.closed:
                return
            self.links.append(link)
            self.waking = False
            if link.primary:
                self.launcher = link
        self.scale_limits()
        if self.autoscaler is not None and not link.primary:
            self.autoscaler.replica_added(link)

    def add_replica(self, address: dict) -> None:
        threading.Thread(
            target=self.add, args=(Link(address, self, primary=False),), daemon=True
        ).start()

    def lost(self, link: Link) -> None:
        if link.primary and not link.retired:
            shutdown(self.blocks)
        with self.lock:
            link.closed = True
            if link in self.links:
                self.links.remove(link)
            self.leaving.discard(link)
        link.fail_pending(RuntimeError("A replica of the app exited"))
        link.shut()
        if link.server_loop is not None:
            link.server_loop.call_soon_threadsafe(self.wake_streams_of, link)
        self.scale_limits()
        if self.autoscaler is not None:
            self.autoscaler.replica_lost(link)

    def wake_streams_of(self, link: Link) -> None:
        """`link`'s process exited: the WebRTC streams that ran there get
        their next step now, which fails them (see `placed`). Nothing else
        would wake them: their wakes came from that process."""
        queue = self.blocks._queue
        for event_id, placement in list(self.placements.items()):
            event = queue.event_ids_to_events.get(event_id)
            if placement.link is link and placement.works_here and event is not None:
                event.signal.set()

    def replica_failed(self, attempt: int | None = None) -> None:
        """A process did not start. `attempt` is the start from zero it was
        for, if any: one that was given up on has been counted already."""
        with self.lock:
            self.expected = max(self.expected - 1, self.floor, len(self.links))
            if self.waking and attempt in (None, self.wake_attempt):
                self.waking = False
                self.wake_failures += 1
        if self.autoscaler is not None:
            self.autoscaler.replica_failed()

    def remove(self, link: Link) -> None:
        with self.lock:
            link.closed = True
            if link in self.links:
                self.links.remove(link)
        self.scale_limits()

    def drain(self, link: Link, drained) -> None:
        """Sends `link` no new sessions, and its sessions' next events go to
        another process; `drained` is called once its events have finished."""
        with self.lock:
            link.draining = True
            link.sessions.clear()
            link.on_drained = drained
        self.scale_limits()
        self.check_drained(link)

    def check_drained(self, link: Link) -> None:
        with self.lock:
            drained = link.on_drained if link.draining and not link.active else None
            link.on_drained = None if drained else link.on_drained
        if drained is not None:
            drained()

    def finished(self, link: Link, event_id: str, success: bool) -> None:
        started = link.started.pop(event_id, None)
        if success and started is not None:
            link.completed += 1
            if self.autoscaler is not None:
                self.autoscaler.finished(link, time.monotonic() - started)

    def _holder(self, session_hash: str | None, touch: bool = True) -> Link | None:
        """The process that holds `session_hash`. Each process keeps as many
        sessions as its state holder does, so a session is forgotten here when
        its process has let go of its state. A session with a WebRTC stream
        stays with the stream's process until the stream ends, even through a
        drain: its inputs and signalling must reach the stream. `touch=False`
        only looks, without marking the session as recently used."""
        if not session_hash:
            return None
        for placement in self.session_streams.get(session_hash, []):
            if not placement.link.closed:
                return placement.link
        for link in self.links:
            if session_hash in link.sessions:
                if touch:
                    link.sessions[session_hash] = True
                return link
        return None

    def holding(self, session_hash: str | None, fallback: Link | None = None) -> Link:
        """The process that holds `session_hash`, or else `fallback` (the
        first process, if none is given)."""
        with self.lock:
            return self._holder(session_hash) or fallback or self.primary

    def for_stream(self, stream_id: Any) -> Link | None:
        """The process running the WebRTC stream `stream_id`, which may no
        longer hold its session (e.g. after a drain)."""
        placement = (
            self.stream_placements.get(stream_id)
            if isinstance(stream_id, str)
            else None
        )
        if placement is None or placement.link.closed:
            return None
        return placement.link

    def for_session(self, session_hash: str | None) -> Link:
        with self.lock:
            return self._place(session_hash)

    def _place(self, session_hash: str | None) -> Link:
        link = self._holder(session_hash)
        if link is None:
            serving = self.serving() or self.links
            candidates = [link for link in serving if link.responsive]
            link = min(
                candidates or serving,
                key=lambda link: (
                    # A working stream counts even without a slot
                    link.running + len(set(link.held) | link.serving_events),
                    len(link.sessions),
                ),
            )
            if session_hash:
                link.sessions[session_hash] = True
        return link

    def add_rendered(self, blocks_config, render: dict, fn_settings: dict) -> None:
        """A gr.render ran in the app's process: its blocks and events replace
        those of its last run in the session's event table, as with threads."""
        render_id = render["render_id"]
        queue = self.blocks._queue
        for component in render["components"]:
            blocks_config.blocks[component["id"]] = app_block(component)
        for fn_id, fn in list(blocks_config.fns.items()):
            if getattr(fn, "rendered_in_id", None) == render_id:
                del blocks_config.fns[fn_id]
        count = max(len(self.serving()), 1)
        table = event_table(
            render, fn_settings, blocks_config.blocks, self.close_stream
        )
        for fn_id, fn in table.items():
            fn.rendered_in_id = render_id
            limit = fn.concurrency_limit
            limit = queue.default_concurrency_limit if limit == "default" else limit
            if limit is not None:
                current = self.group_limits.get(fn.concurrency_id)
                self.group_limits[fn.concurrency_id] = (
                    limit if current is None else min(current, limit)
                )
            fn.concurrency_limit = None if limit is None else limit * count
            blocks_config.fns[fn_id] = fn

    def can_start(self, event: Any) -> bool:
        """Whether the queue can start `event` now: the process of its session
        (or, for a new session, some process) has a free slot in its
        concurrency group, counting the events started but not yet running
        there. So an event that would wait for its busy process does not take
        a queue slot that another process could use. Asked right before the
        queue starts it: the slot is reserved for it, and a new session is
        placed on that process."""
        return self._startable(event, start=True)

    def could_start(self, event: Any) -> bool:
        """What `can_start` would answer, without reserving a slot or placing
        the session: for the queue to tell whether an event waits only for a
        worker slot."""
        return self._startable(event, start=False)

    def frees_slot_for(self, event: Any) -> bool | None:
        """Whether ending the stream of `event` lets an event waiting in its
        concurrency group start: one whose session the stream's process holds
        while that process is full, or a new session while no process has
        room. The queue asks this instead of comparing the group's count with
        its limit, which adds up the processes (see `scale_limits`). None
        when the stream has no process yet."""
        placement = self.placements.get(event._id)
        # A stream called once is not placed, but its process holds its slot
        own = (
            placement.link
            if placement is not None
            else next((link for link in self.links if event._id in link.held), None)
        )
        limit = self.process_limit(event.fn)
        group = self.blocks._queue.event_queue_per_concurrency_id.get(
            event.concurrency_id
        )
        if own is None or limit is None or group is None:
            return None

        def full(link: Link) -> bool:
            return link.slot(event.concurrency_id, limit)._value <= 0

        with self.lock:
            nowhere = all(full(link) for link in self.serving() or self.links)
            if own.draining and group.queue and not nowhere:
                # Its process is being retired, which lowered the group's
                # limit to what the other processes run while the stream
                # still counts: an event waiting in the group can start once
                # it ends (and the process can then retire)
                return True
            for waiting in group.queue:
                holder = self._holder(waiting.session_hash, touch=False)
                if (holder is own and full(own)) or (holder is None and nowhere):
                    return True
        return False

    def _startable(self, event: Any, start: bool) -> bool:
        fn = event.fn
        limit = self.process_limit(fn) if fn.queue and not fn.batch else None
        if limit is None or not self.links:
            return True
        active = {e._id for job in self.blocks._queue.active_jobs if job for e in job}
        if start:
            for event_id in [i for i in self.reserved if i not in active]:
                del self.reserved[event_id]

        def free(link: Link) -> int:
            starting = sum(
                1
                for event_id, (reserved_link, concurrency_id) in self.reserved.items()
                if event_id in active
                and reserved_link is link
                and concurrency_id == fn.concurrency_id
            )
            return link.slot(fn.concurrency_id, limit)._value - starting

        with self.lock:
            link = self._holder(event.session_hash, touch=start)
            if link is None:
                serving = self.serving() or self.links
                if not serving:
                    # The last process was stopped since the check above: the
                    # event starts one (`take`)
                    return True
                candidates = [link for link in serving if link.responsive]
                link = max(
                    candidates or serving,
                    key=lambda link: (
                        free(link),
                        -(link.running + len(set(link.held) | link.serving_events)),
                        -len(link.sessions),
                    ),
                )
                if start and free(link) > 0 and event.session_hash:
                    link.sessions[event.session_hash] = True
            if free(link) <= 0:
                return False
            if start:
                self.reserved[event._id] = (link, fn.concurrency_id)
            return True

    def place(
        self,
        event_id: str,
        link: Link,
        works_here: bool,
        session_hash: str | None,
        keeps_generator: bool = False,
    ) -> None:
        """The first call of the stream event `event_id` goes to `link`. A
        generator that the stream sends its chunks to stays there between
        chunks, even without a slot: that counts as work there too, so the
        process is not retired under it."""
        placement = Placement(link, works_here, session_hash)
        self.placements[event_id] = placement
        if works_here or keeps_generator:
            link.serving_events.add(event_id)
        if works_here and session_hash:
            with self.lock:
                self.session_streams.setdefault(session_hash, []).append(placement)

    def placed(self, event_id: str | None, session_hash: str | None) -> Link | None:
        """Where a later call of the stream event `event_id` goes, if it has
        to go back to its first call's process (see `Placement`). Each call
        keeps the stream's session fresh there, as `for_session` would, unless
        the process is being retired (its sessions move on once the stream
        ends). A stream whose process exited is over: its media was there."""
        placement = self.placements.get(event_id) if event_id is not None else None
        if placement is None:
            return None
        link = placement.link
        if link.closed:
            if placement.works_here:
                from gradio.exceptions import Error

                raise Error("The app's process that ran this stream has stopped.")
            return None
        if not placement.works_here and event_id not in link.held:
            return None
        if session_hash and not link.draining:
            with self.lock:
                link.sessions[session_hash] = True
        return link

    def follow(self, event_id: str | None, link: Link) -> None:
        """A call of a plain stream went to `link`, e.g. because the process of
        its earlier calls exited: the slot it takes there is released when the
        stream ends."""
        placement = self.placements.get(event_id) if event_id is not None else None
        if placement is not None and not placement.works_here:
            placement.link = link

    def stream_admitted(self, event_id: str, stream_id: str) -> None:
        placement = self.placements.get(event_id)
        if placement is not None:
            placement.stream_id = stream_id
            self.stream_placements[stream_id] = placement

    def end_event(self, event: Any) -> None:
        """The queue is done with `event`: a stream gives back the slot that it
        held between chunks (a generator's goes back when it is closed), and a
        process that works for it between its calls is told."""
        placement = self.placements.pop(event._id, None)
        if placement is None:
            return
        link = placement.link
        link.release(event._id)
        link.serving_events.discard(event._id)
        stream_id = placement.stream_id
        if stream_id is not None and self.stream_placements.get(stream_id) is placement:
            del self.stream_placements[stream_id]
        session_hash = placement.session_hash
        if session_hash in self.session_streams:
            with self.lock:
                streams = self.session_streams[session_hash]
                if placement in streams:
                    streams.remove(placement)
                if not streams:
                    del self.session_streams[session_hash]
        if placement.works_here and not link.closed:
            link.send(("event_ended", event._id))
        self.check_drained(link)

    def apply_event_actions(self, link: Link, event_id: str, actions: list) -> None:
        """What a stream's function in `link`'s process asked of the queue (see
        `queueing.EventHandle`). Too late once the queue has ended the event:
        the process is told so instead."""
        if not actions:
            return
        event = self.blocks._queue.event_ids_to_events.get(event_id)
        if event is None or event_id not in self.placements:
            link.send(("event_ended", event_id))
            return
        for action in actions:
            if action == "wake":
                event.signal.set()
            elif action == "finish":
                event.closed = True
            elif action == "time_up":
                self.blocks._queue.time_up(event)

    async def close_stream(self, event_id: str) -> bool:
        """`BlockFunction.close_stream` in the gateway, for a stream whose
        function works in an app's process: asks it there. False, so that the
        queue ends the event itself, when no process works for it or the
        process does not answer."""
        placement = self.placements.get(event_id)
        event = self.blocks._queue.event_ids_to_events.get(event_id)
        if placement is None or not placement.works_here or event is None:
            return False
        if placement.link.closed:
            # Already woken by `wake_streams_of`: its next call fails it, which
            # a close here would turn into a success
            return True
        try:
            return bool(
                await asyncio.wait_for(
                    placement.link.call(
                        "close_stream",
                        {
                            "event_id": event_id,
                            "session_hash": event.session_hash,
                            "fn_index": event.fn._id,
                        },
                    ),
                    CLOSE_STREAM_TIMEOUT,
                )
            )
        except Exception:  # noqa: BLE001 -- the queue ends the event instead
            return False

    def process_limit(self, fn: BlockFunction) -> int | None:
        """How many events of `fn`'s concurrency group one process runs at
        once: the smallest limit of the events in it, as with threads."""
        return self.group_limits.get(fn.concurrency_id)

    def scale_limits(self) -> None:
        """Lets the queue admit each event's concurrency_limit once per
        process."""
        queue = self.blocks._queue
        if not self.limits:
            for fn in self.blocks.fns.values():
                limit = fn.concurrency_limit
                limit = queue.default_concurrency_limit if limit == "default" else limit
                self.limits[fn._id] = limit
                if limit is not None:
                    current = self.group_limits.get(fn.concurrency_id)
                    self.group_limits[fn.concurrency_id] = (
                        limit if current is None else min(current, limit)
                    )
        count = max(len(self.serving()), 1)
        for fn in self.blocks.fns.values():
            limit = self.limits.get(fn._id)
            fn.concurrency_limit = None if limit is None else limit * count
        for concurrency_id, event_queue in queue.event_queue_per_concurrency_id.items():
            limit = self.group_limits.get(concurrency_id)
            event_queue.concurrency_limit = None if limit is None else limit * count

    def session_changed(self, session_hash: str, closed: bool) -> None:
        with self.lock:
            link = self._holder(session_hash)
            targets = [link] if link is not None else list(self.links)
        for target in targets:
            target.send(("session", session_hash, closed))

    def reload(
        self, description: dict | None, change_type: str, error: str | None
    ) -> None:
        """The app's script was reloaded (`gradio app.py`, or a Space's Dev
        Mode): serves its new config and events, and tells pages to reload."""
        import copy

        from gradio.utils import reassign_pending_event_fns

        if description is not None:
            if protocol.files_by_value():
                from gradio.utils import get_upload_folder

                description = protocol.unpack_files(description, get_upload_folder())
            if "server_routes" in description and self.replace_server_routes:
                self.replace_server_routes(description["server_routes"])
            configure(self.blocks, description)
            reassign_pending_event_fns(self.blocks)
            self.fingerprint = description["fingerprint"]
            self.limits.clear()
            self.group_limits.clear()
            self.scale_limits()
            app = self.blocks.app
            app.api_info = None
            app.all_app_info = None
            app.page_api_info.clear()
            for session in app.state_holder.session_data.values():
                session.blocks_config = copy.copy(self.blocks.default_config)
        self.blocks.app.reload_error_message = error
        self.blocks.app.change_type = change_type  # ty: ignore[invalid-assignment]
        self.blocks.app.change_count += 1

    def deliver(self, message: tuple) -> None:
        from gradio.server_messages import LogMessage, ProgressMessage

        kind, event_id, data = message
        message_class = LogMessage if kind == "log" else ProgressMessage
        self.blocks._queue.dispatch_event_message(event_id, message_class(**data))

    def status(self) -> dict:
        return {
            "processes": [
                {
                    "pid": link.address["pid"],
                    "running": link.running,
                    "completed": link.completed,
                    "responsive": link.responsive,
                    "retiring": link.draining,
                }
                for link in self.links
            ],
            "starting": max(self.expected - len(self.links), 0),
            **(
                {"autoscale": self.autoscaler.status()}
                if self.autoscaler is not None
                else {}
            ),
        }


class RemoteIterator:
    """What the gateway's `app.iterators` holds for a generator that is running
    in one of the app's processes. Closing it (reset, cancel) closes the real
    one."""

    def __init__(self, link: Link, event_id: str | None):
        self.link = link
        self.event_id = event_id

    async def aclose(self) -> None:
        self.link.release(self.event_id)
        self.link.send(("close_iterator", self.event_id))
        if self.event_id is not None:
            self.link.pool.finished(self.link, self.event_id, success=False)
        self.link.pool.check_drained(self.link)


async def forward_event(
    pool: Pool,
    app: App,
    body: PredictBodyInternal,
    gr_request: Any,
    fn: BlockFunction,
    root_path: str,
    record_history: bool = True,
    *,
    queue_event_id: str | None = None,
    run: route_utils.RunStep | None = None,
) -> dict[str, Any]:
    """`route_utils.call_process_api`, run in the app's process that holds the
    event's session. `run` says what the call is in its event's run (see
    `route_utils.RunStep`)."""
    from gradio import caching, history, route_utils
    from gradio.client_state import get_sealer

    if run is None:
        run = route_utils.RunStep.from_event_id(body.event_id)
    session_state, iterator = route_utils.restore_session_state(app=app, body=body)
    if not run.continues:
        iterator = None
    client_state = body.client_state if not body.batched else None
    started_at = history.now_utc_iso()
    # As the queue's `Event.streaming`: a stream called once with a file is not
    streaming = fn.connection == "stream" and not fn.called_once(body.event_data)
    # A stream counts once, at its first call: its length says nothing of load
    counted_id = body.event_id if run.first or (run.keeps and not streaming) else None
    # A stream goes back to its process (`Pool.placed` fails it if that exited)
    placed = pool.placed(queue_event_id if streaming else None, body.session_hash)
    if streaming and isinstance(iterator, RemoteIterator) and iterator.link.closed:
        from gradio.exceptions import Error

        # Its generator was there
        raise Error("The app's process that ran this stream has stopped.")
    link = placed or (iterator.link if isinstance(iterator, RemoteIterator) else None)
    if link is not None:
        link.running += 1
    else:
        if pool.floor == 0 and not pool.links and queue_event_id is not None:
            from gradio.server_messages import LogMessage

            pool.blocks._queue.dispatch_event_message(
                queue_event_id,
                LogMessage(
                    log="The app was idle and is starting up.",
                    level="info",
                    title="Starting",
                ),
            )
        link = await pool.take(body.session_hash)
    if streaming:
        pool.follow(queue_event_id, link)
    probing = caching._probe_mode_active.get()
    limit = (
        pool.process_limit(fn)
        if fn.queue and not fn.is_validator_function and not probing
        else None
    )
    slot = None
    sent = False
    try:
        if (
            limit is not None
            and (iterator is None or streaming)
            and queue_event_id not in link.held
        ):
            candidate = link.slot(fn.concurrency_id, limit)
            pool.reserved.pop(queue_event_id or "", None)
            await candidate.acquire()
            slot = candidate
        if iterator is None and counted_id is not None:
            link.started.setdefault(counted_id, time.monotonic())
        if (
            streaming
            and queue_event_id is not None
            and queue_event_id not in pool.placements
        ):
            # A function that can end its stream itself works between calls
            pool.place(
                queue_event_id,
                link,
                works_here=fn.close_stream is not None,
                session_hash=body.session_hash,
                keeps_generator=fn.sends_to_generator,
            )
        sent_body = body.model_dump(exclude={"request", "client_state"})
        if protocol.files_by_value():
            sent_body["data"] = link.files.pack(sent_body["data"])
        sent = True
        output = await link.call(
            "event",
            {
                "fn_index": fn.fn._fn_id,  # ty: ignore[missing-attribute]
                "validator": fn.is_validator_function,
                "body": sent_body,
                "client_state": protocol.portable_client_state(client_state),
                "continuing": iterator is not None,
                "run": {
                    "first": run.first,
                    "continues": iterator is not None,
                    "keeps": run.keeps,
                },
                "request": protocol.portable_request(gr_request),
                "root_path": root_path,
                "probe_cache": probing,
                "concurrency_limit": pool.process_limit(fn),
                "ending": pool.blocks._queue.ending(queue_event_id),
            },
        )
        actions = output.pop("event_actions", None)
        stream_id = output.pop("admitted_stream", None)
        event_id = queue_event_id or body.event_id
        if stream_id and queue_event_id:
            pool.stream_admitted(queue_event_id, stream_id)
        if actions and event_id:
            pool.apply_event_actions(link, event_id, actions)
        if protocol.files_by_value():
            from gradio.utils import get_upload_folder

            output = protocol.unpack_files(output, get_upload_folder())
        has_iterator = output.pop("has_iterator")
        render_settings = output.pop("render_fn_settings", None)
        if render_settings is not None and output.get("render_config"):
            pool.add_rendered(
                session_state.blocks_config, output["render_config"], render_settings
            )
    except BaseException:
        if slot is not None:
            slot.release()
        elif iterator is not None:
            link.release(queue_event_id)
        # Also when the call was cancelled: it may have finished, and kept
        # its iterator, before the cancel reached the app's process
        if sent and body.event_id is not None and run.keeps:
            link.send(("close_iterator", body.event_id))
        if counted_id is not None:
            pool.finished(link, counted_id, success=False)
        raise
    finally:
        link.running -= 1
        if not link.active:
            pool.check_drained(link)
    if slot is not None:
        if (has_iterator or streaming) and queue_event_id is not None:
            link.held[queue_event_id] = slot
        else:
            slot.release()
    elif not has_iterator and not streaming:
        link.release(queue_event_id)
    if (not has_iterator or streaming) and counted_id is not None:
        pool.finished(link, counted_id, success=True)
        pool.check_drained(link)
    if body.event_id is not None and run.keeps:
        app.iterators[body.event_id] = (
            RemoteIterator(link, body.event_id) if has_iterator else None  # ty: ignore[invalid-assignment]
        )
    if client_state is not None and output.get("state"):
        sealer = get_sealer()
        for key, update in output["state"].items():
            if not update:
                continue
            serialized, issued_at = sealer.open(
                client_state.scope(int(key)), update["token"]
            )
            app.state_cache.put(update["ref"], serialized, issued_at)
            if body.session_hash is not None:
                app.latest_state[f"{body.session_hash}:{key}"] = (
                    update["ref"],
                    issued_at,
                )
    route_utils.record_run_history(
        app,
        fn=fn,
        gr_request=gr_request,
        inputs=body.data,
        outputs=output.get("data"),
        started_at=started_at,
        fns=session_state.blocks_config.fns,
        blocks=session_state.blocks_config.blocks,
        trigger_id=body.trigger_id,
        is_final=record_history and not output.get("is_generating"),
        batched=bool(body.batched and fn.batch),
        batch_trigger_ids=body.batch_trigger_ids,
    )
    return output


class AppBlock:
    """A block of the app as the gateway knows it: its id and type. The
    component itself, and everything it does, is in the app's process."""

    def __init__(self, config: dict):
        self.app_config = config
        self._id = config["id"]
        self.type = config["type"]
        self.skip_api = config.get("skip_api", False)
        self.key = config.get("key")
        self.page = ""

    def get_block_name(self) -> str:
        return self.type


def make_stub(fn_id: int, generator: bool = False, cached: bool = False):
    """A function that does nothing, standing in for event `fn_id`'s function
    or validator in the app's process. Its shape (generator or not, cached or
    not) is what the queue reads."""
    if generator:

        def stub(*_args):
            yield

    else:

        def stub(*_args):
            pass

    stub._fn_id = fn_id  # ty: ignore[invalid-assignment]
    if cached:
        stub.cache = None  # ty: ignore[invalid-assignment]
    return stub


def event_table(
    config: dict,
    fn_settings: dict,
    blocks: dict,
    close_stream: Callable[[str], Awaitable[bool]] | None = None,
) -> dict:
    """The app's events, for the gateway's queue, from its config and the
    settings the config does not carry. `close_stream` asks the app's process
    to end a stream, for the functions that can (see `Pool.close_stream`)."""
    from gradio.block_function import BlockFunction

    pages = {
        fn_id: page
        for page, contents in (config.get("page") or {}).items()
        for fn_id in contents.get("dependencies", [])
    }
    fn_settings = {int(fn_id): settings for fn_id, settings in fn_settings.items()}
    fns = {}
    for dep in config["dependencies"]:
        settings = fn_settings[dep["id"]]

        def ids(key):
            return [blocks[i] for i in dep.get(key) or [] if i in blocks]

        fns[dep["id"]] = BlockFunction(
            fn=make_stub(dep["id"], dep["types"]["generator"], settings["cached"])
            if dep["backend_fn"]
            else None,
            inputs=ids("inputs"),
            outputs=ids("outputs"),
            preprocess=False,
            postprocess=False,
            inputs_as_dict=False,
            targets=[tuple(t) for t in dep["targets"]],
            _id=dep["id"],
            batch=dep["batch"],
            max_batch_size=dep["max_batch_size"],
            concurrency_limit=settings["concurrency_limit"],
            concurrency_id=settings["concurrency_id"],
            tracks_progress=settings["tracks_progress"],
            api_name=dep["api_name"],
            api_description=dep.get("api_description"),
            js=dep.get("js"),
            show_progress=dep["show_progress"],
            show_progress_on=ids("show_progress_on") or None,
            cancels=dep.get("cancels"),
            collects_event_data=dep["collects_event_data"],
            trigger_after=dep.get("trigger_after"),
            trigger_only_on_success=dep.get("trigger_only_on_success", False),
            trigger_only_on_failure=dep.get("trigger_only_on_failure", False),
            trigger_mode=dep["trigger_mode"],
            queue=dep["queue"],
            scroll_to_output=dep["scroll_to_output"],
            api_visibility=dep["api_visibility"],
            is_cancel_function=dep["types"]["cancel"],
            connection=dep.get("connection", "sse"),
            time_limit=dep.get("time_limit"),
            on_time_limit=dep.get("on_time_limit", "rejoin"),
            stream_every=dep.get("stream_every", 0.5),
            event_specific_args=dep.get("event_specific_args"),
            component_prop_inputs=dep.get("component_prop_inputs"),
            page=pages.get(dep["id"], ""),
            validator=make_stub(dep["id"]) if settings["has_validator"] else None,
            input_parameter_names=settings["parameter_names"],
            eta=settings.get("eta"),
        )
        if settings.get("closes_streams") and close_stream is not None:
            fns[dep["id"]].close_stream = close_stream
        fns[dep["id"]].lease = bool(settings.get("lease"))
        fns[dep["id"]].callable_once = bool(settings.get("callable_once"))
        fns[dep["id"]].sends_to_generator = bool(settings.get("sends_to_generator"))
    return fns


async def forward_eta(
    pool: Pool, fn: BlockFunction, body: PredictBodyInternal
) -> float | None:
    """The result of event `fn`'s `eta=` callable, called in the app's process
    that holds the event's session."""
    if not pool.links:
        # Not worth starting a process for
        return None
    link = pool.for_session(body.session_hash)
    return await link.call(
        "eta",
        {
            "fn_index": fn._id,
            "session_hash": body.session_hash,
            "data": body.data,
        },
    )


def app_block(component: dict) -> Any:
    """What stands in the gateway for a block of the app's config: an id and
    a type, or a gr.State, whose storage the gateway's queue handles."""
    from gradio.components.state import State

    props = component["props"]
    if props.get("name") != "state":
        return AppBlock(component)
    state = State(
        storage=props.get("storage", "server"),
        time_to_live=props.get("time_to_live"),
        render=False,
    )
    state._id = component["id"]
    state.app_config = component  # ty: ignore[missing-attribute]
    return state


def configure(blocks: Blocks, description: dict) -> None:
    """Sets what the gateway serves and queues from the app's description:
    its config, API info, theme and events."""
    config = description["config"]
    app_blocks = {
        component["id"]: app_block(component) for component in config["components"]
    }
    blocks.default_config.blocks = app_blocks
    blocks.default_config.fns = event_table(
        config,
        description["fn_settings"],
        app_blocks,
        # Looked up when called: the pool is created after the first configure
        lambda event_id: blocks._process_pool.close_stream(event_id),  # ty: ignore[missing-attribute]
    )
    blocks.default_config.fn_id = max(blocks.fns, default=-1) + 1
    blocks.app_id = config["app_id"]
    blocks._state_fingerprint = description["fingerprint"]  # ty: ignore[missing-attribute]
    blocks._custom_component_locations = description["custom_components"]  # ty: ignore[missing-attribute]
    if config.get("mode"):
        blocks.mode = config["mode"]
    if config.get("pages"):
        blocks.pages = [tuple(page) for page in config["pages"]]

    def get_config_file() -> dict:
        return dict(config)

    api_info = {
        (page, all_endpoints): info
        for page, all_endpoints, info in description["api_info"]
    }

    def get_api_info(all_endpoints: bool = False, page: str | None = None):
        return (
            api_info.get((page, bool(all_endpoints)))
            or api_info[(None, bool(all_endpoints))]
        )

    blocks.get_config_file = get_config_file  # ty: ignore[invalid-assignment]
    blocks.get_api_info = get_api_info
    serve_as_is(blocks, description)


def serve_as_is(blocks: Blocks, description: dict) -> None:
    """The config, theme and translations the gateway serves, which `launch()`
    computes for an ordinary app, so they are set again after it."""
    blocks.config = blocks.get_config_file()
    blocks.theme_css = description["theme_css"]
    if blocks.config.get("i18n_translations"):
        blocks.i18n_instance = SimpleNamespace(  # ty: ignore[invalid-assignment]
            translations_dict=blocks.config["i18n_translations"]
        )


def build(bootstrap: dict) -> Blocks:
    """A Blocks without components: it serves the app's config, API info and
    theme as they are, and queues the app's events."""
    from gradio import client_state, utils
    from gradio.blocks import Blocks
    from gradio.context import Context

    client_state._process_secret = bootstrap["state_secret"]
    Context.token = bootstrap["hf_token"]
    if bootstrap["static_paths"]:
        utils.set_static_paths(bootstrap["static_paths"])
    # mode="server" builds without `gradio_components`, which a `gr.Server` app
    # may not have; `configure` then sets the app's own mode
    with Blocks(mode="server") as blocks:
        pass
    configure(blocks, bootstrap)
    blocks.delete_cache = bootstrap["delete_cache"]
    blocks.proxy_urls = set(bootstrap["proxy_urls"])
    blocks._expects_oauth = bootstrap["expects_oauth"]
    pool = Pool(blocks, bootstrap["fingerprint"], bootstrap["session_capacity"])
    pool.expected = bootstrap["replicas"]
    pool.command = {"argv": bootstrap["argv"], "env": dict(bootstrap["env"])}
    blocks._process_pool = pool
    return blocks


def reap(processes: list[subprocess.Popen], grace: float = 5) -> None:
    """Stops `processes`: SIGTERM, then SIGKILL for those still there after
    `grace` seconds. Safe in a signal handler: it takes no lock that another
    thread may hold forever (`Popen.wait` holds one while it waits)."""
    for process in processes:
        with contextlib.suppress(OSError):
            process.terminate()
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and any(
        process_alive(process.pid) for process in processes
    ):
        time.sleep(0.05)
    for process in processes:
        if process_alive(process.pid):
            with contextlib.suppress(OSError):
                process.kill()


# Not a threading.Event: a signal handler that interrupts `Event.set()` and
# then waits for its lock would never return
stopping: list[bool] = []


def shutdown(blocks: Blocks) -> None:
    """Exits, stopping what the gateway started (the Node server of SSR, share
    tunnels) as a SIGTERM to a normal launch does."""
    from gradio.node_server import stop_node_process
    from gradio.tunneling import CURRENT_TUNNELS

    # A second SIGTERM can arrive while the first is handled: the process
    # group's, and the one `keeper` passes on
    if stopping:
        return
    stopping.append(True)
    autoscaler = getattr(getattr(blocks, "_process_pool", None), "autoscaler", None)
    group = getattr(autoscaler, "group", None)
    if group is not None:
        group.close()
    # The app's processes that the gateway started, among them one that is
    # still loading and so has no connection whose end would stop it
    children = getattr(getattr(blocks, "_process_pool", None), "children", {})
    reap(list(children.values()), grace=3)
    node_process = getattr(blocks, "node_process", None)
    if node_process is not None:
        with contextlib.suppress(Exception):
            stop_node_process(node_process)
    static_workers = getattr(blocks, "_static_worker_pool", None)
    if static_workers is not None:
        with contextlib.suppress(Exception):
            static_workers.shutdown()
    for tunnel in list(CURRENT_TUNNELS):
        with contextlib.suppress(Exception):
            tunnel.kill()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


def process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) sends Ctrl+C on Windows rather than checking
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_app_process(pid: int, blocks: Blocks) -> None:
    while process_alive(pid):
        time.sleep(1)
    shutdown(blocks)


FORWARDED_ROUTES = [
    ("/component_server", ["POST"]),
    ("/component_server/", ["POST"]),
    ("/deep_link", ["GET"]),
    ("/stream/{session_hash}/{run}/{component_id}/{rest:path}", ["GET", "HEAD"]),
    ("/mcp", None),
    ("/mcp/{rest:path}", None),
]

SIGNALLING_ROUTES = ["/webrtc/offer", "/webrtc/rtc_configuration"]


async def logged_in_user(app: App, request: Request) -> str | None:
    """Who `launch(auth=...)` logged in, by the gateway's own login cookie.
    With auth_dependency, the app's process runs it on the request itself."""
    if app.auth is None or app.auth_dependency is not None:
        return None
    token = request.cookies.get(f"access-token-{app.cookie_id}") or (
        request.cookies.get(f"access-token-unsecure-{app.cookie_id}")
    )
    return app.tokens.get(token)


async def session_of(request: Request) -> str | None:
    """The session a forwarded request is for, so that it reaches the process
    that holds it."""
    session_hash = request.path_params.get("session_hash") or request.query_params.get(
        "session_hash"
    )
    if session_hash is None:
        session_hash = (await json_body(request)).get("session_hash")
    return session_hash if isinstance(session_hash, str) else None


async def json_body(request: Request) -> dict:
    """A JSON request body as a dict ({} otherwise). The body is read once and
    kept, so the request can still be forwarded."""
    import json

    if not request.headers.get("content-type", "").startswith("application/json"):
        return {}
    with contextlib.suppress(ValueError):
        body = json.loads(await request.body())
        return body if isinstance(body, dict) else {}
    return {}


class HeldResponse(Response):
    """A forwarded response that calls `release` once it has been sent, has
    failed, or its client has gone: whichever way sending it ends."""

    def __init__(self, response: Response, release: Callable[[], None]):
        super().__init__()
        self.response = response
        self.release = release

    async def __call__(self, scope, receive, send) -> None:
        try:
            await self.response(scope, receive, send)
        finally:
            self.release()


def add_forwarded_routes(
    app, bootstrap: dict, pool: Pool, gateway_routers: list
) -> None:
    from urllib.parse import quote

    from fastapi import Depends, HTTPException
    from fastapi.routing import APIRoute
    from starlette.routing import Mount, WebSocketRoute, request_response
    from starlette.staticfiles import StaticFiles

    from gradio.processing.proxy import (
        METHODS,
        TOKEN_HEADER,
        USER_HEADER,
        forward,
        relay,
    )
    from gradio.route_utils import API_PREFIX, RootStaticMount

    async def held(choose: Callable[[Link], Link] | None = None) -> Link:
        from gradio.exceptions import Error

        try:
            return await pool.hold(choose)
        except Error as err:
            raise HTTPException(status_code=503, detail=err.message) from None

    async def send(request: Request, choose: Callable[[Link], Link] | None = None):
        """Forwards `request` to a process, which is held until the response
        has been sent or the client has gone."""
        link = await held(choose)
        link.server_loop = asyncio.get_running_loop()
        try:
            headers = [(TOKEN_HEADER, link.address["http_token"].encode())]
            user = await logged_in_user(app, request)
            if user is not None:
                headers.append((USER_HEADER, quote(user).encode()))
            response = await forward(
                request, f"http://127.0.0.1:{link.address['http_port']}", headers
            )
        except BaseException:
            pool.release(link)
            raise
        return HeldResponse(response, lambda: pool.release(link))

    async def to_app(request: Request):
        return await send(request)

    async def to_session(request: Request):
        session_hash = await session_of(request)
        return await send(
            request, lambda fallback: pool.holding(session_hash, fallback)
        )

    async def to_stream(request: Request):
        body = await json_body(request)
        session_hash = body.get("session_hash")
        return await send(
            request,
            lambda fallback: pool.for_stream(body.get("webrtc_id"))
            or pool.holding(
                session_hash if isinstance(session_hash, str) else None, fallback
            ),
        )

    async def websocket_to_app(websocket):
        async with pool.borrowed() as link:
            token = [(TOKEN_HEADER, link.address["http_token"].encode())]
            await relay(websocket, f"ws://127.0.0.1:{link.address['http_port']}", token)

    async def processes():
        return pool.status()

    async def login_check(request: Request) -> None:
        if app.auth is None and app.auth_dependency is None:
            return
        if app.auth_dependency is not None:
            user = app.auth_dependency(request)
            if inspect.isawaitable(user):
                user = await user
        else:
            user = await logged_in_user(app, request)
        if user is None:
            raise HTTPException(status_code=401, detail="Not authenticated")

    routes: list = [
        APIRoute(
            API_PREFIX + path,
            to_session,
            methods=methods or METHODS,
            include_in_schema=False,
        )
        for path, methods in FORWARDED_ROUTES
    ]
    routes.extend(
        APIRoute(
            API_PREFIX + path, to_stream, methods=["POST"], include_in_schema=False
        )
        for path in SIGNALLING_ROUTES
    )
    routes.append(
        APIRoute(
            API_PREFIX + "/processes",
            processes,
            methods=["GET"],
            dependencies=[Depends(login_check)],
        )
    )

    def build_server_routes(entries):
        routes = []
        for kind, path, data in entries:
            if kind == "http":
                routes.append(
                    APIRoute(path, to_app, methods=data, include_in_schema=False)
                )
            elif kind in ("static", "static_config", "static_proxy"):
                if kind == "static":
                    static_files, name = data
                elif kind == "static_config":
                    name = data["name"]
                    static_files = StaticFiles(
                        directory=data["directory"],
                        packages=[
                            tuple(p) if isinstance(p, list) else p
                            for p in data["packages"] or []
                        ],
                        html=data["html"],
                        follow_symlink=data["follow_symlink"],
                        check_dir=False,
                    )
                else:
                    static_files, name = request_response(to_app), data
                mount = Mount if path else RootStaticMount
                routes.append(mount(path, app=static_files, name=name))
            elif kind == "websocket":
                routes.append(WebSocketRoute(path, websocket_to_app))
            else:
                routes.append(
                    APIRoute(
                        path.rstrip("/") + "/{rest:path}",
                        to_app,
                        methods=METHODS,
                        include_in_schema=False,
                    )
                )
        return routes

    for router in gateway_routers:
        count = len(app.router.routes)
        app.include_router(router)
        routes[:0] = app.router.routes[count:]
        del app.router.routes[count:]
    start = len(routes)
    user_routes = build_server_routes(bootstrap["server_routes"])
    end = start + len(user_routes)
    app.router.routes[:0] = routes + user_routes

    def replace_server_routes(entries):
        nonlocal end
        updated = build_server_routes(entries)
        app.router.routes[start:end] = updated
        end = start + len(updated)

    pool.replace_server_routes = replace_server_routes
    app.router.routes.append(
        APIRoute("/{path:path}", to_app, methods=METHODS, include_in_schema=False)
    )
    app.router.routes.append(WebSocketRoute("/{path:path}", websocket_to_app))


def adopt_environment(env: dict[str, str], cwd: str) -> None:
    """Takes the app's environment and working directory, and recomputes the
    settings that Gradio's modules read from the environment at import time
    (a forked gateway imported them earlier, for another app)."""
    import tempfile
    from pathlib import Path

    os.environ.clear()
    os.environ.update(env)
    os.environ["GRADIO_PROCESS_GATEWAY"] = "1"
    os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
    os.chdir(cwd)
    temp_dir = os.environ.get("GRADIO_TEMP_DIR") or str(
        Path(tempfile.gettempdir()) / "gradio"
    )
    for name in ("route_utils", "mcp", "screen_recording_utils"):
        module = sys.modules.get(f"gradio.{name}")
        if module is not None:
            module.DEFAULT_TEMP_DIR = temp_dir  # ty: ignore[missing-attribute]
    port = int(os.getenv("GRADIO_SERVER_PORT", "7860"))
    server_name = os.getenv("GRADIO_SERVER_NAME", "127.0.0.1")
    if (module := sys.modules.get("gradio.http_server")) is not None:
        module.INITIAL_PORT_VALUE = port  # ty: ignore[missing-attribute]
        module.TRY_NUM_PORTS = int(os.getenv("GRADIO_NUM_PORTS", "100"))  # ty: ignore[missing-attribute]
        module.LOCALHOST_NAME = server_name  # ty: ignore[missing-attribute]
    if (module := sys.modules.get("gradio.node_server")) is not None:
        module.INITIAL_PORT_VALUE = port  # ty: ignore[missing-attribute]
        module.TRY_NUM_PORTS = int(os.getenv("GRADIO_NODE_NUM_PORTS", "100"))  # ty: ignore[missing-attribute]
        module.LOCALHOST_NAME = os.getenv("GRADIO_NODE_SERVER_NAME", server_name)  # ty: ignore[missing-attribute]


def main(path: str) -> None:
    try:
        with open(path, "rb") as f:
            bootstrap = pickle.load(f)
    finally:
        os.unlink(path)
    description = protocol.decode(bootstrap.pop("description"))
    if protocol.files_by_value():
        from gradio.utils import get_upload_folder

        description = protocol.unpack_files(description, get_upload_folder())
    bootstrap.update(description)
    adopt_environment(bootstrap["env"], bootstrap["cwd"])
    blocks = build(bootstrap)
    signal.signal(signal.SIGTERM, lambda *_: shutdown(blocks))
    threading.Thread(
        target=watch_app_process,
        args=(bootstrap["worker_pid"], blocks),
        daemon=True,
    ).start()
    blocks.queue(**bootstrap["queue_kwargs"])
    blocks._queue.can_start = blocks._process_pool.can_start  # ty: ignore[missing-attribute]
    blocks._queue.could_start = blocks._process_pool.could_start  # ty: ignore[missing-attribute]
    blocks._queue.frees_slot_for = blocks._process_pool.frees_slot_for  # ty: ignore[missing-attribute]
    blocks._queue.end_event = blocks._process_pool.end_event  # ty: ignore[missing-attribute]
    pool: Pool = blocks._process_pool  # ty: ignore[missing-attribute]
    pool.add(
        Link(
            {
                "port": bootstrap["port"],
                "token": bootstrap["token"],
                "pid": bootstrap["worker_pid"],
                "http_port": bootstrap["http_port"],
                "http_token": bootstrap["http_token"],
            },
            pool,
            primary=True,
        )
    )
    sys.path[:0] = [p for p in bootstrap["sys_path"] if p not in sys.path]
    launch_kwargs = dict(pickle.loads(bootstrap["launch_kwargs"]))
    if launch_kwargs.get("auth") == protocol.FORWARDED:

        async def auth(username: str, password: str) -> bool:
            async with pool.borrowed() as link:
                return await link.call(
                    "auth", {"username": username, "password": password}
                )

        launch_kwargs["auth"] = auth
    if launch_kwargs.get("auth_dependency") == protocol.FORWARDED:

        async def auth_dependency(request) -> str | None:
            async with pool.borrowed() as link:
                result = await link.call(
                    "auth_dependency", protocol.request_snapshot(request)
                )
            for key, value in result["state"].items():
                setattr(request.state, key, value)
            return result["user"]

        launch_kwargs["auth_dependency"] = auth_dependency
    gateway_routers = []
    gateway_middleware: list = []
    if bootstrap["gateway_routers"]:
        from gradio.server import import_gateway

        for import_path in bootstrap["gateway_routers"]:
            router, middleware = import_gateway(import_path)
            gateway_routers.append(router)
            gateway_middleware += middleware
    if gateway_middleware:
        launch_kwargs["app_kwargs"] = {
            **(launch_kwargs.get("app_kwargs") or {}),
            "middleware": gateway_middleware,
        }
    if bootstrap["check_dependencies"]:
        from fastapi import Depends

        from gradio.processing.proxy import TOKEN_HEADER, check_dependencies

        async def app_dependencies(request: Request) -> None:
            async with pool.borrowed() as link:
                address = link.address
                await check_dependencies(
                    request,
                    f"http://127.0.0.1:{address['http_port']}",
                    [(TOKEN_HEADER, address["http_token"].encode())],
                )

        app_kwargs = dict(launch_kwargs.get("app_kwargs") or {})
        app_kwargs["dependencies"] = [Depends(app_dependencies)]
        launch_kwargs["app_kwargs"] = app_kwargs
    app, local_url, share_url = blocks.launch(prevent_thread_lock=True, **launch_kwargs)
    serve_as_is(blocks, bootstrap)
    pool.scale_limits()
    if bootstrap["autoscale"]:
        from gradio.processing.autoscale import Autoscaler

        Autoscaler(pool, blocks, bootstrap.get("autoscale_group")).start()
    add_forwarded_routes(app, bootstrap, pool, gateway_routers)
    app.session_listener = pool.session_changed
    pool.primary.send(
        (
            "ready",
            local_url,
            share_url,
            {
                key: getattr(blocks, key, None)
                for key in (
                    "server_name",
                    "server_port",
                    "protocol",
                    "local_api_url",
                    "share_api_url",
                    "ssr_mode",
                    "share",
                )
            },
        )
    )
    blocks.block_thread()
    shutdown(blocks)


if __name__ == "__main__":
    if sys.argv[1] == "--zygote":
        from gradio.processing.spare import run_zygote

        run_zygote(int(sys.argv[2]))
    else:
        main(sys.argv[1])
