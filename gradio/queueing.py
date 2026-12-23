from __future__ import annotations

import asyncio
import inspect
import math
import os
import platform
import random
import sys
import time
import traceback
import uuid
import warnings
from asyncio import Queue as AsyncQueue
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Barrier, Lock, Thread
from typing import TYPE_CHECKING, Any, Literal, cast

import fastapi
from anyio.to_thread import run_sync
from gradio_client import utils as client_utils

from gradio import caching, history, route_utils, routes, utils
from gradio.caching import CacheMissError, ProbeCache
from gradio.data_classes import (
    PredictBodyInternal,
)
from gradio.exceptions import Error
from gradio.helpers import TrackedIterable
from gradio.profiling import (
    PROFILING_ENABLED,
    RequestTrace,
    collector,
    get_current_trace,
    set_current_trace,
)
from gradio.server_messages import (
    CloseStreamMessage,
    EstimationMessage,
    EventMessage,
    LogMessage,
    ProcessCompletedMessage,
    ProcessGeneratingMessage,
    ProcessStartsMessage,
    ProgressMessage,
    ProgressUnit,
    ServerMessage,
    UnexpectedErrorMessage,
)
from gradio.utils import (
    LRUCache,
    ShmFdQueue,
    error_payload,
    get_upload_folder,
    is_allowed_file,
    is_eta_number,
    run_coro_in_background,
    safe_aclose_iterator,
    set_task_name,
)

from .block_function import BlockFunction

if TYPE_CHECKING:
    from gradio.blocks import Blocks


class Event:
    def __init__(
        self,
        session_hash: str | None,
        fn: BlockFunction,
        request: fastapi.Request,
        username: str | None,
    ):
        self._id = uuid.uuid4().hex
        self.session_hash: str = session_hash or self._id
        self.fn = fn
        self.request = request
        self.username = username
        self.concurrency_id = fn.concurrency_id
        self.data: PredictBodyInternal | None = None
        self.progress: ProgressMessage | None = None
        self.progress_pending: bool = False
        self.alive = True
        self.closed = False
        self.n_calls = 0
        self.run_time: float = 0
        # A stream's first call, which its time limit does not count: it may
        # include getting ready (a generator waiting for its GPU)
        self.uncounted_time: float = 0
        self.enqueue_time: float = time.monotonic()
        self.signal = asyncio.Event()
        self.own_stream = False
        # A lease whose stream the queue ended at its time limit for an event
        # waiting for its slot: its page joins the queue again
        self.handed_over = False
        # Whether the page heard that the stream goes on past its time limit
        # (see Queue._went_on)
        self.told_it_goes_on = False
        # A WebRTC stream that a client called once with a file instead of
        # streaming to it: an ordinary event (see webrtc.transport)
        self.called_once = False
        # Such a call whose time limit ran out while an event waits for its
        # slot: its run ends with its next step (see Queue.ending)
        self.ending = False
        self.eta_hint: float | None = None

    @property
    def streaming(self):
        return self.fn.connection == "stream" and not self.called_once

    @property
    def is_finished(self):
        if not self.streaming:
            raise ValueError("Cannot access if_finished during a non-streaming event")
        return self.closed or self.out_of_time

    @property
    def out_of_time(self) -> bool:
        """Whether the queue ends a stream because its time limit ran out (a
        lease enforces its own, but a stream called once has no lease)."""
        if self.fn.time_limit is None or (self.fn.lease and not self.called_once):
            return False
        return self.run_time - self.uncounted_time >= self.fn.time_limit


class EventHandle:
    """A queued event as the function running in it sees it, for work that
    outlives a single call of the event (a WebRTC stream). With
    executor="process", the app's process gets a stand-in with the same
    methods, which relays them to the gateway's queue."""

    def __init__(self, event: Event, queue: Queue):
        self._event = event
        self._queue = queue
        self.id = event._id
        self.session_hash: str | None = event.session_hash
        group = queue.event_queue_per_concurrency_id.get(event.concurrency_id)
        self.concurrency_limit = group.concurrency_limit if group else None

    def wake(self) -> None:
        """Has the queue step the event's run again (a stream event)."""
        self._event.signal.set()

    def finish(self) -> None:
        """Makes the step running now the run's last: its outputs go out with
        the event's completion, as a stream's last outputs do."""
        self._event.closed = True

    def stream_admitted(self, stream_id: str) -> None:
        """Names the media stream the event runs, which its signalling asks
        for. With threads, signalling reaches the one process anyway."""

    def time_up(self) -> None:
        """The stream's time limit ran out with on_time_limit="rejoin" and the
        stream went on: the queue ends it if that lets a waiting event start."""
        self._queue.time_up(self._event)

    @property
    def live(self) -> bool:
        return self._event.alive and self.id in self._queue.event_ids_to_events


class EventQueue:
    def __init__(self, concurrency_id: str, concurrency_limit: int | None):
        self.queue: list[Event] = []
        self.concurrency_id = concurrency_id
        self.concurrency_limit = concurrency_limit
        self.current_concurrency = 0
        self.start_times_per_fn: defaultdict[BlockFunction, set[float]] = defaultdict(
            set
        )
        self.eta_hints_per_start_time: dict[float, float] = {}


@dataclass
class ResumableSession:
    history: list[EventMessage] = field(default_factory=list)
    expires_at: float | None = None
    active_streams: int = 0
    closing: bool = False
    # Whether a client that acknowledges results (and so may resume) has
    # attached. Only then is the history worth keeping.
    acknowledges: bool = False
    # The request (and its route) that `unload` events run with, kept for when
    # none of the session's events is left to take it from
    unload_request: tuple[fastapi.Request, str | None, str] | None = None

    def expire_after(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        self.expires_at = min(deadline, self.expires_at or deadline)


class ProcessTime:
    def __init__(self):
        self.process_time = 0
        self.count = 0
        self.avg_time = 0

    def add(self, time: float):
        self.process_time += time
        self.count += 1
        self.avg_time = self.process_time / self.count


class QueueEventForwarder:
    def __init__(self, dispatch: Callable[[str, EventMessage], None]):
        self._queue: ShmFdQueue[tuple[str, EventMessage] | None] = ShmFdQueue()
        self._dispatch = dispatch
        self._barrier = Barrier(2)
        self._flush_lock = Lock()

    def send(self, event_id: str, message: EventMessage) -> None:
        self._queue.put((event_id, message))

    def run(self) -> None:
        while True:
            try:
                message = self._queue.get()
                if message is None:
                    self._barrier.wait()
                else:
                    self._dispatch(*message)
            except Exception:
                traceback.print_exc()

    def flush(self) -> None:
        with self._flush_lock:
            self._queue.put(None)
            self._barrier.wait()

    def close(self) -> None:
        self._queue.close()


def _percentiles(values: list[float | None], percents: list[float]) -> list[float]:
    """The given percentiles of `values`, interpolated linearly between the two
    nearest values (the default of `numpy.percentile`, which this replaces). An event
    that has not finished has no process time yet (None), and, as with numpy and a
    NaN, every percentile is then NaN."""
    if not values or any(value is None for value in values):
        return [float("nan")] * len(percents)
    ordered = sorted(cast(list[float], values))
    results = []
    for percent in percents:
        position = (len(ordered) - 1) * percent / 100
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        fraction = position - lower
        low, high = ordered[lower], ordered[upper]
        # The same form of interpolation as numpy, so the results are identical.
        if fraction < 0.5:
            results.append(low + (high - low) * fraction)
        else:
            results.append(high - (high - low) * (1 - fraction))
    return results


class Queue:
    def __init__(
        self,
        live_updates: bool,
        concurrency_count: int,
        update_intervals: float,
        max_size: int | None,
        blocks: Blocks,
        default_concurrency_limit: int | None | Literal["not_set"] = "not_set",
    ):
        self.pending_messages_per_session: LRUCache[str, AsyncQueue[EventMessage]] = (
            LRUCache(2000)
        )
        self.pending_messages_per_event: dict[str, AsyncQueue[EventMessage]] = {}
        self.pending_event_ids_session: dict[str, set[str]] = {}
        self.resumable_sessions: dict[str, ResumableSession] = {}
        self.event_ids_to_events: dict[str, Event] = {}
        self.pending_message_lock = asyncio.Lock()
        self.event_queue_per_concurrency_id: dict[str, EventQueue] = {}
        self.can_start: Callable[[Event], bool] | None = None
        # `can_start` without its side effects, for checks of events that
        # are not starting
        self.could_start: Callable[[Event], bool] | None = None
        # With processes: whether ending a stream lets an event waiting in its
        # group start, as its group's count adds up the processes
        self.frees_slot_for: Callable[[Event], bool | None] | None = None
        self.end_event: Callable[[Event], None] | None = None
        self.stopped = False
        self.max_thread_count = concurrency_count
        self.update_intervals = update_intervals
        self.active_jobs: list[None | list[Event]] = []
        # WebRTC stream events with progress to send, which may hold no slot
        self.leases_with_progress: set[Event] = set()
        self.streams_waiting_for_worker = 0
        self.delete_lock = asyncio.Lock()
        self.server_app = None
        self.server_pid: int | None = None
        self._event_forwarder: QueueEventForwarder | None = None
        self.process_time_per_fn: defaultdict[BlockFunction, ProcessTime] = defaultdict(
            ProcessTime
        )
        self.live_updates = live_updates
        self.sleep_when_free = 0.05 if platform.system() == "Windows" else 0.001
        self.progress_update_sleep_when_free = (
            0.1 if platform.system() == "Windows" else 0.01
        )
        self.max_size = max_size
        self.blocks = blocks
        self._asyncio_tasks: set[asyncio.Task] = set()
        self.default_concurrency_limit = self._resolve_concurrency_limit(
            default_concurrency_limit
        )
        self.event_analytics: dict[str, dict[str, float | str | None]] = {}
        self.ANALYTICS_MAX_EVENTS = max(
            1, int(os.getenv("GRADIO_ANALYTICS_MAX_EVENTS", "10000"))
        )
        self.events_recorded_per_fn: defaultdict[str | None, int] = defaultdict(int)
        self.cached_event_analytics_summary = {"functions": {}}
        self.events_recorded = 0
        self.event_count_at_last_cache = 0
        self.resume_ttl = float(os.getenv("GRADIO_QUEUE_SESSION_RESUME_TTL", "3600"))
        self._session_cleanups: set[asyncio.Task] = set()
        self.close_grace_period = max(0.0, min(5.0, self.resume_ttl))
        self.ANAYLTICS_CACHE_FREQUENCY = int(
            os.getenv("GRADIO_ANALYTICS_CACHE_FREQUENCY", "1")
        )

    def compute_analytics_summary(self, records):
        if not records:
            return self.cached_event_analytics_summary
        if (
            self.events_recorded - self.event_count_at_last_cache
            >= self.ANAYLTICS_CACHE_FREQUENCY
        ):
            self.event_count_at_last_cache = self.events_recorded
            # Plain Python rather than numpy or pandas: core Gradio does not require
            # either, and this runs after every event.
            by_function: dict[str, list[dict]] = defaultdict(list)
            for record in records:
                if record.get("function") is not None:
                    by_function[record["function"]].append(record)
            metrics = {"functions": {}}
            for fn_name in sorted(by_function):
                fn_records = by_function[fn_name]
                success = sum(r["status"] == "success" for r in fn_records)
                failure = sum(r["status"] == "failed" for r in fn_records)
                total = success + failure
                success_rate = success / total if total > 0 else None
                percentiles = _percentiles(
                    [r["process_time"] for r in fn_records], [50, 90, 99]
                )
                metrics["functions"][fn_name] = {
                    "success_rate": success_rate,
                    "process_time_percentiles": {
                        "50th": percentiles[0],
                        "90th": percentiles[1],
                        "99th": percentiles[2],
                    },
                    "total_requests": self.events_recorded_per_fn.get(
                        fn_name, len(fn_records)
                    ),
                }
            self.cached_event_analytics_summary = metrics
        return self.cached_event_analytics_summary

    def start(self):
        self.active_jobs = [None] * self.max_thread_count

        run_coro_in_background(self.start_processing)
        run_coro_in_background(self.start_progress_updates)
        if not self.live_updates:
            run_coro_in_background(self.notify_clients)
        self.start_event_forwarder()

    def start_event_forwarder(self):
        if os.getenv("GRADIO_QUEUE_MULTIPROCESSING_ENABLED") != "true":
            return
        if self._event_forwarder is not None:
            return
        if sys.platform != "linux":
            warnings.warn("GRADIO_QUEUE_MULTIPROCESSING_ENABLED only works on Linux")
            return
        self._event_forwarder = QueueEventForwarder(self.dispatch_event_message)
        Thread(target=self._event_forwarder.run, daemon=True).start()

    @asynccontextmanager
    async def flush_event_forwarder(self):
        try:
            yield
        finally:
            if self._event_forwarder is not None:
                await asyncio.to_thread(self._event_forwarder.flush)

    def event_handle(self, event_id: str | None) -> EventHandle | None:
        if (worker := self.blocks._process_worker) is not None:
            # The gateway's queue owns the event; RemoteEventHandle stands in
            return cast("EventHandle | None", worker.event_handle(event_id))
        event = self.event_ids_to_events.get(event_id or "")
        return EventHandle(event, self) if event is not None else None

    def ending(self, event_id: str | None) -> bool:
        """Whether the run of event `event_id`, a stream called once without
        the page, is to end with this step: its time limit ran out while an
        event waits for its slot (see `process_events`)."""
        if (worker := self.blocks._process_worker) is not None:
            return worker.ending(event_id)
        event = self.event_ids_to_events.get(event_id or "")
        return event is not None and event.ending

    def create_event_queue_for_fn(self, block_fn: BlockFunction):
        concurrency_id = block_fn.concurrency_id
        concurrency_limit: int | None
        if block_fn.concurrency_limit == "default":
            concurrency_limit = self.default_concurrency_limit
        else:
            concurrency_limit = block_fn.concurrency_limit
        if concurrency_id not in self.event_queue_per_concurrency_id:
            self.event_queue_per_concurrency_id[concurrency_id] = EventQueue(
                concurrency_id, concurrency_limit
            )
        elif (
            concurrency_limit is not None
        ):  # Update concurrency limit if it is lower than existing limit
            existing_event_queue = self.event_queue_per_concurrency_id[concurrency_id]
            if (
                existing_event_queue.concurrency_limit is None
                or concurrency_limit < existing_event_queue.concurrency_limit
            ):
                existing_event_queue.concurrency_limit = concurrency_limit

    def close(self):
        self.stopped = True

    def send_message(
        self,
        event: Event,
        event_message: EventMessage,
    ):
        if not event.alive:
            return
        if isinstance(event_message, ProcessCompletedMessage):
            # Progress reported just before would otherwise follow it
            event.progress_pending = False
            self.leases_with_progress.discard(event)
        event_message.event_id = event._id
        # Kept for replaying to a client that resumes, so only for sessions
        # with such a client: the history would otherwise grow without bound
        resumable = self.resumable_sessions.get(event.session_hash)
        if resumable is not None and resumable.acknowledges:
            # Stream outputs are whole values, so keep only the latest of each
            if event_message.msg == ServerMessage.process_streaming:
                _merge_into_history(resumable.history, event_message)
            elif event.streaming and event_message.msg in (
                ServerMessage.log,
                ServerMessage.progress,
            ):
                # Not kept for a stream: they would pile up per chunk
                pass
            else:
                resumable.history.append(event_message)
        if event.own_stream:
            own_messages = self.pending_messages_per_event.get(event._id)
            if own_messages is not None:
                own_messages.put_nowait(event_message)
            return
        messages = self.pending_messages_per_session.get(event.session_hash)
        # Its session was dropped from the cache, so its page can no longer
        # read any message (e.g. an event of a long stream)
        if messages is not None:
            messages.put_nowait(event_message)

    def resume_session(self, session_hash: str, event_ids: list[str]) -> None:
        requested_ids = set(event_ids)
        # Messages sent before any resuming client attached are still waiting
        # rather than in the history; take them in before replaying it
        resumable = self.start_history(session_hash)
        # If a resuming client reconnects before the server has noticed an
        # sse_v4 `own_stream` request dropped (e.g. half-open mobile socket),
        # hand those events over to the session stream so future messages reach
        # the reconnected client instead of the dead request.
        for event_id in requested_ids:
            event = self.event_ids_to_events.get(event_id)
            if (
                event is not None
                and event.session_hash == session_hash
                and event_id in self.pending_messages_per_event
            ):
                self.move_to_session_stream(event_id, session_hash)
        # The replay goes in front of what is already waiting for the session's
        # other events. Messages still waiting for the replayed events are in
        # their history too, so they are not kept twice.
        previous = self.pending_messages_per_session.get(session_hash)
        messages = AsyncQueue()
        self.pending_messages_per_session[session_hash] = messages
        history = resumable.history
        kept = {id(message) for message in history}
        waiting: list[EventMessage] = []
        while previous is not None and not previous.empty():
            message = previous.get_nowait()
            if message.event_id not in requested_ids or (
                # A stream's logs are not in its history (see `send_message`),
                # but a page that reconnects while the stream runs shows them
                message.msg == ServerMessage.log and id(message) not in kept
            ):
                waiting.append(message)
        if previous is not None:
            previous.put_nowait(CloseStreamMessage())  # wake the superseded reader
        known_ids = {
            message.event_id for message in history if message.event_id is not None
        }
        known_ids.update(
            event_id
            for event_id, event in self.event_ids_to_events.items()
            if event.session_hash == session_hash
        )
        for message in history:
            if message.event_id in requested_ids:
                messages.put_nowait(message)
        for event_id in requested_ids - known_ids:
            messages.put_nowait(
                UnexpectedErrorMessage(
                    event_id=event_id,
                    message="Session event not found.",
                    session_not_found=True,
                )
            )
        for message in waiting:
            messages.put_nowait(message)

    async def acknowledge_event(self, event_id: str) -> None:
        event = self.event_ids_to_events.get(event_id)
        session_hash = (
            event.session_hash
            if event is not None
            else next(
                (
                    current_session_hash
                    for current_session_hash, resumable in self.resumable_sessions.items()
                    if event_id
                    in self.pending_event_ids_session.get(current_session_hash, set())
                    or any(
                        message.event_id == event_id for message in resumable.history
                    )
                ),
                None,
            )
        )
        if session_hash is None:
            return
        pending_ids = self.pending_event_ids_session.get(session_hash)
        if pending_ids is not None:
            pending_ids.discard(event_id)
        if resumable := self.resumable_sessions.get(session_hash):
            resumable.history = [
                message for message in resumable.history if message.event_id != event_id
            ]
        has_unacknowledged_history = resumable and any(
            message.event_id for message in resumable.history
        )
        if (
            not pending_ids
            and not has_unacknowledged_history
            and not (resumable and resumable.active_streams)
        ):
            self.pending_event_ids_session.pop(session_hash, None)
            await self.delete_session(session_hash)
        else:
            await self.clean_events(event_id=event_id)

    def start_history(self, session_hash: str) -> ResumableSession:
        """Starts keeping the session's history, for a client that acknowledges
        results (and so may resume). The messages still waiting to be delivered
        are taken in, so that the history holds everything the client gets."""
        resumable = self.resumable_sessions.setdefault(session_hash, ResumableSession())
        if not resumable.acknowledges:
            waiting = self.pending_messages_per_session.get(session_hash)
            if waiting is not None:
                resumable.history.extend(
                    m for m in list(waiting._queue) if m.event_id is not None
                )
            resumable.acknowledges = True
        return resumable

    def move_to_session_stream(self, event_id: str, session_hash: str) -> None:
        """Hands an sse_v4 event whose request closed early over to its session's
        `queue/data` stream, where a page resuming it after a refresh reads the
        rest. Everything it sent so far is already in the session's history,
        except a stream's logs (see `send_message`), so the ones still waiting
        move with it."""
        own_messages = self.pending_messages_per_event.pop(event_id, None)
        if session_hash not in self.pending_messages_per_session:
            self.pending_messages_per_session[session_hash] = AsyncQueue()
        resumable = self.resumable_sessions.get(session_hash)
        if own_messages is not None and resumable is not None:
            kept = {id(message) for message in resumable.history}
            # asyncio.Queue keeps its items in _queue, which has no public view
            for message in list(own_messages._queue):  # ty: ignore[missing-attribute]
                if message.msg == ServerMessage.log and id(message) not in kept:
                    self.pending_messages_per_session[session_hash].put_nowait(message)
        if own_messages is not None:
            own_messages.put_nowait(CloseStreamMessage())
        event = self.event_ids_to_events.get(event_id)
        if event is not None:
            event.own_stream = False
            self.pending_event_ids_session.setdefault(session_hash, set()).add(event_id)

    def mark_session_attached(self, session_hash: str) -> None:
        resumable = self.start_history(session_hash)
        resumable.active_streams += 1
        resumable.expires_at = None
        resumable.closing = False

    def has_resumable_events(self, session_hash: str) -> bool:
        """Whether `session_hash` still has running or unacknowledged events."""
        if self.pending_event_ids_session.get(session_hash):
            return True
        resumable = self.resumable_sessions.get(session_hash)
        return bool(
            resumable
            and resumable.acknowledges
            and (
                resumable.active_streams
                or any(message.event_id for message in resumable.history)
            )
        )

    def mark_session_closing(self, session_hash: str) -> None:
        resumable = self.resumable_sessions.get(session_hash)
        # A job that finished but whose result the page has not acknowledged
        # leaves only its buffered messages behind, which a reload would replay.
        has_unacknowledged = resumable is not None and any(
            message.event_id for message in resumable.history
        )
        if not self.pending_event_ids_session.get(session_hash) and not (
            has_unacknowledged
        ):
            return
        resumable = self.resumable_sessions.setdefault(session_hash, ResumableSession())
        resumable.closing = True
        if not resumable.active_streams:
            resumable.expire_after(self.close_grace_period)

    async def mark_session_detached(self, session_hash: str) -> None:
        resumable = self.resumable_sessions.setdefault(session_hash, ResumableSession())
        resumable.active_streams = max(0, resumable.active_streams - 1)
        if resumable.active_streams:
            return
        if self.pending_event_ids_session.get(session_hash) or resumable.history:
            resumable.expire_after(
                self.close_grace_period if resumable.closing else self.resume_ttl
            )
        else:
            await self.delete_session(session_hash)

    async def delete_session(
        self, session_hash: str, *, run_unload: bool = False
    ) -> None:
        resumable = self.resumable_sessions.get(session_hash)
        if run_unload and (resumable is None or resumable.active_streams):
            # A reader may have reattached before the expiry task started.
            return
        unload_request = None
        app = self.server_app
        if (
            app is not None
            and not app.heartbeat_sessions.get(session_hash)
            and (
                run_unload
                or (resumable is not None and resumable.unload_request is not None)
            )
            and app.claim_unload(session_hash)
        ):
            # Queue history may expire before the page leaves. Only a session
            # without a live heartbeat should lose its media and cached state.
            unload_request = self._prepare_unload(session_hash)
            app.mark_session_closed(session_hash)
            caching.clear_session_caches(session_hash)

        # Finish all cleanup before awaiting user code. A page can reconnect
        # and start new work under the same hash while unload is running.
        self.resumable_sessions.pop(session_hash, None)
        self.pending_messages_per_session.pop(session_hash, None)
        await self.clean_events(session_hash=session_hash)
        if unload_request is not None:
            await self._run_unload(session_hash, *unload_request)

    def remember_unload_request(
        self,
        session_hash: str,
        request: fastapi.Request,
        username: str | None,
        route_path: str,
    ) -> None:
        """Keeps a request to run the session's `unload` events with, since the
        session may outlive all of its events (e.g. a finished job that no page
        came back to acknowledge)."""
        resumable = self.resumable_sessions.setdefault(session_hash, ResumableSession())
        resumable.unload_request = (request, username, route_path)

    def _prepare_unload(
        self, session_hash: str
    ) -> tuple[fastapi.Request, str | None, str] | None:
        event = next(
            (
                event
                for event in self.event_ids_to_events.values()
                if event.session_hash == session_hash
            ),
            None,
        )
        resumable = self.resumable_sessions.get(session_hash)
        unload_request = None
        if event is not None:
            unload_request = (
                event.request,
                event.username,
                route_utils.get_api_call_path(request=event.request),
            )
        elif resumable is not None:
            unload_request = resumable.unload_request
        # Before unload, which may need the process slot a running stream holds
        for event_id in self.pending_event_ids_session.get(session_hash, set()):
            pending_event = self.event_ids_to_events.get(event_id)
            if pending_event is not None:
                pending_event.run_time = float("inf")
                pending_event.closed = True
                pending_event.signal.set()
        return unload_request

    async def _run_unload(
        self,
        session_hash: str,
        request: fastapi.Request,
        username: str | None,
        route_path: str,
    ) -> None:
        app = self.server_app
        if app is None:
            return
        body = PredictBodyInternal(session_hash=session_hash, data=[], request=request)
        gr_request = route_utils.Request(request, username, session_hash=session_hash)
        root_path = route_utils.get_root_url(
            request=request,
            route_path=route_path,
            root_path=app.root_path,
        )
        unload_fns = [
            fn
            for fn in app.get_blocks().fns.values()
            if any(target[1] == "unload" for target in fn.targets)
        ]
        results = await asyncio.gather(
            *(
                route_utils.call_process_api(
                    app=app,
                    body=body,
                    gr_request=gr_request,
                    fn=fn,
                    root_path=root_path,
                    run=route_utils.RunStep.alone(),
                )
                for fn in unload_fns
            ),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                print(f"An unload event of session {session_hash} failed:")
                traceback.print_exception(result)

    def expire_detached_sessions(self) -> list[asyncio.Task]:
        """Starts ending the detached sessions whose time is up. They end in the
        background, so that their `unload` events never hold up the queue."""
        now = time.monotonic()
        tasks = []
        for session_hash, resumable in list(self.resumable_sessions.items()):
            if resumable.expires_at is None or resumable.expires_at > now:
                continue
            resumable.expires_at = None  # so that it is not picked again
            task = asyncio.create_task(
                self.delete_session(session_hash, run_unload=True)
            )
            self._session_cleanups.add(task)
            task.add_done_callback(self._session_cleanups.discard)
            tasks.append(task)
        return tasks

    async def clean_expired_detached_sessions(self) -> None:
        await asyncio.gather(*self.expire_detached_sessions())

    def _resolve_concurrency_limit(
        self, default_concurrency_limit: int | None | Literal["not_set"]
    ) -> int | None:
        """
        Handles the logic of resolving the default_concurrency_limit as this can be specified via a combination
        of the `default_concurrency_limit` parameter of the `Blocks.queue()` or the `GRADIO_DEFAULT_CONCURRENCY_LIMIT`
        environment variable. The parameter in `Blocks.queue()` takes precedence over the environment variable.
        Parameters:
            default_concurrency_limit: The default concurrency limit, as specified by a user in `Blocks.queue()`.
        """
        if default_concurrency_limit != "not_set":
            return default_concurrency_limit
        if default_concurrency_limit_env := os.environ.get(
            "GRADIO_DEFAULT_CONCURRENCY_LIMIT"
        ):
            if default_concurrency_limit_env.lower() == "none":
                return None
            else:
                return int(default_concurrency_limit_env)
        else:
            return 1

    def __len__(self):
        total_len = 0
        for event_queue in self.event_queue_per_concurrency_id.values():
            total_len += len(event_queue.queue)
        return total_len

    async def push(
        self,
        body: PredictBodyInternal,
        request: fastapi.Request,
        username: str | None,
        own_stream: bool = False,
    ) -> tuple[
        bool,
        str | list[dict[str, Any]],
        Literal["success", "error", "queue_full", "validator_error"],
    ]:
        if body.fn_index is None:
            return False, "No function index provided.", "error"
        if self.max_size is not None and len(self) >= self.max_size:
            return (
                False,
                f"Queue is full. Max size is {self.max_size} and size is {len(self)}.",
                "queue_full",
            )

        fn = route_utils.get_fn(self.blocks, None, body)
        self.create_event_queue_for_fn(fn)
        if fn.validator is not None:
            gr_request = route_utils.compile_gr_request(
                body=body,
                fn=fn,
                username=username,
                request=None,
            )
            assert body.request is not None  # noqa: S101
            api_route_path = route_utils.get_api_call_path(request=body.request)
            root_path = route_utils.get_root_url(
                request=body.request,
                route_path=api_route_path,
                root_path=self.blocks.app.root_path,
            )
            validator_fn = create_validator_fn(fn)
            try:
                response = await route_utils.call_process_api(
                    app=self.blocks.app,
                    body=body,
                    gr_request=gr_request,
                    fn=validator_fn,
                    root_path=root_path,
                    run=route_utils.RunStep.alone(),
                )

                validation_response: list[dict[str, Any]] | dict[str, Any] | None = (
                    response.get("data")
                )

                if validation_response is not None:
                    (is_valid, validation_data) = process_validation_response(
                        validation_response, fn
                    )
                    if is_valid is False:
                        return (
                            False,
                            validation_data,
                            "validator_error",
                        )

            except Exception as e:
                print(str(e))
                return False, str(e), "error"
        event = Event(
            body.session_hash,
            fn,
            request,
            username,
        )
        event.data = body
        event.called_once = fn.called_once(body.event_data)
        if fn.eta is not None and not is_eta_number(fn.eta):
            event.eta_hint = await self.request_eta_hint(fn, body)
            if self.max_size is not None and len(self) >= self.max_size:
                return (
                    False,
                    f"Queue is full. Max size is {self.max_size} and size is {len(self)}.",
                    "queue_full",
                )
        if body.session_hash is None:
            body.session_hash = event.session_hash
        if own_stream:
            event.own_stream = True
            self.pending_messages_per_event[event._id] = AsyncQueue()
        async with self.pending_message_lock:
            if (
                not own_stream
                and body.session_hash not in self.pending_messages_per_session
            ):
                self.pending_messages_per_session[body.session_hash] = AsyncQueue()
            if not own_stream:
                self.pending_event_ids_session.setdefault(body.session_hash, set()).add(
                    event._id
                )
        self.event_ids_to_events[event._id] = event
        body.event_id = event._id if not fn.batch else None

        if hasattr(fn.fn, "cache"):
            try:
                cache_start = time.time()
                gr_request = route_utils.compile_gr_request(
                    body=body,
                    fn=fn,
                    username=username,
                    request=None,
                )
                assert body.request is not None  # noqa: S101
                api_route_path = route_utils.get_api_call_path(request=body.request)
                root_path = route_utils.get_root_url(
                    request=body.request,
                    route_path=api_route_path,
                    root_path=self.blocks.app.root_path,
                )
                with ProbeCache():
                    response = await route_utils.call_process_api(
                        app=self.blocks.app,
                        body=body,
                        gr_request=gr_request,
                        fn=fn,
                        root_path=root_path,
                        record_history=not event.streaming,
                        # A cache hit replays the whole run, even for a stream
                        run=route_utils.RunStep.start(),
                    )
                    while response and response.get("is_generating", False):
                        self.send_message(
                            event,
                            ProcessGeneratingMessage(
                                output=response,
                                success=True,
                            ),
                        )
                        response = await route_utils.call_process_api(
                            app=self.blocks.app,
                            body=body,
                            gr_request=gr_request,
                            fn=fn,
                            root_path=root_path,
                            record_history=not event.streaming,
                            run=route_utils.RunStep.next(),
                        )
                cache_duration = time.time() - cache_start
                avg_time = (
                    self.process_time_per_fn[fn].avg_time
                    if fn in self.process_time_per_fn
                    else None
                )
                self.send_message(
                    event,
                    ProcessCompletedMessage(
                        output=response,
                        success=True,
                        used_cache="full",
                        cache_duration=cache_duration,
                        avg_time=avg_time,
                    ),
                )
                return True, event._id, "success"
            except CacheMissError:
                pass  # Fall through to normal queue path
            except Exception:
                self.pending_messages_per_event.pop(event._id, None)
                raise

        try:
            event_queue = self.event_queue_per_concurrency_id[event.concurrency_id]
        except KeyError as e:
            self.pending_messages_per_event.pop(event._id, None)
            raise KeyError(
                "Event not found in queue. If you are deploying this Gradio app with multiple replicas, please enable stickiness to ensure that all requests from the same user are routed to the same instance."
            ) from e
        event_queue.queue.append(event)
        self.event_analytics[event._id] = {
            "time": time.time(),
            "status": "queued",
            "process_time": None,
            "function": fn.api_name,
            "session_hash": body.session_hash,
        }
        self.events_recorded += 1
        self.events_recorded_per_fn[fn.api_name] += 1
        while len(self.event_analytics) > self.ANALYTICS_MAX_EVENTS:
            self.event_analytics.pop(next(iter(self.event_analytics)))

        self.broadcast_estimations(event.concurrency_id, len(event_queue.queue) - 1)
        return True, event._id, "success"

    async def remove_from_queue(self, event_id: str) -> bool:
        """Removes an event that is still waiting in line; False if it is not."""
        event = self.event_ids_to_events.get(event_id)
        if event:
            async with self.delete_lock:
                q = self.event_queue_per_concurrency_id[event.concurrency_id]
                try:
                    q.queue.remove(event)
                    self.event_ids_to_events.pop(event_id, None)
                except ValueError:
                    return False
            if (a := self.event_analytics.get(event_id)) is not None:
                a["status"] = "cancelled"
            if self.live_updates:
                self.broadcast_estimations(event.concurrency_id)
            return True
        return False

    def _cancel_asyncio_tasks(self):
        for task in list(self._asyncio_tasks):
            task.cancel()
        self._asyncio_tasks.clear()

    def set_server_app(self, app: routes.App):
        self.server_pid = os.getpid()
        self.server_app = app

    def get_active_worker_count(self) -> int:
        count = 0
        for worker in self.active_jobs:
            if worker is not None:
                count += 1
        return count

    def get_events(self) -> tuple[list[Event], bool, str] | None:
        concurrency_ids = list(self.event_queue_per_concurrency_id.keys())
        random.shuffle(concurrency_ids)
        for concurrency_id in concurrency_ids:
            event_queue = self.event_queue_per_concurrency_id[concurrency_id]
            if len(event_queue.queue) and (
                event_queue.concurrency_limit is None
                or event_queue.current_concurrency < event_queue.concurrency_limit
            ):
                first_event = next(
                    (
                        event
                        for event in event_queue.queue
                        if self.can_start is None or self.can_start(event)
                    ),
                    None,
                )
                if first_event is None:
                    continue
                block_fn = first_event.fn
                events = [first_event]
                batch = block_fn.batch
                if batch:
                    events += [
                        event
                        for event in event_queue.queue[1:]
                        if event.fn == first_event.fn
                    ][: block_fn.max_batch_size - 1]

                for event in events:
                    event_queue.queue.remove(event)

                return events, batch, concurrency_id

    async def start_processing(self) -> None:
        try:
            while not self.stopped:
                self.expire_detached_sessions()
                if len(self) == 0:
                    await asyncio.sleep(self.sleep_when_free)
                    continue

                # Streams waiting to resume take free slots before new events
                if None not in self.active_jobs or self.streams_waiting_for_worker:
                    await asyncio.sleep(self.sleep_when_free)
                    continue

                # Using mutex to avoid editing a list in use
                async with self.delete_lock:
                    # A stream may have taken the free slot while this waited
                    # for the lock
                    event_batch = (
                        self.get_events() if None in self.active_jobs else None
                    )

                if event_batch:
                    events, batch, concurrency_id = event_batch
                    self.active_jobs[self.active_jobs.index(None)] = events
                    event_queue = self.event_queue_per_concurrency_id[concurrency_id]
                    event_queue.current_concurrency += 1
                    start_time = time.time()
                    fn = events[0].fn
                    event_queue.start_times_per_fn[fn].add(start_time)
                    hints = [e.eta_hint for e in events if e.eta_hint is not None]
                    if hints:
                        event_queue.eta_hints_per_start_time[start_time] = max(hints)
                    for event in events:
                        if (a := self.event_analytics.get(event._id)) is not None:
                            a["status"] = "processing"
                    process_event_task = run_coro_in_background(
                        self.process_events, events, batch, start_time, fn
                    )
                    set_task_name(
                        process_event_task,
                        events[0].session_hash,
                        fn._id,
                        events[0]._id,
                        batch,
                    )

                    self._asyncio_tasks.add(process_event_task)
                    process_event_task.add_done_callback(self._asyncio_tasks.discard)
                    if self.live_updates:
                        self.broadcast_estimations(concurrency_id)
                else:
                    await asyncio.sleep(self.sleep_when_free)
        finally:
            self.stopped = True
            self._cancel_asyncio_tasks()
            if self._event_forwarder is not None:
                self._event_forwarder.close()

    async def start_progress_updates(self) -> None:
        """
        Because progress updates can be very frequent, we do not necessarily want to send a message per update.
        Rather, we check for progress updates at regular intervals, and send a message if there is a pending update.
        Consecutive progress updates between sends will overwrite each other so only the most recent update will be sent.
        """
        while not self.stopped:
            events = [evt for job in self.active_jobs if job is not None for evt in job]
            while self.leases_with_progress:
                events.append(self.leases_with_progress.pop())

            if len(events) == 0:
                await asyncio.sleep(self.progress_update_sleep_when_free)
                continue

            for event in events:
                self.send_pending_progress(event)

            await asyncio.sleep(self.progress_update_sleep_when_free)

    def send_pending_progress(self, event: Event) -> None:
        if event.progress_pending and event.progress:
            event.progress_pending = False
            self.send_message(event, event.progress)

    def dispatch_event_message(
        self,
        event_id: str,
        message: EventMessage,
    ):
        if self.server_pid is not None and self.server_pid != os.getpid():
            if self._event_forwarder is None:
                warnings.warn(
                    "Queue event from forked process without GRADIO_QUEUE_MULTIPROCESSING_ENABLED"
                )
                return
            self._event_forwarder.send(event_id, message)
            return
        if (worker := self.blocks._process_worker) is not None:
            worker.forward_message(event_id, message)
            return
        match message:
            case ProgressMessage():
                event = self.event_ids_to_events.get(event_id)
                # A WebRTC stream's function runs while its event has no slot
                if event is None or not (
                    event.fn.lease
                    or any(event in job for job in self.active_jobs if job)
                ):
                    return
                event.progress = message
                event.progress_pending = True
                if event.fn.lease:
                    self.leases_with_progress.add(event)
            case _:
                # Not only running events: a stream's handler logs between calls
                event = self.event_ids_to_events.get(event_id)
                if event is not None:
                    self.send_message(event, message)

    def set_progress(
        self,
        event_id: str,
        iterables: list[TrackedIterable] | None,
    ):
        if iterables is None:
            return
        progress_data: list[ProgressUnit] = []
        for iterable in iterables:
            progress_unit = ProgressUnit(
                index=iterable.index,
                length=iterable.length,
                unit=iterable.unit,
                progress=iterable.progress,
                desc=iterable.desc,
            )
            progress_data.append(progress_unit)
        message = ProgressMessage(progress_data=progress_data)
        self.dispatch_event_message(event_id, message)

    def log_message(
        self,
        event_id: str,
        log: str,
        title: str,
        level: Literal["info", "warning", "success"],
        duration: float | None = 10,
        visible: bool = True,
    ):
        log_message = LogMessage(
            log=log,
            level=level,
            duration=duration,
            visible=visible,
            title=title,
        )
        self.dispatch_event_message(event_id, log_message)

    async def clean_events(
        self, *, session_hash: str | None = None, event_id: str | None = None
    ) -> None:
        def matches(event: Event) -> bool:
            if event._id == event_id:
                return True
            return event.session_hash == session_hash and not event.own_stream

        events = {
            event._id: event
            for event in self.event_ids_to_events.values()
            if matches(event)
        }
        for job in self.active_jobs:
            for event in job or []:
                if matches(event):
                    events[event._id] = event

        for event in events.values():
            event.alive = False
            # Wake a waiting stream; a lease's wait has no timeout
            event.signal.set()

        left_lines: set[str] = set()
        async with self.delete_lock:
            for event in events.values():
                queue = self.event_queue_per_concurrency_id[event.concurrency_id].queue
                if event in queue:
                    queue.remove(event)
                    left_lines.add(event.concurrency_id)
                self.event_ids_to_events.pop(event._id, None)

            if session_hash:
                self.pending_event_ids_session.pop(session_hash, None)
            elif event_id:
                for current_session_hash, pending_ids in list(
                    self.pending_event_ids_session.items()
                ):
                    pending_ids.discard(event_id)
                    if not pending_ids:
                        self.pending_event_ids_session.pop(current_session_hash)
        if self.live_updates:
            for concurrency_id in left_lines:
                self.broadcast_estimations(concurrency_id)

    async def notify_clients(self) -> None:
        """
        Notify clients about events statuses in the queue periodically.
        """
        while not self.stopped:
            await asyncio.sleep(self.update_intervals)
            if len(self) > 0:
                for concurrency_id in self.event_queue_per_concurrency_id:
                    self.broadcast_estimations(concurrency_id)

    def broadcast_estimations(
        self, concurrency_id: str, after: int | None = None
    ) -> None:
        wait_so_far = 0
        event_queue = self.event_queue_per_concurrency_id[concurrency_id]
        time_till_available_worker: float | None = 0

        if event_queue.current_concurrency == event_queue.concurrency_limit:
            expected_end_times = []
            for fn, start_times in event_queue.start_times_per_fn.items():
                for start_time in start_times:
                    # A stream holds its slot until it is closed or hits its time limit
                    process_time = (
                        fn.time_limit
                        if fn.connection == "stream"
                        else event_queue.eta_hints_per_start_time.get(
                            start_time, self.estimate_process_time(fn)
                        )
                    )
                    if (
                        fn.connection == "stream"
                        and fn.time_limit
                        and fn.on_time_limit == "rejoin"
                    ):
                        # One that went on past it ends with its current period,
                        # now that an event waits
                        periods = math.ceil((time.time() - start_time) / fn.time_limit)
                        process_time = fn.time_limit * max(periods, 1)
                    if process_time is None:
                        time_till_available_worker = None
                        break
                    expected_end_times.append(start_time + process_time)
                if time_till_available_worker is None:
                    break
            if time_till_available_worker is not None and len(expected_end_times) > 0:
                time_of_first_completion = min(expected_end_times)
                time_till_available_worker = max(
                    time_of_first_completion - time.time(), 0
                )

        for rank, event in enumerate(event_queue.queue):
            process_time_for_fn = self.estimate_process_time(event.fn, event)
            if process_time_for_fn is None and event.streaming:
                process_time_for_fn = 0

            # eta is the time remaining from now until the result will be returned
            # process_time_for_fn = time to run fn once worker assigned to it
            # wait_so_far = time till event gets to the head of the queue
            # time_till_available_worker = time for a worker to be assigned to it once its at the head
            # For streaming events, we modify this calculation slightly to be the time until the first
            # chunk is processed.
            rank_eta = (
                process_time_for_fn + wait_so_far + time_till_available_worker
                if process_time_for_fn is not None
                and wait_so_far is not None
                and time_till_available_worker is not None
                else None
            )

            if after is None or rank >= after:
                self.send_message(
                    event,
                    EstimationMessage(
                        rank=rank, rank_eta=rank_eta, queue_size=len(event_queue.queue)
                    ),
                )
            if event_queue.concurrency_limit is None:
                wait_so_far = 0
            elif event.streaming and event.fn.time_limit is None:
                wait_so_far = None
            elif wait_so_far is not None and process_time_for_fn is not None:
                held_for = (
                    cast(float, event.fn.time_limit)
                    if event.streaming
                    else process_time_for_fn
                )
                wait_so_far += held_for / event_queue.concurrency_limit
            else:
                wait_so_far = None

    def estimate_process_time(
        self, fn: BlockFunction, event: Event | None = None
    ) -> float | None:
        """
        Expected run time of `fn` once a worker picks it up: the event's `eta=` hint if
        the listener supplied one, otherwise the average of past runs.
        """
        if event is not None and event.eta_hint is not None:
            return event.eta_hint
        if is_eta_number(fn.eta):
            return float(cast(float, fn.eta))
        if fn in self.process_time_per_fn:
            return self.process_time_per_fn[fn].avg_time
        return None

    async def request_eta_hint(
        self, fn: BlockFunction, body: PredictBodyInternal
    ) -> float | None:
        """
        The listener's `eta=` callable, called with the request's raw input values.
        With executor="process" this queue runs in the gateway, while the callable
        stays in the app's process, so it is called there.
        """
        pool = getattr(self.blocks, "_process_pool", None)
        try:
            if pool is not None:
                from gradio.processing.gateway import forward_eta

                return await asyncio.wait_for(forward_eta(pool, fn, body), ETA_TIMEOUT)
            return await run_eta_hint(
                fn, body.data, self.blocks.blocked_paths, ETA_TIMEOUT
            )
        except Exception:  # noqa: BLE001
            return None

    def get_status(self) -> EstimationMessage:
        return EstimationMessage(
            queue_size=len(self),
        )

    @staticmethod
    async def wait_for_event(event: Event) -> str:
        await event.signal.wait()
        return "signal"

    @staticmethod
    async def timeout(timeout: float | None) -> str:
        if timeout is None:
            await asyncio.Event().wait()
        else:
            await asyncio.sleep(timeout)
        return "timeout"

    @staticmethod
    async def wait_for_event_or_timeout(
        event: Event, timeout: float | None
    ) -> Literal["signal", "timeout"]:
        t1 = asyncio.create_task(Queue.wait_for_event(event))
        t2 = asyncio.create_task(Queue.timeout(timeout))
        try:
            done, _ = await asyncio.wait(
                [t1, t2],
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            # Otherwise the losing task sleeps out the whole timeout
            for task in (t1, t2):
                task.cancel()
        event.signal.clear()
        # Both may be done: a wake wins
        return "signal" if t1 in done else "timeout"

    @staticmethod
    async def wait_for_batch(
        events: list[Event], timeouts: list[float | None]
    ) -> tuple[list[Event], list[Event]]:
        tasks = []
        for event, timeout in zip(events, timeouts, strict=False):
            tasks.append(
                asyncio.create_task(Queue.wait_for_event_or_timeout(event, timeout))
            )
        try:
            await asyncio.wait(
                tasks,
                return_when=asyncio.ALL_COMPLETED,
            )
        finally:
            # On /cancel, the waits must not outlive the event's task
            for task in tasks:
                task.cancel()
        # In the order of `events`: the set that asyncio.wait returns has none
        results = [task.result() for task in tasks]
        awake_events = []
        closed_events = []
        for result, event in zip(results, events, strict=False):
            if result == "signal":
                awake_events.append(event)
            else:
                closed_events.append(event)
        return awake_events, closed_events

    async def take_worker_back(self, job: list[Event]) -> bool:
        """
        Waits for a worker slot for a stream that got its next chunk. Returns
        False, without a slot, when its events were dropped meanwhile.
        """
        self.streams_waiting_for_worker += 1
        try:
            while None not in self.active_jobs:
                if not any(event.alive for event in job):
                    return False
                await asyncio.sleep(self.sleep_when_free)
            if not any(event.alive for event in job):
                return False
            self.active_jobs[self.active_jobs.index(None)] = job
            return True
        finally:
            self.streams_waiting_for_worker -= 1

    async def process_events(
        self,
        events: list[Event],
        batch: bool,
        begin_time: float,
        fn: BlockFunction,
    ) -> None:
        awake_events: list[Event] = []
        success = False
        job = events
        try:
            for event in events:
                if event.alive:
                    self.send_message(
                        event,
                        ProcessStartsMessage(eta=self.estimate_process_time(fn, event)),
                    )
                    awake_events.append(event)
            if not awake_events:
                return

            events = awake_events
            body = events[0].data
            if body is None:
                raise ValueError("No event data")
            if events[0].streaming and not fn.lease:
                # The first call reads the newest chunk, including one sent
                # while the event waited in line, which must not wake it again
                for event in events:
                    event.signal.clear()
            username = events[0].username
            queue_event_id = events[0]._id if not batch else None
            body.event_id = queue_event_id
            try:
                body.request = events[0].request
            except ValueError:
                pass

            batch_events = [event for event in events if event.data]
            if batch:
                body.data = list(
                    zip(
                        *[
                            cast(PredictBodyInternal, event.data).data
                            for event in batch_events
                        ],
                        strict=False,
                    )
                )
                body.request = events[0].request
                body.batched = True
                body.batch_trigger_ids = [
                    cast(PredictBodyInternal, event.data).trigger_id
                    for event in batch_events
                ]

            app = self.server_app
            if app is None:
                raise Exception("Server app has not been set.")

            gr_request = route_utils.compile_gr_request(
                body=body,
                fn=fn,
                username=username,
                request=None,
            )
            if batch:
                # One per event, in the order of body.data, so each sample is
                # recorded to run history for the user who sent it.
                gr_request = [
                    route_utils.Request(
                        username=event.username,
                        request=event.request,
                        session_hash=event.session_hash,
                    )
                    for event in batch_events
                ]
            assert body.request is not None  # noqa: S101
            api_route_path = route_utils.get_api_call_path(request=body.request)
            root_path = route_utils.get_root_url(
                request=body.request,
                route_path=api_route_path,
                root_path=app.root_path,
            )
            first_iteration = 0
            uncounted = 0.0
            countdown: float | None = None
            started_at = history.now_utc_iso()

            if PROFILING_ENABLED:
                trace = RequestTrace(
                    event_id=events[0]._id,
                    fn_name=fn.api_name or str(fn.fn),
                    session_hash=events[0].session_hash,
                )
                trace.queue_wait_ms = (time.monotonic() - events[0].enqueue_time) * 1000
                set_current_trace(trace)
            else:
                trace = None

            try:
                start = time.monotonic()
                response = await route_utils.call_process_api(
                    app=app,
                    body=body,
                    gr_request=gr_request,
                    fn=fn,
                    root_path=root_path,
                    record_history=not events[0].streaming,
                    queue_event_id=queue_event_id,
                    run=route_utils.RunStep.alone()
                    if events[0].streaming
                    and not fn.lease
                    and not fn.sends_to_generator
                    else route_utils.RunStep.start(),
                )
                end = time.monotonic()
                first_iteration = end - start
                # A stream's time limit counts from the end of its first call
                # (A lease keeps its own clock; this only sets the countdown
                # that the page shows)
                uncounted = (
                    first_iteration
                    if (events[0].streaming or events[0].called_once) and fn.time_limit
                    else 0.0
                )
                err = None
                for event in awake_events:
                    event.run_time += end - start
                    event.uncounted_time = uncounted
                    if event.streaming and not fn.lease:
                        self._extend_if_idle(fn, event)
                        response["is_generating"] = (
                            not event.is_finished and self._stream_goes_on(fn, event)
                        )
                    elif fn.lease and event.closed:
                        response["is_generating"] = False
                # The page's countdown starts now, with the whole time limit
                if fn.time_limit:
                    countdown = fn.time_limit

            except Exception as e:
                if not isinstance(e, Error) or e.print_exception:
                    traceback.print_exc()
                response = None
                err = e
                for event in awake_events:
                    content = error_payload(err, app.get_blocks().show_error)
                    self.send_message(
                        event,
                        ProcessCompletedMessage(
                            output=content,
                            title=content.get("title", "Error"),  # type: ignore
                            success=False,
                            stream_ended=self._stream_ended(fn, event, False),
                        ),
                    )
                    await run_sync(
                        self.compute_analytics_summary,
                        list(self.event_analytics.values()),
                    )
            if response and response.get("is_generating", False):
                old_response = response
                old_err = err
                while response and response.get("is_generating", False):
                    start = time.monotonic()
                    old_response = response
                    old_err = err
                    for event in awake_events:
                        self.send_message(
                            event,
                            ProcessGeneratingMessage(
                                msg=ServerMessage.process_generating
                                if not event.streaming
                                else ServerMessage.process_streaming,
                                output=old_response,
                                success=old_response is not None,
                                time_limit=countdown if event.streaming else None,
                            ),
                        )
                    awake_events = [event for event in awake_events if event.alive]
                    if not awake_events:
                        return
                    try:
                        start = time.monotonic()
                        if awake_events[0].streaming:
                            # Free the worker slot while waiting for the next chunk.
                            # The progress loop skips events without a slot (leases
                            # aside), so flush now.
                            for event in awake_events:
                                self.send_pending_progress(event)
                            self.active_jobs[self.active_jobs.index(job)] = None
                            awake_events, closed_events = await Queue.wait_for_batch(
                                awake_events,
                                # We need to wait for all of the events to have the latest input data
                                # the max time is the time limit of the function or 30 seconds (arbitrary) but should
                                # never really take that long to make a request from the client to the server unless
                                # the client disconnected. Not shortened by a slow first call, which would
                                # end a stream that nobody waits for.
                                [None if fn.lease else fn.time_limit or 30]
                                * len(awake_events),
                            )
                            # The last response already went out, so do not
                            # report its gr.State changes again (.change would rerun)
                            response = {**response, "changed_state_ids": []}
                            for closed_event in closed_events:
                                # Its wait for a chunk timed out: with a time
                                # limit, that is the limit running out
                                self.send_message(
                                    closed_event,
                                    ProcessCompletedMessage(
                                        output=response,
                                        success=True,
                                        stream_ended=fn.time_limit is not None
                                        and fn.on_time_limit == "stop",
                                    ),
                                )
                            # Woken because its session dropped it
                            awake_events = [
                                event for event in awake_events if event.alive
                            ]
                            # Closed while waiting, so there is no new chunk and
                            # the last response is the final one
                            if awake_events and all(
                                event.is_finished for event in awake_events
                            ):
                                break
                        if not awake_events:
                            break
                        if awake_events[0].streaming:
                            if not await self.take_worker_back(job):
                                break
                            awake_events = [
                                event for event in awake_events if event.alive
                            ]
                            if not awake_events:
                                break
                            if not fn.lease:
                                # This call reads the newest chunk, so chunks
                                # that came while waiting must not wake it again
                                for event in awake_events:
                                    event.signal.clear()
                        # Re-read the event's fn, which may have been swapped out
                        # if the app was hot-reloaded while this event was generating
                        fn = awake_events[0].fn
                        body = cast(PredictBodyInternal, awake_events[0].data)
                        if batch:
                            body.data = list(
                                zip(
                                    *[
                                        event.data.data
                                        for event in events
                                        if event.data
                                    ],
                                    strict=False,
                                )
                            )
                        response = await route_utils.call_process_api(
                            app=app,
                            body=body,
                            gr_request=gr_request,
                            fn=fn,
                            root_path=root_path,
                            record_history=not awake_events[0].streaming,
                            queue_event_id=queue_event_id,
                            run=route_utils.RunStep.alone(first=False)
                            if awake_events[0].streaming
                            and not fn.lease
                            and not fn.sends_to_generator
                            else route_utils.RunStep.next(),
                        )
                        end = time.monotonic()
                        for event in awake_events:
                            event.run_time += end - start
                            if event.streaming and not fn.lease:
                                self._extend_if_idle(fn, event)
                                response["is_generating"] = (
                                    not event.is_finished
                                    and self._stream_goes_on(fn, event)
                                )
                            elif fn.lease and event.closed:
                                response["is_generating"] = False
                            elif (
                                event.called_once
                                and not event.ending
                                and fn.on_time_limit == "rejoin"
                                and event.out_of_time
                            ):
                                # It cannot join the queue again: it ends if
                                # an event waits for its slot, with its next
                                # step, so that its outputs come whole (see
                                # `ending`; "stop" ends it in webrtc.transport)
                                self._extend_if_idle(fn, event)
                                if event.out_of_time:
                                    event.ending = True
                    except Exception as e:
                        if not isinstance(e, Error) or e.print_exception:
                            traceback.print_exc()
                        response = None
                        err = e

                if response:
                    success = True
                    output = response
                else:
                    success = False
                    error = err or old_err
                    output = error_payload(error, app.get_blocks().show_error)
                cache_source = output
                if (
                    success
                    and not output.get("used_cache")
                    and old_response
                    and old_response.get("used_cache")
                ):
                    cache_source = old_response
                used_cache = cache_source.get("used_cache") if success else None
                used_cache = (
                    cast(Literal["full", "partial"], used_cache)
                    if used_cache in ("full", "partial")
                    else None
                )
                for event in awake_events:
                    self.send_message(
                        event,
                        ProcessCompletedMessage(
                            output=output,
                            success=success,
                            stream_ended=self._stream_ended(fn, event, success),
                            used_cache=used_cache,
                            cache_duration=cache_source.get("duration"),  # ty: ignore[invalid-argument-type]
                            avg_time=cache_source.get("average_duration"),  # ty: ignore[invalid-argument-type]
                        ),
                    )

            elif response:
                for e, event in enumerate(awake_events):
                    # Copy per event because "data" is replaced below and the
                    # message is serialized later; only that key changes.
                    output = dict(response)
                    if batch and "data" in output:
                        output["data"] = list(zip(*response.get("data"), strict=False))[
                            e
                        ]
                    success = response is not None
                    used_cache = output.get("used_cache") if success else None
                    used_cache = (
                        cast(Literal["full", "partial"], used_cache)
                        if used_cache in ("full", "partial")
                        else None
                    )
                    self.send_message(
                        event,
                        ProcessCompletedMessage(
                            output=output,
                            success=success,
                            stream_ended=self._stream_ended(fn, event, success),
                            used_cache=used_cache,
                            cache_duration=output.get("duration"),
                            avg_time=output.get("average_duration"),
                        ),
                    )
            if events[0].streaming and response is not None:
                # A chunk is not the run's input, so the streamed component is
                # saved empty; the event's other inputs are kept.
                streamed = {
                    block_id for block_id, event in fn.targets if event == "stream"
                }
                session_hash = body.session_hash
                blocks_config = (
                    app.state_holder[session_hash].blocks_config
                    if session_hash and session_hash in app.state_holder
                    else app.get_blocks().default_config
                )
                route_utils.record_run_history(
                    app,
                    fn=fn,
                    gr_request=gr_request,
                    inputs=[
                        None if block._id in streamed else value
                        for block, value in zip(fn.inputs, body.data, strict=False)
                    ],
                    outputs=response.get("data"),
                    started_at=started_at,
                    fns=blocks_config.fns,
                    blocks=blocks_config.blocks,
                    trigger_id=body.trigger_id,
                )
            end_time = time.time()
            if response is not None:
                duration = (
                    end_time - begin_time
                    if not events[0].streaming
                    else first_iteration
                )
                # A call with a file says nothing about how long its streams run
                if not response.get("used_cache") and not events[0].called_once:
                    self.process_time_per_fn[events[0].fn].add(duration)
                for event in events:
                    if (a := self.event_analytics.get(event._id)) is not None:
                        a["process_time"] = duration
        except Exception as e:
            if not isinstance(e, Error) or e.print_exception:
                traceback.print_exc()
        finally:
            if self.end_event is not None:
                for event in events:
                    self.end_event(event)
            if PROFILING_ENABLED:
                trace = get_current_trace()
                if trace is not None:
                    collector.add(trace)

            event_queue = self.event_queue_per_concurrency_id[events[0].concurrency_id]
            event_queue.current_concurrency -= 1
            start_times = event_queue.start_times_per_fn.get(fn)
            event_queue.eta_hints_per_start_time.pop(begin_time, None)
            if start_times is not None:
                start_times.discard(begin_time)
                if not start_times:
                    del event_queue.start_times_per_fn[fn]
            try:
                # The slot holds the list the job started with; `events` may
                # since have dropped events that were already gone
                self.active_jobs[self.active_jobs.index(job)] = None
            except ValueError:
                # `events` can be absent from `self.active_jobs`
                # when this coroutine is called from the `join_queue` endpoint handler in `routes.py`
                # without putting the `events` into `self.active_jobs`.
                # https://github.com/gradio-app/gradio/blob/f09aea34d6bd18c1e2fef80c86ab2476a6d1dd83/gradio/routes.py#L594-L596
                pass
            app = self.server_app
            if app is not None:
                blocks = app.get_blocks()
                for event in events:
                    # A run that raised, was cancelled or lost its client reaches
                    # no final chunk, so close out its streams here, while the
                    # iterator that keys them is still stored (a finished run's
                    # is already None). /cancel awaits this task before dropping
                    # that iterator itself.
                    blocks._drop_run_streams(
                        event.session_hash, app.iterators.get(event._id)
                    )
            for event in events:
                # Always reset the state of the iterator
                # If the job finished successfully, this has no effect
                # If the job is cancelled, this will enable future runs
                # to start "from scratch"
                await self.reset_iterators(event._id)

                if (a := self.event_analytics.get(event._id)) is not None:
                    a["status"] = (
                        ("success" if success else "failed")
                        if event in awake_events
                        else "cancelled"
                    )
                await run_sync(
                    self.compute_analytics_summary,
                    list(self.event_analytics.values()),
                )

                self.event_ids_to_events.pop(event._id, None)

    def _extend_if_idle(self, fn: BlockFunction, event: Event) -> None:
        """With on_time_limit="rejoin", a stream whose time ran out goes on
        unless an event waits for it to end: its clock starts the next period
        of time_limit where the last one ended, as the page's countdown bar
        starts over when it runs out. When ending it lets a waiting event
        start (`_slot_wanted`), it ends, and the page joins the queue again
        with its next chunk."""
        if fn.on_time_limit != "rejoin" or event.closed or not event.out_of_time:
            return
        if self._slot_wanted(event):
            return
        time_limit = cast(float, fn.time_limit)
        while event.out_of_time:
            event.uncounted_time += time_limit
        self._went_on(event)

    def _went_on(self, event: Event) -> None:
        """A stream went on past its time limit, as no event waits for it to end.
        On ZeroGPU, where a large concurrency limit means that nobody ever
        waits, a stream that uses the GPU keeps using the visitor's GPU quota
        until they stop it: say so once per stream. Whether it uses the GPU
        is not known here (its function may call a @spaces.GPU one), so the
        message says "if"."""
        if event.told_it_goes_on or not utils.is_zero_gpu_space():
            return
        event.told_it_goes_on = True
        self.log_message(
            event._id,
            log="No one is waiting, so this stream keeps going past its time "
            "limit. If it uses the GPU, it keeps using your GPU quota: stop it "
            "when you are done.",
            title="Info",
            level="info",
        )

    def _slot_wanted(self, event: Event) -> bool:
        """Whether ending `event`'s stream lets a waiting event start: one
        waits for a slot of its concurrency group, or streams take the worker
        slots back before an event whose group has room (see
        `start_processing`)."""
        group = self.event_queue_per_concurrency_id.get(event.concurrency_id)
        if (
            group is not None
            and bool(group.queue)
            and group.concurrency_limit is not None
        ):
            frees = self.frees_slot_for(event) if self.frees_slot_for else None
            if frees is None:
                frees = group.current_concurrency >= group.concurrency_limit
            if frees:
                return True
        could_start = self.could_start
        # A stream called once keeps its worker slot between its steps, so
        # ending it gives a stream that waits for one its worker back
        holds_a_worker = event.called_once and None not in self.active_jobs
        if holds_a_worker and self.streams_waiting_for_worker > 0:
            return True
        return (self.streams_waiting_for_worker > 0 or holds_a_worker) and any(
            (
                group.concurrency_limit is None
                or group.current_concurrency < group.concurrency_limit
            )
            and any(
                could_start is None or could_start(waiting) for waiting in group.queue
            )
            for group in self.event_queue_per_concurrency_id.values()
        )

    def time_up(self, event: Event) -> None:
        """A lease's time limit ran out with on_time_limit="rejoin" (see
        `EventHandle.time_up`): ends its stream if that lets a waiting event
        start, as the queue ends a stream that it runs itself."""
        close_stream = event.fn.close_stream
        if close_stream is None or event.closed:
            return
        if not self._slot_wanted(event):
            self._went_on(event)
            return
        # Set first: the stream's completion can come before the close answers
        event.handed_over = True
        closed = close_stream(event._id)
        if inspect.isawaitable(closed):

            async def settle(closing: Awaitable[Any]) -> None:
                # e.g. the app's process did not answer in time: the stream
                # goes on, and ends for good when it ends
                if not await closing:
                    event.handed_over = False

            task = asyncio.ensure_future(settle(closed))
            self._asyncio_tasks.add(task)
            task.add_done_callback(self._asyncio_tasks.discard)
        elif not closed:
            event.handed_over = False

    def _stream_goes_on(self, fn: BlockFunction, event: Event) -> bool:
        """Whether a stream waits for its next chunk: always, unless its
        function is a generator that has returned (its stored iterator is
        then None)."""
        if not fn.sends_to_generator or self.server_app is None:
            return True
        return self.server_app.iterators.get(event._id) is not None

    def _stream_ended(self, fn: BlockFunction, event: Event, success: bool) -> bool:
        """Whether a stream ended for good, so the page stops sending instead
        of joining the queue again: its generator returned or failed (a new
        stream from the same page would only start it again), or its time ran
        out with on_time_limit="stop". Not when the page closed it. A lease (a
        WebRTC stream) ended for good unless it handed its slot over."""
        if not event.streaming:
            return False
        if fn.lease:
            return not event.handed_over
        if fn.on_time_limit == "stop" and not event.closed and event.out_of_time:
            return True
        if not fn.sends_to_generator:
            return False
        return not success or not self._stream_goes_on(fn, event)

    async def reset_iterators(self, event_id: str):
        # Do the same thing as the /reset route
        app = self.server_app
        if app is None:
            raise Exception("Server app has not been set.")
        if event_id not in app.iterators:
            # Failure, but don't raise an error
            return
        async with app.lock:
            try:
                await safe_aclose_iterator(app.iterators[event_id])
            except Exception:
                pass
            del app.iterators[event_id]
        return


ETA_TIMEOUT = 1.0
MAX_ETA = 24 * 60 * 60


async def run_eta_hint(
    fn: BlockFunction,
    data: list[Any] | None,
    blocked_paths: list[str] | None,
    timeout: float | None,
) -> float | None:
    """`compute_eta_hint` in a thread, abandoned after `timeout`."""
    return await asyncio.wait_for(
        run_sync(compute_eta_hint, fn, data, blocked_paths, abandon_on_cancel=True),
        timeout,
    )


def eta_files_are_allowed(data: Any, blocked_paths: list[str] | None = None) -> bool:
    """
    Whether every local file in a request's raw input values is one a user
    uploaded. The `eta=` callable runs before preprocessing, where these paths are
    otherwise checked, so it must not see a path the client made up.
    """
    allowed = True

    def check(d: dict) -> dict:
        nonlocal allowed
        path = d.get("path")
        if isinstance(path, str) and not client_utils.is_http_url_like(path):
            ok, _ = is_allowed_file(
                Path(os.path.abspath(path)),
                blocked_paths=blocked_paths or [],
                allowed_paths=[],
                created_paths=[get_upload_folder()],
            )
            allowed = allowed and ok
        return d

    client_utils.traverse(data, check, client_utils.is_file_obj)
    return allowed


def compute_eta_hint(
    fn: BlockFunction,
    data: list[Any] | None,
    blocked_paths: list[str] | None = None,
) -> float | None:
    """
    Calls the listener's `eta=` callable with the raw input values of a request.
    Returns None (falling back to the average of past runs) if an input file was
    not uploaded by a user, or if the callable returns None, something that is not
    a non-negative finite number, or raises. Results are capped at MAX_ETA, since
    they come from untrusted input.
    """
    try:
        if not eta_files_are_allowed(data, blocked_paths):
            return None
        eta = cast(Callable[..., Any], fn.eta)(*(data or []))
        if inspect.isawaitable(eta):
            if inspect.iscoroutine(eta):
                eta.close()
            raise TypeError("`eta` returned an awaitable")
        if eta is None:
            return None
        eta = float(eta)
        if not math.isfinite(eta) or eta < 0:
            return None
        return min(eta, MAX_ETA)
    except Exception:
        warnings.warn(
            f"The `eta` function of event listener '{fn.name}' raised an error or "
            "returned an invalid value, so the queue ETA falls back to the average "
            "of past runs."
        )
        return None


def create_validator_fn(fn: BlockFunction) -> BlockFunction:
    """
    Builds the BlockFunction that runs `fn.validator` before `fn` itself. It mirrors
    `fn`'s inputs exactly, including the `inputs_kwargs` mapping, so the validator is
    called with the same positional and keyword arguments as the main function.
    """
    if fn.validator is None:
        raise ValueError("Cannot build a validator function without a validator.")
    return BlockFunction(
        fn=fn.validator,
        api_name=None,
        api_visibility="undocumented",
        batch=fn.batch,
        concurrency_id=None,
        concurrency_limit=None,
        inputs=fn.inputs,
        outputs=fn.inputs,
        preprocess=fn.preprocess,
        postprocess=False,
        inputs_as_dict=fn.inputs_as_dict,
        input_keyword_names=fn.input_keyword_names,
        input_parameter_names=fn.input_parameter_names,
        targets=[],
        _id=-1,
        max_batch_size=fn.max_batch_size,
        tracks_progress=fn.tracks_progress,
        js=None,
        show_progress="hidden",
        show_progress_on=fn.show_progress_on,
        cancels=fn.cancels,
        collects_event_data=fn.collects_event_data,
        is_validator_function=True,
    )


def process_validation_response(
    validation_response: list[dict[str, Any]] | dict[str, Any],
    fn: BlockFunction | None = None,
) -> tuple[bool, list[dict[str, Any]]]:
    validation_data: list[dict[str, Any]] = []

    # Names are attached in `fn.inputs` order, because that is the order the frontend
    # walks when it paints each validation result onto `dep.inputs[i]`. With
    # `inputs_kwargs` that differs from the signature order of `fn.fn`.
    param_names: list[str | None] = []
    if fn:
        if fn.input_parameter_names:
            param_names = list(fn.input_parameter_names)
        elif fn.fn:
            param_names = list(inspect.signature(fn.fn).parameters)

    if isinstance(validation_response, list):
        for i, data in enumerate(validation_response):
            if isinstance(data, dict) and data.get("__type__", None) == "validate":
                param_name = param_names[i] if i < len(param_names) else None
                if param_name is None:
                    param_name = f"parameter_{i}"
                data_with_name = {**data, "parameter_name": param_name}
                validation_data.append(data_with_name)
            else:
                validation_data.append({"is_valid": True, "message": ""})

    elif (
        isinstance(validation_response, dict)
        and validation_response.get("is_valid", None) is False
    ):
        validation_data.append(
            validation_response,
        )
    else:
        validation_data.append({"is_valid": True, "message": ""})

    return all(
        x.get("is_valid", None) is True for x in validation_data
    ), validation_data


def _merge_into_history(history: list[EventMessage], message: EventMessage) -> None:
    """
    Adds a streamed output to the history, taking out of the event's earlier
    outputs what `message` sets again, and dropping those left with nothing.
    Every message keeps its place, so a replay applies the writes of events
    that share an output in the order the client saw them.
    """
    new = cast(dict, getattr(message, "output", None) or {})
    for i in range(len(history) - 1, -1, -1):
        previous = history[i]
        if (
            previous.event_id != message.event_id
            or previous.msg != ServerMessage.process_streaming
        ):
            continue
        old = cast(dict, getattr(previous, "output", None) or {})
        rest = _output_without(old, new)
        if not _sets_anything(rest):
            del history[i]
        elif rest != old:
            # The message may still be waiting to go to the client as it is
            history[i] = previous.model_copy(update={"output": rest})
    if _sets_anything(new):
        history.append(message)


def _output_without(old: dict, new: dict) -> dict:
    """What applying `old` sets that applying `new` afterwards does not."""
    new_data = new.get("data") or []
    data = [
        _value_without(value, new_data[i]) if i < len(new_data) else value
        for i, value in enumerate(old.get("data") or [])
    ]
    # A call's state and changed_state_ids hold only what that call changed
    rest = {**old, "data": data}
    if old.get("state"):
        new_state = new.get("state") or {}
        rest["state"] = {k: v for k, v in old["state"].items() if k not in new_state}
    if old.get("changed_state_ids"):
        new_changed = new.get("changed_state_ids") or []
        rest["changed_state_ids"] = [
            i for i in old["changed_state_ids"] if i not in new_changed
        ]
    if new.get("render_config") is not None:
        rest["render_config"] = None
    return rest


def _value_without(old: Any, new: Any) -> Any:
    """What an output value `old` sets that `new` afterwards does not."""
    if isinstance(new, dict) and new.get("__type__") == "update":
        keys = new.keys() - {"__type__"}
    else:
        # A plain value replaces only the value; props set before stay
        keys = {"value"}
    if isinstance(old, dict) and old.get("__type__") == "update":
        return {k: v for k, v in old.items() if k not in keys}
    return {"__type__": "update"} if "value" in keys else old


def _sets_anything(output: dict) -> bool:
    return bool(
        any(value != {"__type__": "update"} for value in output.get("data") or [])
        or output.get("state")
        or output.get("changed_state_ids")
        or output.get("render_config") is not None
    )
