"""Server side of WebRTC streams: admission, signalling, peer connections, and
the per-stream handler, tracks, inputs and outputs.

Each stream is one event in Gradio's queue, from the moment the user starts it
until it ends. The event waits in line like any other, which is what limits the
number of simultaneous streams. Once the event runs, its first call admits the
stream's id, and only then is an offer with that id accepted. The media never
goes through the queue: the event is only woken up to deliver
`AdditionalOutputs` to the other output components, and ends after the stream
does.

One `Stream` holds everything of one admitted stream (its place in the queue,
peer connection, tracks, handler, inputs, pending outputs and errors) and has
one way to end, `Stream.close()`, whichever path notices the end. The streams of
an app are kept in its `StreamRegistry`, one per queue: a hot reload keeps the
queue. Signalling and input updates find a stream there by its id, not by
component id: every session's copy of a component has the same id, so the id
alone could lead to another session's handler.

A `ConnectionManager` is what one stream with `transport=` (an event
listener's or a `gr.App.api()` endpoint's) configures: the handler, mode, modality and limits. It admits the
streams of its queue event and builds each one's peer connection from the
offer. It is not kept on the component, because Gradio copies components into
each session and every copy has to see the same streams.
"""

from __future__ import annotations

import asyncio
import copy
import enum
import inspect
import json
import logging
import math
import time
import weakref
from collections import Counter, OrderedDict
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import TYPE_CHECKING, Any, Literal, cast

import anyio
from aiortc import (
    RTCConfiguration,
    RTCIceCandidate,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
)
from aiortc.contrib.media import MediaRelay
from aiortc.mediastreams import MediaStreamError, MediaStreamTrack
from aiortc.sdp import candidate_from_sdp

from gradio.context import LocalContext
from gradio.exceptions import Error
from gradio.helpers import skip, special_args
from gradio.streaming.handlers import (
    AsyncVideoStreamHandler,
    AudioVideoStreamHandlerImpl,
    StreamHandlerBase,
    StreamHandlerImpl,
    VideoStreamHandler,
)
from gradio.streaming.utils import (
    AdditionalOutputs,
    Context,
    StreamCalls,
    StreamInputs,
    bind_special_args,
    current_calls,
)
from gradio.utils import error_payload
from gradio.webrtc.bitrate import add_bitrate_hints, limit_video_encoders
from gradio.webrtc.handlers import HandlerType, VideoOptions
from gradio.webrtc.tracks import (
    AudioCallback,
    HandlerVideoTrack,
    ServerToClientAudio,
    ServerToClientVideo,
    Track,
    VideoCallback,
    run_in_thread,
)
from gradio.webrtc.utils import (
    HandlerContext,
    HandlerFailedError,
    StreamErrors,
    current_errors,
    freeze_gc_in_forked_processes,
    is_async,
    is_skip,
    webrtc_error_handler,
)

if TYPE_CHECKING:
    from gradio.queueing import EventHandle

logger = logging.getLogger(__name__)

Mode = Literal["send-receive", "receive", "send"]
Modality = Literal["video", "audio", "audio-video"]

# Seconds an admitted stream has to connect and get its inputs from the page
# before its turn is given up
CONNECT_TIMEOUT = 30
CONNECT_FAILED = (
    "The stream could not connect. A VPN or firewall may be blocking it, or the "
    "app may need a TURN server."
)
INPUTS_LATE = (
    "The stream connected, but the values of its other inputs did not arrive "
    "in time (e.g. a file still uploading)."
)
# Seconds an offer waits for its stream to be admitted. The browser learns that
# its turn has come just before the event's first call admits the stream.
ADMISSION_WAIT = 5
WATCH_INTERVAL = 0.25
# Seconds without a packet from the browser before a stream that sends its
# camera or microphone counts as gone (a crash, a lost network). Those send
# all the time, silence and muted tracks included.
SILENCE_TIMEOUT = 5
MAX_PENDING_CANDIDATES = 128
MAX_PENDING_CANDIDATE_IDS = 256
# Seconds a new stream waits for the handlers of ended streams to shut down
SHUTDOWN_WAIT = 5

# The shutdowns the next stream of a concurrency group waits for, by app and
# group: listeners that share a concurrency_id share them
_group_shutdowns: weakref.WeakKeyDictionary[Any, dict[str, set[asyncio.Task]]] = (
    weakref.WeakKeyDictionary()
)


def group_shutdowns(blocks: Any, concurrency_id: str) -> set[asyncio.Task]:
    """The shutdowns of the streams of `blocks` in the concurrency group
    `concurrency_id` (see `ConnectionManager._wait_for_shutdowns`)."""
    return _group_shutdowns.setdefault(blocks, {}).setdefault(concurrency_id, set())


# An output whose value the page does not have, or that is not compared
_UNSEEN = object()


def _comparable(value: Any) -> bool:
    """Whether a value is plain data that == compares (str, numbers, None and
    lists, tuples and dicts of them). Arrays, images and component updates are
    not: they are always sent."""
    if value is None or isinstance(value, str | int | float):
        return True
    if isinstance(value, list | tuple):
        return all(_comparable(v) for v in value)
    if isinstance(value, dict):
        return value.get("__type__") != "update" and all(
            _comparable(k) and _comparable(v) for k, v in value.items()
        )
    return False


def _remembered(value: Any) -> Any:
    """What `_same` compares the next value of an output with: a copy, since a
    function may change the list or dict it returned and return it again."""
    return copy.deepcopy(value) if _comparable(value) else _UNSEEN


def _same(value: Any, shown: Any) -> bool:
    return shown is not _UNSEEN and _comparable(value) and _identical(value, shown)


def _identical(a: Any, b: Any) -> bool:
    """== that also tells types apart (1, 1.0 and True are not the same output)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, list | tuple):
        return len(a) == len(b) and all(map(_identical, a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_identical(v, b[k]) for k, v in a.items())
    return a == b


class StreamRegistry:
    """
    The admitted streams of one app, by stream id and by the id of the queue
    event that admitted each, and what arrives for a stream just before its
    admission (an offer) or its peer connection (ICE candidates).
    """

    def __init__(self) -> None:
        self.streams: dict[str, Stream] = {}
        # Kept until the stream's watcher ends, after the stream itself, so
        # that the event's next call finishes it instead of admitting again
        self.by_event: dict[str, Stream] = {}
        self._admissions: dict[str, asyncio.Event] = {}
        self._admission_waiters: Counter[str] = Counter()
        # ICE candidates that arrive before the offer, with their session
        self.pending_candidates: OrderedDict[
            str, list[tuple[str | None, RTCIceCandidate]]
        ] = OrderedDict()

    def add(self, stream: Stream) -> None:
        self.streams[stream.id] = stream
        self.by_event[stream.event.id] = stream
        admitted = self._admissions.get(stream.id)
        if admitted is not None:
            admitted.set()

    def remove(self, stream: Stream) -> None:
        if self.streams.get(stream.id) is stream:
            del self.streams[stream.id]
        if self.by_event.get(stream.event.id) is stream:
            del self.by_event[stream.event.id]
        self._admissions.pop(stream.id, None)

    def get(self, webrtc_id: Any) -> Stream | None:
        """The stream `webrtc_id`. Any value may come in from a client; only a
        string can name a stream."""
        return self.streams.get(webrtc_id) if isinstance(webrtc_id, str) else None

    async def wait_for_admission(self, webrtc_id: str) -> Stream | None:
        """The stream `webrtc_id`, waiting a little for an admission that is
        just under way."""
        if webrtc_id not in self.streams:
            admitted = self._admissions.setdefault(webrtc_id, asyncio.Event())
            self._admission_waiters[webrtc_id] += 1
            try:
                await asyncio.wait_for(admitted.wait(), ADMISSION_WAIT)
            except TimeoutError:
                pass
            finally:
                self._admission_waiters[webrtc_id] -= 1
                # The others waiting for the same stream share its event
                if not self._admission_waiters[webrtc_id]:
                    del self._admission_waiters[webrtc_id]
                    if webrtc_id not in self.streams:
                        self._admissions.pop(webrtc_id, None)
                        self.pending_candidates.pop(webrtc_id, None)
        return self.streams.get(webrtc_id)

    def keep_candidate(
        self, webrtc_id: str, session_hash: str | None, candidate: RTCIceCandidate
    ) -> None:
        pending = self.pending_candidates.setdefault(webrtc_id, [])
        if len(pending) < MAX_PENDING_CANDIDATES:
            pending.append((session_hash, candidate))
        else:
            logger.warning(
                "Dropped an ICE candidate of stream %s: %s are already "
                "waiting for its offer",
                webrtc_id,
                MAX_PENDING_CANDIDATES,
            )
        while len(self.pending_candidates) > MAX_PENDING_CANDIDATE_IDS:
            self.pending_candidates.popitem(last=False)


_registries: weakref.WeakKeyDictionary[Any, StreamRegistry] = (
    weakref.WeakKeyDictionary()
)


def registry_for(queue: Any) -> StreamRegistry:
    registry = _registries.get(queue)
    if registry is None:
        registry = _registries[queue] = StreamRegistry()
    return registry


def current_registry() -> StreamRegistry | None:
    """The registry of the app whose request or event is being served."""
    blocks = LocalContext.blocks.get(None)
    queue = getattr(blocks, "_queue", None)
    return registry_for(queue) if queue is not None else None


def stream_of_event(event_id: str) -> Stream | None:
    """The stream that the queue event `event_id` admitted, until its watcher
    ends. Event ids are unique, so any app's registry can be asked."""
    for registry in list(_registries.values()):
        stream = registry.by_event.get(event_id)
        if stream is not None:
            return stream
    return None


class StreamState(enum.Enum):
    ADMITTED = "admitted"
    CONNECTING = "connecting"
    LIVE = "live"
    # Ended: the media has stopped, and the queue event still delivers the
    # outputs that are pending
    ENDING = "ending"
    # The queue event is over and the stream is out of its registry
    ENDED = "ended"


class QueueLease:
    """
    A stream's hold on its queue event, a lease (see `stream_run`). It keeps the
    stream's time limit, since the queue's own cut would drop pending outputs.
    """

    def __init__(
        self,
        event: EventHandle,
        time_limit: float | None,
        on_time_limit: Literal["rejoin", "stop"] = "rejoin",
    ) -> None:
        self.event = event
        self.time_limit = time_limit
        self.on_time_limit = on_time_limit
        self.admitted_at = time.monotonic()
        # When the time limit started: at the stream's first step
        self.started_at: float | None = None

    @property
    def live(self) -> bool:
        return self.event.live

    def begin(self, stream_id: str) -> None:
        self.event.stream_admitted(stream_id)

    def wake(self) -> None:
        self.event.wake()

    def finish(self) -> None:
        """Makes the step running now the run's last (see `EventHandle.finish`)."""
        self.event.finish()

    def start_clock(self) -> None:
        """Starts the time limit, at the stream's first step (see
        `first_step_done`); later calls change nothing."""
        if self.started_at is None:
            self.started_at = time.monotonic()

    def remaining_time(self) -> float | None:
        """The time limit counts from the stream's first step, so that getting
        ready (connecting, a generator waiting for its GPU) is not counted."""
        if self.time_limit is None:
            return None
        if self.started_at is None:
            return self.time_limit
        return max(0.0, self.time_limit - (time.monotonic() - self.started_at))

    def next_period(self) -> None:
        """Starts the time limit again where it ran out, as the page's
        countdown bar does (see `keep`)."""
        if self.time_limit is None or self.started_at is None:
            return
        while self.remaining_time() == 0:
            self.started_at += self.time_limit

    async def keep(self, stream: Stream) -> None:
        """
        Runs until the queue event is over, however it ended: ends the stream
        when it does not connect or get its inputs in time, and at its time limit with
        on_time_limit="stop". With "rejoin", the stream goes on into its next
        period of time_limit, and the queue ends it if an event waits for its
        slot (see `EventHandle.time_up`).
        """
        # A stream whose browser sends its camera or microphone ends once
        # nothing has come from the browser for SILENCE_TIMEOUT. Counted in
        # polls, so that a blocked loop does not count as silence. A stream
        # that only receives is not watched: its page may send nothing while
        # the function prepares, and ICE ends it if the browser is gone.
        watches_input = stream.manager.mode != "receive"
        heard: tuple[Any, int] | None = None
        quiet = 0.0
        while True:
            await asyncio.sleep(WATCH_INTERVAL)
            if not self.live:
                return
            if stream.ended:
                # The event still has to make its last call
                continue
            try:
                if watches_input and stream.state is StreamState.LIVE:
                    pc = stream.pc
                    received = await stream.packets_received()
                    if not self.live:
                        return
                    if received is None or stream.ended or stream.pc is not pc:
                        heard, quiet = None, 0.0
                    elif heard is None or heard != (pc, received):
                        heard, quiet = (pc, received), 0.0
                    else:
                        quiet += WATCH_INTERVAL
                        if quiet >= SILENCE_TIMEOUT:
                            # The browser went away without closing, e.g. it
                            # crashed: end it as a failed connection would
                            # be, but sooner than ICE notices
                            stream.close()
                            continue
                now = time.monotonic()
                timed_out = self.remaining_time() == 0
                # The time limit starts only at the first step, which needs
                # the connection and the inputs from the page
                never_ready = (
                    not stream.connected or not stream.inputs.arrived.is_set()
                ) and now - self.admitted_at > CONNECT_TIMEOUT
                if timed_out and not never_ready and self.on_time_limit == "rejoin":
                    self.next_period()
                    self.event.time_up()
                elif never_ready:
                    if stream.errors is None:
                        # The offer never came
                        stream.errors = StreamErrors(
                            asyncio.get_running_loop(), end_stream=stream.close
                        )
                    if stream.errors.failure is None:
                        stream.errors.failure = error_payload(
                            Error(INPUTS_LATE if stream.connected else CONNECT_FAILED),
                            False,
                        )
                    stream.close()
                elif timed_out:
                    stream.close()
            except Exception:
                # Watching goes on until the event is over: no re-admission
                logger.exception("Error while watching stream %s", stream.id)
                stream.close()


class Stream:
    """A stream that the queue has let in, from its admission until its queue
    event is over."""

    def __init__(
        self,
        webrtc_id: str,
        manager: ConnectionManager,
        event: EventHandle,
        registry: StreamRegistry,
    ) -> None:
        self.id = webrtc_id
        self.manager = manager
        self.registry = registry
        self.lease = QueueLease(event, manager.time_limit, manager.on_time_limit)
        self.state = StreamState.ADMITTED
        self.connected_at: float | None = None
        self.context = Context(
            stream_id=webrtc_id, on_first_step=self.lease.start_clock
        )
        self.inputs = StreamInputs()
        # The outputs the event has not taken yet; newer ones merge into them
        self.output: AdditionalOutputs | None = None
        # What the page shows of the outputs besides the media, or will once
        # the queued ones go out; and the changes waiting for output_every
        # (see add_output)
        self._shown: list[Any] | None = None
        self._pending: list[Any] | None = None
        self._last_delivery = -math.inf
        self._delivery_timer: asyncio.TimerHandle | None = None
        self.errors: StreamErrors | None = None
        # Where the handler runs, set when it connects (see `handle_offer`):
        # its shutdown runs there too, whoever ends the stream
        self.handler_context: HandlerContext | None = None
        # Its calls that run in threads (see `StreamCalls`)
        self.calls = StreamCalls()
        # The launched app, set at admission (see `stream_run`)
        self.blocks: Any = None
        self.rtc_configuration: asyncio.Future | None = None
        # Values the stream itself keeps for some of the extra inputs, by
        # their position, in place of what the page sends (the gr.State
        # inputs that are also outputs, see transport.transport_event)
        self.carried: dict[int, Any] = {}
        # Counts the input values the page sent (see _prepare_and_set_inputs)
        self.inputs_seq = 0
        # Set by the offer, and let go of when the stream ends. The stream
        # outlives them: an ended stream still delivers its pending outputs.
        self.pc: RTCPeerConnection | None = None
        self.tracks: list[Track] = []
        self.channel: Any = None
        self.watcher: asyncio.Task | None = None
        self._shut_down_handlers: set[int] = set()
        # What its end started: closing its generators, its handler's
        # shutdown() (see `shut_down`)
        self._shutdowns: set[asyncio.Task] = set()

    @property
    def event(self) -> EventHandle:
        return self.lease.event

    @property
    def connected(self) -> bool:
        """Whether its peer connection has connected, at any point."""
        return self.connected_at is not None

    @property
    def ended(self) -> bool:
        return self.state in (StreamState.ENDING, StreamState.ENDED)

    async def packets_received(self) -> int | None:
        """How many packets its peer connection has had from the browser, of
        any kind (media, RTCP, data channel). None if it cannot tell."""
        pc = self.pc
        if pc is None:
            return None
        try:
            report = await pc.getStats()
        except Exception:
            return None
        counts = [s.packetsReceived for s in report.values() if s.type == "transport"]
        return sum(counts) if counts else None

    def owned_by(self, session_hash: str | None) -> bool:
        """
        Whether the stream was admitted for this browser session. A stream id
        travels in signalling and input messages, so only the session whose
        queue event admitted it may connect to it or feed it.
        """
        return session_hash is not None and self.event.session_hash == session_hash

    def mark_connected(self, pc: RTCPeerConnection) -> None:
        if self.pc is pc and self.state is StreamState.CONNECTING:
            self.state = StreamState.LIVE
            self.connected_at = time.monotonic()

    def set_inputs(self, values: list[Any]) -> None:
        """Pushes the current values of the extra inputs into the stream, once
        it has a connection."""
        if self.pc is not None:
            self.inputs.set(values)

    def add_output(self, outputs: AdditionalOutputs) -> None:
        """
        Hands the queue event the outputs besides the media, as the handler
        returns them. Each delivery is a step of the queue event, so values
        equal to what the page already has are left out, and the rest go out
        at most once every `manager.output_every` seconds: a change after a
        quiet moment at once, later ones together when the interval is up,
        newer values replacing older ones. Called on the event loop.
        """
        values = list(outputs.args)
        if self._shown is None or len(self._shown) != len(values):
            self._shown = [_UNSEEN] * len(values)
        pending = self._pending or [skip()] * len(values)
        changed = False
        for i, value in enumerate(values):
            if is_skip(value) or _same(value, self._shown[i]):
                continue
            pending[i] = value
            self._shown[i] = _remembered(value)
            changed = True
        if not changed:
            return
        self._pending = pending
        if self._delivery_timer is not None:
            return
        wait = (self.manager.output_every or 0) - (
            time.monotonic() - self._last_delivery
        )
        if wait <= 0 or self.ended:
            self._deliver_pending()
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._deliver_pending()
            return
        self._delivery_timer = loop.call_later(wait, self._deliver_pending)

    def _deliver_pending(self) -> None:
        """Queues the pending outputs for the queue event. Outputs it has not
        taken yet are merged into, so that one step delivers the newest."""
        if self._delivery_timer is not None:
            self._delivery_timer.cancel()
            self._delivery_timer = None
        pending, self._pending = self._pending, None
        if pending is None:
            return
        self._last_delivery = time.monotonic()
        if self.output is not None:
            merged = list(self.output.args)
            for i, value in enumerate(pending):
                if not is_skip(value):
                    merged[i] = value
            self.output = AdditionalOutputs(*merged)
            return
        self.output = AdditionalOutputs(*pending)
        self.lease.wake()

    def add_track(self, track: Track) -> bool:
        """Adds a track of the peer connection. A track that arrives after the
        stream ended is stopped at once; returns False then."""
        self.tracks.append(track)
        if self.ended:
            self._release()
            return False
        return True

    def take_output(self) -> AdditionalOutputs | None:
        """The outputs to deliver, for one step of the event's run. The last
        ones of an ended stream go out with the event's completion, as a
        stream's last outputs do, unless a failure is still to be reported."""
        outputs, self.output = self.output, None
        if outputs is None:
            return None
        if self.ended:
            if self.failure is None:
                self.lease.finish()
            else:
                self.lease.wake()
        return outputs

    @property
    def failure(self) -> dict[str, Any] | None:
        """The handler's error (see `StreamErrors.fail`), once it failed."""
        return self.errors.failure if self.errors else None

    def close(self) -> None:
        """
        Ends the stream, from whichever path notices the end first; later calls
        only release what was added since. The media stops at once. The queue
        event then delivers the pending outputs and ends (see `stream_run`),
        which needs a worker slot, so the stream's place is freed only then.
        """
        first = not self.ended
        if first:
            self.state = StreamState.ENDING
            if self.errors is not None:
                self.errors.stream_ended()
            # The last values go out with the event's end, without waiting
            self._deliver_pending()
        self._release()
        if first:
            self.lease.wake()

    async def shut_down(self) -> None:
        """Waits, at most `SHUTDOWN_WAIT`, for what the stream's end started:
        a gr.Info in a generator's `finally` or in `shutdown()` reaches the
        page only while the event has not completed yet. Closing a generator
        also waits for the step it is running."""
        pending = [task for task in self._shutdowns if not task.done()]
        self._shutdowns.clear()
        if not pending:
            return
        _, still_running = await asyncio.wait(pending, timeout=SHUTDOWN_WAIT)
        if still_running:
            # Waited for once: the next stream, which would wait for them
            # too (see `_wait_for_shutdowns`), does not
            self.manager.shutdowns.difference_update(still_running)
            logger.warning(
                "A stream's generator or handler is still shutting down after "
                "%s s; its event completes anyway",
                SHUTDOWN_WAIT,
            )

    def _in_handler_context(self, coroutine: Any) -> Any:
        """`coroutine`, run where the handler runs: a close from the page's
        request or from the watcher has no stream event in its context, and
        a gr.Info in a generator's `finally` or in `shutdown()` needs it."""
        context = self.handler_context

        async def run() -> Any:
            if context is not None:
                context.apply()
            return await coroutine

        return run()

    def _release(self) -> None:
        manager = self.manager
        if self.pc is not None:
            manager._close_pc(self.pc)
            self.pc = None
        tracks, self.tracks = self.tracks, []
        self.channel = None
        self.registry.pending_candidates.pop(self.id, None)
        for track in tracks:
            # Stopping a track ends its loops; its "ended" event calls close()
            # again, which then finds nothing left to release
            track.stop()
            if isinstance(track, ServerToClientAudio | ServerToClientVideo):
                self._shutdowns.add(
                    manager._add_shutdown(
                        self._in_handler_context(track.close_generator())
                    )
                )
            elif isinstance(track, VideoCallback) and track.on_close is not None:
                # A frame function's per-stream state, e.g. its generator
                self._shutdowns.add(
                    manager._add_shutdown(self._in_handler_context(track.on_close()))
                )
        # Handler classes, once each: both tracks of an audio-video connection
        # share one handler
        for track in tracks:
            if not isinstance(track, AudioCallback | HandlerVideoTrack):
                continue
            handler = track.event_handler
            if not isinstance(handler, StreamHandlerBase):
                continue
            if id(handler) in self._shut_down_handlers:
                continue
            self._shut_down_handlers.add(id(handler))
            # A handler blocked in wait_for_args() would wait forever
            handler.args_set.set()
            self._shutdowns.add(
                manager._add_shutdown(
                    self._in_handler_context(manager._shut_down(handler))
                )
            )
        # Calls still running in their threads, which closing stops not
        manager._add_shutdown(self.calls.wait(SHUTDOWN_WAIT))

    async def watch(self) -> None:
        """
        Keeps the stream and its queue event in step for the life of the
        stream (see `QueueLease.keep`), then lets go of everything the stream
        holds once the event is over, however it ended.
        """
        try:
            await self.lease.keep(self)
        finally:
            pc = self.pc
            try:
                # Before awaiting anything: the handler's shutdown is then
                # registered for the next stream to wait for
                self.close()
                if pc is not None:
                    await pc.close()
            finally:
                self.state = StreamState.ENDED
                self.registry.remove(self)


def to_rtc_configuration(
    rtc_configuration: dict[str, Any] | None,
) -> RTCConfiguration | None:
    if rtc_configuration is None:
        return None
    return RTCConfiguration(
        iceServers=[
            RTCIceServer(
                urls=server["urls"],
                username=server.get("username"),
                credential=server.get("credential"),
            )
            for server in rtc_configuration.get("iceServers", [])
        ]
    )


def instantiate_handler(handler: HandlerType, request: Any = None) -> HandlerType:
    """
    Returns the handler object for a new connection: a new instance when a
    handler class was given, a copy when an instance was given, and the
    callable itself otherwise. Handler methods are wrapped so that exceptions
    reach the client as errors.
    """
    instance: StreamHandlerImpl
    if inspect.isclass(handler) and issubclass(handler, StreamHandlerBase):
        instance = cast(StreamHandlerImpl, handler())
    elif isinstance(handler, StreamHandlerBase):
        instance = cast(StreamHandlerImpl, handler).copy()
    elif isinstance(handler, VideoOptions):
        if handler.per_stream is not None:
            frame_fn, close = handler.per_stream(request)
            return VideoOptions(
                callable=webrtc_error_handler(frame_fn),
                fps=handler.fps,
                skip_frames=handler.skip_frames,
                close=close,
            )
        return VideoOptions(
            callable=webrtc_error_handler(bind_special_args(handler.callable, request)),
            fps=handler.fps,
            skip_frames=handler.skip_frames,
        )
    else:
        return webrtc_error_handler(bind_special_args(cast(Callable, handler), request))
    cast(Any, instance).start_up = bind_special_args(instance.start_up, request)
    # Not shutdown(): it cleans up after the stream, which may have ended well,
    # and _shut_down logs its errors
    for name in (
        "emit",
        "receive",
        "start_up",
        "video_receive",
        "video_emit",
    ):
        if hasattr(instance, name):
            setattr(instance, name, webrtc_error_handler(getattr(instance, name)))
    return instance


def _failed(error: str, **meta: Any) -> dict[str, Any]:
    return {"status": "failed", "meta": {"error": error, **meta}}


def _parse_ice_candidate(candidate: dict[str, Any]) -> RTCIceCandidate | None:
    # Example: "candidate:2393089663 1 udp 2122260223 192.168.86.60 63692 typ host ..."
    line = candidate.get("candidate", "")
    if not line.startswith("candidate:"):
        return None
    sdp = line.split(":", 1)[1]
    parts = sdp.split()
    if len(parts) < 8 or parts[6] != "typ":
        return None
    try:
        parsed = candidate_from_sdp(sdp)
    except ValueError:
        return None
    parsed.sdpMid = candidate.get("sdpMid")
    parsed.sdpMLineIndex = candidate.get("sdpMLineIndex")
    return parsed


class ConnectionManager:
    """The handler and settings of one stream with `transport=` (see the
    module docstring and `transport.transport_event`)."""

    def __init__(
        self,
        *,
        handler: HandlerType,
        mode: Mode,
        modality: Modality,
        time_limit: float | None,
        allow_extra_tracks: bool,
        input_media: list[str] | None = None,
        output_media: list[str] | None = None,
        emitting: list[str] | None = None,
        server_rtc_configuration: dict[str, Any] | None,
        on_time_limit: Literal["rejoin", "stop"] = "rejoin",
        video_bitrate: dict[str, int] | None = None,
        rtc_configuration: dict[str, Any] | Callable | None = None,
        output_every: float | None = None,
        adapt_handler: Callable[[Any], None] | None = None,
        prepare_inputs: Callable[[list[Any], str | None, Any], Awaitable[list[Any]]]
        | None = None,
    ) -> None:
        self.handler = handler
        # Adapts each connection's handler instance (see transport.transport_event)
        self.adapt_handler = adapt_handler
        # Preprocesses the input values a page sends over the data channel, as
        # an event's inputs are (given the values and the stream's session)
        self.prepare_inputs = prepare_inputs
        self.mode = mode
        self.modality = modality
        # By default the stream's own media, as its mode has them
        kinds: list[str] = (
            ["audio", "video"] if modality == "audio-video" else [modality]
        )
        if input_media is None:
            input_media = kinds if mode != "receive" else []
        if output_media is None:
            output_media = kinds if mode != "send" else []
        self.input_media = set(input_media)
        self.output_media = set(output_media)
        # The kinds whose emit method runs: of an audio and video handler,
        # those it implements, which also update the other outputs
        self.emitting = set(kinds if emitting is None else emitting)
        self.time_limit = time_limit
        self.on_time_limit: Literal["rejoin", "stop"] = on_time_limit
        self.allow_extra_tracks = allow_extra_tracks
        self.rtc_configuration = rtc_configuration
        self.server_rtc_configuration = to_rtc_configuration(server_rtc_configuration)
        self.video_bitrate = video_bitrate
        # The shortest interval between deliveries of a stream's outputs
        # besides the media (see Stream.add_output)
        self.output_every = output_every
        self.tasks: set[asyncio.Task] = set()
        self.shutdowns: set[asyncio.Task] = set()

    def admit(
        self, webrtc_id: str, event: EventHandle, registry: StreamRegistry
    ) -> bool:
        """
        Lets a stream in. Called by the first call of the stream's queue event,
        that is, once the stream's turn has come. An event admits one stream,
        and a stream id is admitted once: returns False when another event
        already holds the id.
        """
        existing = registry.streams.get(webrtc_id)
        if existing is not None:
            return existing.event.id == event.id
        stream = Stream(webrtc_id, self, event, registry)
        stream.lease.begin(webrtc_id)
        registry.add(stream)
        stream.watcher = self._spawn(stream.watch())
        return True

    @staticmethod
    async def _drain(track: AudioCallback | HandlerVideoTrack) -> None:
        """
        Runs the track of a handler class whose output nobody plays (a kind
        of media the stream does not send back): its output still has to be
        read, or its AdditionalOutputs never reach the
        page, CloseStream never takes effect, and audio frames pile up.
        Frames it returns are dropped.
        """
        while track.readyState != "ended":
            try:
                await track.recv()
            except (HandlerFailedError, MediaStreamError):
                # A failed handler has already ended the stream
                return

    @staticmethod
    async def _start(track: AudioCallback | VideoCallback) -> None:
        """Starts a track whose output nobody plays and nothing needs to
        read; one stopped before it starts has nothing to report."""
        try:
            await track.start()
        except (HandlerFailedError, MediaStreamError):
            return

    @staticmethod
    async def _discard(track: MediaStreamTrack) -> None:
        """Reads a track the stream does not use until it ends with the
        peer connection."""
        while track.readyState != "ended":
            try:
                await track.recv()
            except MediaStreamError:
                return

    def _spawn(self, coroutine: Any) -> asyncio.Task:
        # The event loop keeps only weak references to tasks
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def _close_pc(self, pc: RTCPeerConnection) -> None:
        if pc.connectionState != "closed":
            self._spawn(pc.close())

    def _add_shutdown(self, coroutine: Any) -> asyncio.Task:
        shutdown = self._spawn(coroutine)
        self.shutdowns.add(shutdown)
        shutdown.add_done_callback(self.shutdowns.discard)
        return shutdown

    @staticmethod
    async def _shut_down(handler: StreamHandlerBase) -> None:
        # A sync shutdown() runs in a worker thread like the handler's other
        # methods: it may join a worker or wait for a queue to drain
        try:
            if inspect.iscoroutinefunction(handler.shutdown):
                # Declared sync on the base class; a subclass may make it async
                await cast(Any, handler).shutdown()
            else:
                await run_in_thread(handler.shutdown)
        except Exception:
            logger.exception("Stream handler shutdown() failed")
        # No reset(): each connection has its own handler, and clearing
        # args_set would block a last call of the handler that still waits
        # for its inputs (close() set args_set to release it)

    async def _wait_for_shutdowns(self) -> None:
        pending = [task for task in self.shutdowns if not task.done()]
        if not pending:
            return
        _, still_running = await asyncio.wait(pending, timeout=SHUTDOWN_WAIT)
        if still_running:
            # Waited for once: one that never ends must not delay every later
            # stream. `self.tasks` still holds them.
            self.shutdowns.difference_update(still_running)
            logger.warning(
                "A stream handler's shutdown(), or a call of the stream's "
                "function, is still running after %s s; starting the next "
                "stream anyway",
                SHUTDOWN_WAIT,
            )

    async def _resolve_rtc_configuration(self, request: Any = None) -> dict[str, Any]:
        config = self.rtc_configuration
        if config is None:
            return {}
        if not callable(config):
            return cast(dict[str, Any], config)
        # Same injection as event listeners, so that the function can e.g.
        # issue TURN credentials with the visitor's gr.OAuthToken
        args, *_ = special_args(config, [], request)
        if is_async(config):
            result = await cast(Callable[..., Awaitable[Any]], config)(*args)
        else:
            result = await anyio.to_thread.run_sync(config, *args)
        if not isinstance(result, dict):
            raise TypeError(
                "The rtc_configuration function must return a dict, but it "
                f"returned a {type(result).__name__}."
            )
        return result

    async def rtc_configuration_for(self, request: Any = None) -> dict[str, Any]:
        """The browser's configuration, or the error to show instead."""
        try:
            return await self._resolve_rtc_configuration(request)
        except Exception as e:
            # A gr.Error is a message for the visitor (e.g. "sign in first"),
            # not a failure
            if not isinstance(e, Error):
                logger.exception("Could not resolve rtc_configuration")
            blocks = LocalContext.blocks.get(None)
            payload = error_payload(e, bool(blocks and blocks.show_error))
            return {"error": payload["error"] or "An error occurred."}

    async def _prepare_and_set_inputs(self, stream: Stream, values: list[Any]) -> None:
        """Preprocesses the input values a page sent and pushes them into the
        stream, unless newer values arrived meanwhile."""
        stream.inputs_seq += 1
        seq = stream.inputs_seq
        try:
            prepared = await cast(Callable, self.prepare_inputs)(
                values, stream.event.session_hash, stream.blocks
            )
        except Exception as e:
            # Fails the stream's event with the error, as preprocessing does
            # for any event
            logger.exception("Could not preprocess the inputs of stream %s", stream.id)
            if stream.errors is not None:
                stream.errors.fail(e)
            return
        if stream.inputs_seq == seq:
            for i, value in stream.carried.items():
                prepared[i] = value
            stream.set_inputs(prepared)

    async def handle_offer(
        self, stream: Stream, body: dict[str, Any], request: Any = None
    ) -> dict[str, Any]:
        """
        Creates the peer connection of an admitted stream from the client's SDP
        offer and returns the answer. `request` is the visitor's `gr.Request`,
        for the handler's special parameters. If the connection cannot be set
        up, for example because the handler class cannot be created, the
        stream ends and the error is returned for the page to show.
        """
        session_hash = getattr(request, "session_hash", None)
        # The queue frees an ended stream's place before its handler has shut
        # down. With concurrency_limit=1, a model that each handler loads must
        # not be in memory twice, so the next handler waits.
        if stream.event.concurrency_limit == 1:
            await self._wait_for_shutdowns()
        if stream.ended or not stream.owned_by(session_hash):
            return _failed("not_admitted")
        # Another offer for the same id may have waited for the admission too.
        # Nothing awaits between this check and claiming the stream below.
        if stream.pc is not None:
            return _failed("connection_already_exists")

        # The handler's tasks and threads are all started from here, so they
        # inherit the stream's queue event, through which gr.Warning and
        # gr.Info reach the page as an event's do, and where errors go
        blocks = LocalContext.blocks.get(None)
        show_error = bool(blocks and blocks.show_error)
        errors = StreamErrors(
            asyncio.get_running_loop(),
            end_stream=stream.close,
            show_error=show_error,
        )
        LocalContext.event_id.set(stream.event.id)
        current_errors.set(errors)
        stream.errors = errors
        stream.handler_context = HandlerContext.capture()
        current_calls.set(stream.calls)
        freeze_gc_in_forked_processes()
        pc = RTCPeerConnection(configuration=self.server_rtc_configuration)
        stream.pc = pc
        stream.state = StreamState.CONNECTING
        try:
            return await self._connect(stream, pc, body, request)
        except Exception as e:
            if stream.ended and errors.failure is None:
                # Stopped during setup (Stop, time limit, cancels=): not a failure
                await pc.close()
                return _failed("not_admitted")
            await pc.close()
            if errors.failure is not None:
                # A handler that started meanwhile failed: show its error
                payload = errors.failure
            else:
                if not isinstance(e, Error):
                    logger.exception("Could not set up the stream")
                payload = error_payload(e, show_error)
                # The event fails with it; a client also gets it in the answer
                errors.failure = payload
            stream.close()
            return _failed(
                "setup_failed", message=payload["error"] or "An error occurred."
            )

    async def _connect(
        self,
        stream: Stream,
        pc: RTCPeerConnection,
        body: dict[str, Any],
        request: Any,
    ) -> dict[str, Any]:
        session_hash = getattr(request, "session_hash", None)
        offer = RTCSessionDescription(sdp=body["sdp"], type=body["type"])
        handler = instantiate_handler(self.handler, request)
        if self.adapt_handler is not None:
            self.adapt_handler(handler)
        set_outputs = stream.add_output
        context = stream.context
        inputs = stream.inputs
        mirror = body.get("mirror") is True
        rejected: list[str] = []

        @pc.on("iceconnectionstatechange")
        async def on_iceconnectionstatechange():
            logger.debug("ICE connection state change %s", pc.iceConnectionState)
            if pc.iceConnectionState == "failed":
                await pc.close()
                stream.close()

        @pc.on("connectionstatechange")
        async def on_connectionstatechange():
            logger.debug("pc.connectionState %s", pc.connectionState)
            if pc.connectionState in ["failed", "closed"]:
                await pc.close()
                stream.close()
            if pc.connectionState == "connected":
                stream.mark_connected(pc)

        def extra_track(track: MediaStreamTrack, reason: str) -> None:
            if not self.allow_extra_tracks:
                rejected.append(reason)
                return
            # aiortc queues every frame it decodes until the track is read,
            # without a bound, so a track nobody uses is read and dropped
            self._spawn(self._discard(track))

        used_kinds: set[str] = set()

        @pc.on("track")
        def on_track(track):
            relay = MediaRelay()
            cb: Track
            if self.mode == "receive":
                extra_track(track, f"mode 'receive' takes no {track.kind} track")
                return
            if track.kind not in self.input_media:
                extra_track(track, f"the stream takes no {track.kind} track")
                return
            if track.kind in used_kinds:
                extra_track(track, f"a stream takes one {track.kind} track")
                return
            if (
                self.modality == "video"
                and track.kind == "video"
                and isinstance(handler, VideoStreamHandler | AsyncVideoStreamHandler)
            ):
                handler._loop = asyncio.get_running_loop()
                cb = HandlerVideoTrack(
                    relay.subscribe(track),
                    event_handler=cast(Callable, handler),
                    set_additional_outputs=set_outputs,
                    fps=handler.fps,
                    context=context,
                    inputs=inputs,
                    mirror=mirror,
                )
            elif self.modality == "video" and track.kind == "video":
                callback = handler
                extra: dict[str, Any] = {}
                if isinstance(handler, VideoOptions):
                    callback = handler.callable
                    extra = {
                        "fps": handler.fps,
                        "skip_frames": handler.skip_frames,
                        "on_close": handler.close,
                    }
                cb = VideoCallback(
                    relay.subscribe(track),
                    event_handler=cast(Callable, callback),
                    set_additional_outputs=set_outputs,
                    mode=self.mode,
                    context=context,
                    inputs=inputs,
                    mirror=mirror,
                    **extra,
                )
            elif self.modality == "audio-video" and track.kind == "video":
                av_handler = cast(AudioVideoStreamHandlerImpl, handler)
                cb = HandlerVideoTrack(
                    relay.subscribe(track),
                    event_handler=cast(Callable, av_handler),
                    set_additional_outputs=set_outputs,
                    fps=av_handler.fps,
                    context=context,
                    inputs=inputs,
                    mirror=mirror,
                )
            elif self.modality in ["audio", "audio-video"] and track.kind == "audio":
                audio_handler = cast(StreamHandlerImpl, handler)
                audio_handler._loop = asyncio.get_running_loop()
                cb = AudioCallback(
                    relay.subscribe(track),
                    event_handler=audio_handler,
                    set_additional_outputs=set_outputs,
                    context=context,
                    inputs=inputs,
                    emits="audio" in self.emitting,
                )
            else:
                extra_track(
                    track,
                    f"Unsupported track kind '{track.kind}' for modality "
                    f"'{self.modality}'",
                )
                return

            used_kinds.add(track.kind)
            if not stream.add_track(cb):
                return
            # A handler that returns CloseStream stops its track: end the
            # stream here, whether or not the browser reacts to "end_stream"
            cb.on("ended", stream.close)
            if stream.channel is not None:
                for conn in stream.tracks:
                    conn.set_channel(stream.channel)
            if track.kind in self.output_media:
                pc.addTrack(cb)
            elif (isinstance(cb, AudioCallback) and cb.emits) or (
                isinstance(cb, HandlerVideoTrack)
                and (
                    isinstance(handler, VideoStreamHandler | AsyncVideoStreamHandler)
                    or "video" in self.emitting
                )
            ):
                self._spawn(self._drain(cb))
            else:
                self._spawn(self._start(cb))

        if self.mode == "receive":
            cb: Track
            if self.modality == "video":
                if isinstance(handler, VideoOptions):
                    cb = ServerToClientVideo(
                        cast(Callable, handler.callable),
                        set_additional_outputs=set_outputs,
                        fps=handler.fps,
                        context=context,
                        inputs=inputs,
                    )
                else:
                    cb = ServerToClientVideo(
                        cast(Callable, handler),
                        set_additional_outputs=set_outputs,
                        context=context,
                        inputs=inputs,
                    )
            else:
                cb = ServerToClientAudio(
                    cast(Callable, handler),
                    set_additional_outputs=set_outputs,
                    context=context,
                    inputs=inputs,
                )
            pc.addTrack(cb)
            stream.add_track(cb)
            cb.on("ended", stream.close)
        else:
            # A kind an audio and video handler sends back without taking it
            # (e.g. video for the microphone): a track with nothing to read,
            # added before the offer is set, as in receive mode
            for kind in sorted(self.output_media - self.input_media):
                av_handler = cast(AudioVideoStreamHandlerImpl, handler)
                out: Track
                if kind == "audio":
                    av_handler._loop = asyncio.get_running_loop()
                    out = AudioCallback(
                        None,
                        event_handler=av_handler,
                        set_additional_outputs=set_outputs,
                        context=context,
                        inputs=inputs,
                    )
                else:
                    out = HandlerVideoTrack(
                        None,
                        event_handler=cast(Callable, av_handler),
                        set_additional_outputs=set_outputs,
                        fps=av_handler.fps,
                        context=context,
                        inputs=inputs,
                    )
                pc.addTrack(out)
                stream.add_track(out)
                out.on("ended", stream.close)

        @pc.on("datachannel")
        def on_datachannel(channel):
            logger.debug("Data channel established: %s", channel.label)
            stream.channel = channel

            # The page sends the values of the other inputs here
            @channel.on("message")
            def on_message(message: Any) -> None:
                try:
                    data = json.loads(message) if isinstance(message, str) else None
                except ValueError:
                    data = None
                if (
                    isinstance(data, dict)
                    and data.get("type") == "input"
                    and isinstance(data.get("data"), list)
                ):
                    if self.prepare_inputs is None:
                        stream.set_inputs(list(data["data"]))
                    else:
                        task = asyncio.ensure_future(
                            self._prepare_and_set_inputs(stream, list(data["data"]))
                        )
                        self.tasks.add(task)
                        task.add_done_callback(self.tasks.discard)

            async def set_channel():
                while not stream.tracks:
                    if stream.ended:
                        return
                    await asyncio.sleep(0.05)
                for conn in stream.tracks:
                    conn.set_channel(channel)

            self._spawn(set_channel())

        from aiortc.sdp import SessionDescription

        media = SessionDescription.parse(offer.sdp).media

        def own(kind: str) -> Any:
            return next((m for m in media if m.kind == kind), None)

        # A kind it takes must come from the page, and one it only sends back
        # must reach it
        missing = [
            kind
            for kind in sorted(self.input_media)
            if own(kind) is None or own(kind).direction not in ("sendrecv", "sendonly")
        ] + [
            kind
            for kind in sorted(self.output_media - self.input_media)
            if own(kind) is None or own(kind).direction == "inactive"
        ]
        if self.modality == "audio-video" and missing:
            # Its handler starts with the audio track; a camera alone streams
            # from a gr.Image or a plain function
            if self.input_media == {"audio", "video"}:
                rejected.append(
                    "This stream takes audio and video: offer both tracks as "
                    "sendrecv or sendonly."
                )
            elif missing[0] in self.input_media:
                rejected.append(
                    f"This stream takes {missing[0]} from the page: offer the "
                    f"{missing[0]} track as sendrecv or sendonly."
                )
            else:
                rejected.append(
                    f"This stream sends {missing[0]} back: offer a recvonly "
                    f"{missing[0]} transceiver."
                )
        if self.mode != "receive":
            # Only sending the media back reads the stream's own track (the
            # first of each kind) in this mode, so offered as sendonly it
            # would never be read, while aiortc queues its frames without a
            # bound; a kind it only sends back would never reach the page.
            # Extra tracks are dealt with by extra_track.
            for kind in sorted(self.output_media):
                if own(kind) is None or own(kind).direction != "sendonly":
                    continue
                rejected.append(
                    "This stream sends its media back: offer the track as "
                    "sendrecv, not sendonly."
                    if kind in self.input_media
                    else f"This stream sends {kind} back: offer a recvonly "
                    f"{kind} transceiver, not a sendonly track."
                )
        await pc.setRemoteDescription(offer)
        if rejected:
            await pc.close()
            # As for a handler that cannot start
            cast(StreamErrors, stream.errors).failure = {"error": rejected[0]}
            stream.close()
            return _failed("unsupported_track", message=rejected[0])
        for sender, candidate in stream.registry.pending_candidates.pop(stream.id, []):
            if sender != session_hash:
                continue
            try:
                await pc.addIceCandidate(candidate)
            except Exception as e:
                logger.error("Error adding ICE candidate: %s", e, exc_info=True)

        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)
        sdp = pc.localDescription.sdp
        if self.video_bitrate:
            limit_video_encoders(pc, self.video_bitrate)
            sdp = add_bitrate_hints(sdp, self.video_bitrate)
        return {
            "sdp": sdp,
            "type": pc.localDescription.type,
            # What is left of the time limit (all of it before the first
            # step), so the browser can show it
            "time_limit": stream.lease.remaining_time(),
        }


async def handle_signal(body: dict[str, Any], request: Any = None) -> dict[str, Any]:
    """
    Handles one signalling message from the client: an SDP offer, which
    creates the peer connection and returns the answer, or a trickled ICE
    candidate. Both go to the stream with that id.
    """
    if body.get("type") == "ice-candidate" and "candidate" in body:
        return await _add_ice_candidate(body, getattr(request, "session_hash", None))
    webrtc_id = body.get("webrtc_id")
    if not webrtc_id or "sdp" not in body:
        return _failed("invalid_offer")
    registry = current_registry()
    if registry is None:
        return _failed("not_admitted")
    stream = registry.get(webrtc_id)
    if stream is not None and stream.pc is not None:
        return _failed("connection_already_exists")
    stream = await registry.wait_for_admission(webrtc_id)
    if stream is None:
        return _failed("not_admitted")
    return await stream.manager.handle_offer(stream, body, request)


async def _add_ice_candidate(
    body: dict[str, Any], session_hash: str | None
) -> dict[str, Any]:
    webrtc_id = body.get("webrtc_id")
    if not webrtc_id:
        return _failed("unknown_connection")
    registry = current_registry()
    stream = registry.get(webrtc_id) if registry is not None else None
    # The page makes its connection only after the stream's turn, so a
    # candidate for a stream not admitted for this session is not kept
    if registry is None or stream is None or not stream.owned_by(session_hash):
        return _failed("unknown_connection")
    pc = stream.pc
    if pc is not None and pc.connectionState == "closed":
        return _failed("connection_closed")
    try:
        candidate = _parse_ice_candidate(body["candidate"])
        if candidate is None:
            logger.error("Invalid candidate format: %s", body["candidate"])
            return _failed("invalid_candidate_format")
        if pc is None:
            registry.keep_candidate(stream.id, session_hash, candidate)
            return {"status": "success"}
        await pc.addIceCandidate(candidate)
        return {"status": "success"}
    except Exception as e:
        logger.error("Error adding ICE candidate: %s", e, exc_info=True)
        return _failed(str(e))


async def stream_run(
    manager: ConnectionManager,
    webrtc_id: str | None,
    carried: dict[int, Any] | None = None,
) -> AsyncGenerator[AdditionalOutputs | None, None]:
    """
    The run of a stream's queue event, a lease (`BlockFunction.lease`) that
    the queue steps each time the stream wakes it. Its first step admits the
    stream; each later step gives the next AdditionalOutputs, or None when
    there is none. Once the stream has ended and its outputs are delivered,
    it raises the handler's error if it failed, or else finishes the event
    with a step that changes nothing: a run that just ran out would complete
    with empty outputs, which the page would apply. `manager` is the one that
    the event's function was created with; after a hot reload the run keeps
    the stream it admitted. `carried` are the values the stream keeps for
    some of its extra inputs (see `Stream.carried`).
    """
    blocks = LocalContext.blocks.get(None)
    queue = blocks._queue if blocks is not None else None
    event = (
        queue.event_handle(LocalContext.event_id.get(None))
        if queue is not None
        else None
    )
    if event is None:
        return
    registry = registry_for(queue)
    refusal = None
    if not isinstance(webrtc_id, str) or not webrtc_id:
        refusal = "it has no stream id"
    elif not event.live:
        refusal = "its event is over"
    elif not manager.admit(webrtc_id, event, registry):
        refusal = "another event holds its stream id"
    if refusal is not None:
        # The page still takes this as its turn and its offer is refused
        # later, so the reason is only here
        logger.warning(
            "Did not admit stream %r of event %s: %s", webrtc_id, event.id, refusal
        )
        event.finish()
        yield None
        return
    stream = registry.by_event[event.id]
    # Set before the turn reaches the page, which only then sends the inputs
    stream.carried = dict(carried or {})
    stream.blocks = blocks
    try:
        yield None
        while True:
            if stream.ended:
                # The step after this one completes the event
                await stream.shut_down()
            outputs = stream.take_output()
            if outputs is not None:
                yield outputs
            elif stream.ended:
                failure = stream.failure
                if failure is not None:
                    # The server has logged it
                    raise Error(
                        # None when show_error hides it: the page's generic text
                        cast(str, failure["error"]),
                        title=cast(str, failure.get("title") or "Error"),
                        # Only a gr.Error has one; None keeps it open
                        duration=cast(float | None, failure.get("duration", 10)),
                        visible=bool(failure.get("visible", True)),
                        print_exception=False,
                    )
                stream.lease.finish()
                yield None
                return
            else:
                yield None
    finally:
        # A run closed by the queue (`cancels=`, /cancel) ends its stream at
        # once: the queue has already freed the stream's place, and with
        # concurrency_limit=1 the next stream must find this handler's
        # shutdown to wait for (see `_wait_for_shutdowns`)
        stream.close()


def end_admitted_stream(event_id: str) -> bool:
    """Ends the stream that queue event `event_id` admitted; False if it has none."""
    stream = stream_of_event(event_id)
    if stream is None or stream.registry.streams.get(stream.id) is not stream:
        return False
    stream.close()
    return True


async def stream_admitted(
    webrtc_id: str | None, session_hash: str | None
) -> tuple[ConnectionManager, Stream] | None:
    """
    The stream and its manager, if its turn has come, it has not ended, and it
    belongs to this browser session. Waits a little for an admission that is
    just under way.
    """
    if not webrtc_id:
        return None
    registry = current_registry()
    if registry is None:
        return None
    stream = await registry.wait_for_admission(webrtc_id)
    if stream is None or not stream.owned_by(session_hash) or stream.ended:
        return None
    return stream.manager, stream


async def get_rtc_configuration(
    body: dict[str, Any] | None, request: Any = None
) -> dict[str, Any]:
    """
    The browser's configuration for a stream. Only for a stream whose turn has
    come, and only to the page that started it: the configuration may hold
    TURN credentials billed to the app's owner, so the queue's limits have to
    cap who gets them.
    """
    webrtc_id = body.get("webrtc_id") if isinstance(body, dict) else None
    admitted = await stream_admitted(webrtc_id, getattr(request, "session_hash", None))
    if admitted is None:
        return {
            "error": "The stream's turn in the queue ended before it "
            "connected. Please try again."
        }
    manager, stream = admitted
    # Once per stream, however often the page asks: each call of the author's
    # function may issue credentials on their account
    if stream.rtc_configuration is None:
        stream.rtc_configuration = asyncio.ensure_future(
            manager.rtc_configuration_for(request)
        )
    return await asyncio.shield(stream.rtc_configuration)
