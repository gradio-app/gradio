"""aiortc media tracks that connect one WebRTC stream to its handler.

Incoming tracks are wrapped so that every frame reaches the handler, and the
same objects act as outgoing tracks that the peer connection pulls frames from.
"""

from __future__ import annotations

import asyncio
import fractions
import functools
import inspect
import logging
import math
import threading
import time
import weakref
from collections.abc import Awaitable, Callable, Generator, Iterator
from typing import Any, Literal, cast

import anyio
import numpy as np
import numpy.typing as npt
from aiortc import AudioStreamTrack, MediaStreamTrack, VideoStreamTrack
from aiortc.contrib.media import AudioFrame, VideoFrame
from aiortc.mediastreams import VIDEO_CLOCK_RATE, VIDEO_TIME_BASE, MediaStreamError

from gradio import processing_utils
from gradio.streaming.handlers import (
    AsyncAudioVideoStreamHandler,
    AsyncHandler,
    AsyncVideoStreamHandler,
    AudioEmitType,
    StreamHandlerBase,
    StreamHandlerImpl,
    VideoStreamHandler,
    VideoTrackHandler,
)
from gradio.streaming.utils import (
    AdditionalOutputs,
    CloseStream,
    Context,
    DataChannel,
    StreamInputs,
    counted,
    create_message,
    current_context,
    first_step_done,
    send_to_page,
)
from gradio.webrtc.handlers import VideoEventHandler
from gradio.webrtc.utils import (
    EMPTY_EMIT_WAIT,
    GENERATOR_DONE,
    RECEIVE_AUDIO_BUFFER,
    SKIPPED_FRAME,
    HandlerContext,
    HandlerFailedError,
    current_channel,
    handler_failed,
    player_worker_decode,
    split_output,
)

logger = logging.getLogger(__name__)

# Put on a track's queue when it stops, so that a recv() waiting on the queue
# ends instead of waiting forever
_STOPPED = object()


class TrackHandlerFailedError(HandlerFailedError, MediaStreamError):
    """
    A handler's failure raised from a track's recv(). It has been reported
    already, and aiortc's sender takes a MediaStreamError as the end of the
    track instead of logging another traceback.
    """


def track_ended_by(error: BaseException) -> TrackHandlerFailedError:
    failed = handler_failed(error)
    if isinstance(failed, TrackHandlerFailedError):
        return failed
    return TrackHandlerFailedError(str(failed))


def rgb_frame(array: Any) -> VideoFrame:
    """
    A video frame, in the encoders' yuv420p, from an image array as gr.Image
    takes it: RGB, RGBA (the alpha channel is dropped) or grayscale as (H, W),
    of any numeric dtype (scaled to uint8).
    """
    array = processing_utils._convert(array, np.uint8, force_copy=False)
    if array.ndim == 2:
        array = np.repeat(array[..., None], 3, axis=2)
    elif array.shape[-1] == 4:
        array = np.ascontiguousarray(array[..., :3])
    height, width = array.shape[:2]
    if height % 2 or width % 2:
        # H.264 takes only even sizes, and the viewer's browser picks the codec
        array = np.pad(array, ((0, height % 2), (0, width % 2), (0, 0)), mode="edge")
    # PyAV keeps a converter per thread, and one with worker threads of its own
    # hangs a forked process (a ZeroGPU call, #14122) that frees it. So frames
    # are converted with one thread, and here rather than by aiortc's encoders.
    frame = VideoFrame.from_ndarray(array, format="rgb24")
    return frame.reformat(format="yuv420p", threads=1)


def _spawn(coroutine: Any) -> asyncio.Task:
    """Starts a background task of a track, whose errors are logged when it ends."""
    task = asyncio.create_task(coroutine)
    task.add_done_callback(_log_task_error)
    return task


def _log_task_error(task: asyncio.Task) -> None:
    # A handler's errors were reported where they happened (handler_failed)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None and not isinstance(
        error, HandlerFailedError | MediaStreamError
    ):
        logger.error("Error in a stream task", exc_info=error)


_thread_limiters: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, anyio.CapacityLimiter
] = weakref.WeakKeyDictionary()


async def run_in_thread(fn: Callable, *args: Any) -> Any:
    """
    Runs a sync handler call in a worker thread, in the caller's context (the
    visitor's request, the stream's queue event and errors), so that it does
    not stall the event loop. Its threads are counted apart from the default
    limiter, whose `max_threads` tokens Gradio's sync event listeners share,
    so that busy streams do not hold those up.
    """
    return await anyio.to_thread.run_sync(
        counted(fn), *args, limiter=_stream_thread_limiter()
    )


async def convert_in_thread(fn: Callable, *args: Any) -> Any:
    """
    Runs a frame conversion in a worker thread, with the same limiter as
    `run_in_thread`: asyncio's default executor may be taken up by the app's
    own calls.
    """
    return await anyio.to_thread.run_sync(fn, *args, limiter=_stream_thread_limiter())


def _stream_thread_limiter() -> anyio.CapacityLimiter:
    loop = asyncio.get_running_loop()
    limiter = _thread_limiters.get(loop)
    if limiter is None:
        limiter = _thread_limiters[loop] = anyio.CapacityLimiter(math.inf)
    return limiter


async def wait_unless_stopped(event: asyncio.Event, stopped: asyncio.Event) -> None:
    """
    Waits for `event`. Raises MediaStreamError, which ends a track, once
    `stopped` is set, for example when a stream ends before its data channel
    opened.
    """
    if not event.is_set() and not stopped.is_set():
        waits = [asyncio.ensure_future(e.wait()) for e in (event, stopped)]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()
    if stopped.is_set():
        raise MediaStreamError


def audio_frame_to_array(frame: AudioFrame) -> npt.NDArray[np.int16]:
    """
    The samples of a packed s16 frame in gr.Audio's numpy layout: (samples,)
    for mono, (samples, channels) otherwise.
    """
    channels = len(frame.layout.channels)
    # Packed frames hold the channels interleaved in one row
    array = cast(npt.NDArray[np.int16], frame.to_ndarray()).reshape(-1, channels)
    return array[:, 0] if channels == 1 else array


class VideoCallback(VideoStreamTrack):
    """
    Video track for the "send" and "send-receive" modes: feeds each frame from
    the client to the handler and, in "send-receive", returns what the handler
    produced as the outgoing frame.
    """

    kind = "video"

    def __init__(
        self,
        track: MediaStreamTrack | None,
        event_handler: VideoEventHandler,
        context: Context,
        channel: DataChannel | None = None,
        set_additional_outputs: Callable | None = None,
        mode: Literal["send-receive", "send"] = "send-receive",
        fps: float = 30,
        skip_frames: bool = True,
        mirror: bool = False,
        inputs: StreamInputs | None = None,
        on_close: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__()
        self.track = track
        self.mirror = mirror
        self.event_handler = event_handler
        # Cleans up after the stream (see `VideoOptions.close`)
        self.on_close = on_close
        self.inputs = inputs if inputs is not None else StreamInputs()
        self.channel = channel
        self.set_additional_outputs = set_additional_outputs
        self.thread_quit = asyncio.Event()
        self.mode = mode
        self.channel_set = asyncio.Event()
        self.has_started = False
        self.fps = fps
        self.frame_ptime = 1.0 / fps
        self.skip_frames = skip_frames
        self.frame_queue: asyncio.Queue[Any] = asyncio.Queue()
        # The last frame the function made, sent again for a gr.skip()
        self.last_array: Any = None
        self.context = context
        self._clock_start: float | None = None
        self._clock_timestamp: int | None = None
        self._next_slot = 0.0

    def _newest(self, frame: Any) -> Any:
        """With skip_frames, the newest frame that has arrived instead of `frame`."""
        if self.skip_frames:
            while not self.frame_queue.empty():
                frame = self.frame_queue.get_nowait()
        return frame

    def set_channel(self, channel: DataChannel):
        self.channel = channel
        current_channel.set(channel)
        current_context.set(self.context)
        self.channel_set.set()

    @property
    def latest_args(self) -> list[Any] | None:
        """The values of the extra inputs, None until they arrive."""
        return self.inputs.values

    @latest_args.setter
    def latest_args(self, values: list[Any] | None) -> None:
        self.inputs.values = None if values is None else list(values)

    def set_args(self, args: list[Any]):
        self.inputs.set(args)

    def array_to_frame(self, array: Any) -> VideoFrame:
        return rgb_frame(array)

    def frame_to_array(self, frame: VideoFrame) -> npt.NDArray[np.uint8]:
        # One thread, as in rgb_frame
        array = cast(npt.NDArray[np.uint8], frame.to_ndarray(format="rgb24", threads=1))
        if self.mirror:
            # What the mirrored preview showed, as in gr.Image captures;
            # contiguous so that handlers can draw on it in place
            array = np.ascontiguousarray(array[:, ::-1])
        return array

    async def process_frames(self):
        while not self.thread_quit.is_set():
            try:
                await self.recv()
            except TimeoutError:
                continue
            except HandlerFailedError:
                self.stop()
                return
            except MediaStreamError:
                return

    async def start(self):
        """Runs the handler on every frame in mode="send", where nothing pulls the frames."""
        await self.process_frames()

    def stop(self):
        super().stop()
        logger.debug("video callback stop")
        self.thread_quit.set()
        self.frame_queue.put_nowait(_STOPPED)

    async def wait_for_channel(self):
        current_context.set(self.context)
        await wait_unless_stopped(self.channel_set, self.thread_quit)
        if current_channel.get() != self.channel:
            current_channel.set(self.channel)

    async def accept_input(self):
        self.has_started = True
        while not self.thread_quit.is_set():
            try:
                # Only started for a track that has an incoming one
                track = cast(MediaStreamTrack, self.track)
                frame = cast(VideoFrame, await track.recv())
                if self.thread_quit.is_set():
                    # Whatever is queued now ends with the stop marker
                    return
                if self.skip_frames:
                    # Only the newest frame would be used; a busy handler must
                    # not keep every older one in memory meanwhile
                    while not self.frame_queue.empty():
                        self.frame_queue.get_nowait()
                self.frame_queue.put_nowait(frame)
            except MediaStreamError:
                self.stop()
                return
            except Exception as e:
                handler_failed(e)
                self.stop()
                return

    def accept_input_in_background(self):
        if not self.has_started:
            self.accept_input_task = _spawn(self.accept_input())

    async def recv(self):
        self.accept_input_in_background()
        try:
            frame = self._newest(await self.frame_queue.get())
            # The handler runs on at most `fps` frames a second, unless it
            # takes every frame: the ones held back would only pile up
            wait = self._next_slot - time.monotonic()
            if frame is not _STOPPED and wait > 0 and self.skip_frames:
                await asyncio.sleep(wait)
                frame = self._newest(frame)
            if frame is _STOPPED:
                raise MediaStreamError
            self._next_slot = max(time.monotonic(), self._next_slot) + self.frame_ptime
            await self.wait_for_channel()
            # Until the values of the extra inputs arrive, the frame goes back
            # unprocessed (mirrored if need be)
            if self.latest_args is None and not self.mirror:
                if frame.format.name == "yuv420p":
                    return frame
                # Converted here rather than by aiortc's encoders, as in rgb_frame
                unprocessed = await convert_in_thread(
                    functools.partial(frame.reformat, format="yuv420p", threads=1)
                )
                unprocessed.pts = frame.pts
                unprocessed.time_base = frame.time_base
                return unprocessed
            frame_array = await convert_in_thread(self.frame_to_array, frame)
            if self.thread_quit.is_set():
                # Stopped while the frame was converted
                raise MediaStreamError
            if self.latest_args is None:
                unprocessed = await convert_in_thread(self.array_to_frame, frame_array)
                unprocessed.pts = frame.pts
                unprocessed.time_base = frame.time_base
                return unprocessed

            # An async frame function runs on the loop, a sync one in a thread
            if inspect.iscoroutinefunction(self.event_handler):
                result = await cast(Callable[..., Awaitable[Any]], self.event_handler)(
                    frame_array, *self.latest_args
                )
            else:
                result = await run_in_thread(
                    self.event_handler, frame_array, *self.latest_args
                )
            array, outputs = split_output(result)
            if isinstance(outputs, CloseStream):
                send_to_page(self.channel, create_message("end_stream", outputs.msg))
                self.stop()
                raise MediaStreamError
            if isinstance(outputs, AdditionalOutputs) and self.set_additional_outputs:
                self.set_additional_outputs(outputs)
            if self.mode == "send":
                # Nothing plays the output: only the AdditionalOutputs count
                return
            if array is SKIPPED_FRAME:
                # gr.skip(): the output stays as the function last made it
                array = frame_array if self.last_array is None else self.last_array
            elif array is None:
                # Only AdditionalOutputs (or nothing): the frame goes back as is
                array = frame_array
            else:
                self.last_array = array

            new_frame = await convert_in_thread(self.array_to_frame, array)
            new_frame.pts = frame.pts
            new_frame.time_base = frame.time_base
            return new_frame
        except MediaStreamError:
            # MediaStreamError is how a track tells its reader that it has ended
            raise
        except Exception as e:
            raise track_ended_by(e) from e

    async def next_timestamp(self) -> tuple[int, fractions.Fraction]:
        if self.readyState != "live":
            raise MediaStreamError

        if self._clock_start is None or self._clock_timestamp is None:
            self._clock_start = time.time()
            self._clock_timestamp = 0
        else:
            self._clock_timestamp += int(self.frame_ptime * VIDEO_CLOCK_RATE)
            wait = (
                self._clock_start
                + (self._clock_timestamp / VIDEO_CLOCK_RATE)
                - time.time()
            )
            if wait > 0:
                await asyncio.sleep(wait)
        return self._clock_timestamp, VIDEO_TIME_BASE


class HandlerVideoTrack(VideoCallback):
    """
    Video track of a handler class: of an audio-video connection, or of a
    video-only one with a `VideoStreamHandler`. Incoming frames go to the
    handler's `video_receive()`; outgoing frames come from `video_emit()`.
    """

    def __init__(
        self, *args: Any, inputs: StreamInputs | None = None, **kwargs: Any
    ) -> None:
        super().__init__(*args, **{**kwargs, "inputs": inputs})
        handler = cast(StreamHandlerBase, self.event_handler)
        if inputs is None:
            self.inputs = handler._inputs
        else:
            handler._use_inputs(inputs)

    @property
    def handler(self) -> VideoTrackHandler:
        return cast(VideoTrackHandler, self.event_handler)

    def set_channel(self, channel: DataChannel):
        super().set_channel(channel)
        # Without an audio track, nothing else gives the handler its channel
        self.handler.set_channel(channel)

    async def process_frames(self):
        # Frames that arrive while video_receive() runs wait in frame_queue,
        # and only the newest of them is passed on, as with skip_frames
        self.accept_input_task = _spawn(self.accept_input())
        while not self.thread_quit.is_set():
            try:
                # Also sets the context that get_current_context() reads
                await self.wait_for_channel()
                frame = self._newest(await self.frame_queue.get())
                if frame is _STOPPED:
                    raise MediaStreamError
                frame_array = await convert_in_thread(self.frame_to_array, frame)
                if self.thread_quit.is_set():
                    # Stopped while the frame was converted
                    break
                handler = self.handler
                if isinstance(
                    handler, AsyncAudioVideoStreamHandler | AsyncVideoStreamHandler
                ):
                    await handler.video_receive(frame_array)
                else:
                    await run_in_thread(handler.video_receive, frame_array)
            except (MediaStreamError, HandlerFailedError):
                self.stop()
            except Exception as e:
                handler_failed(e)
                self.stop()

    async def start_up(self):
        """Runs `start_up()` of a video-only handler; for audio-video, the audio track does."""
        handler = self.handler
        try:
            await self.wait_for_channel()
            if isinstance(handler, AsyncVideoStreamHandler):
                # Checked before the call: a plain def would run on the loop
                if not inspect.iscoroutinefunction(handler.start_up):
                    raise handler_failed(
                        TypeError(
                            "In AsyncVideoStreamHandler, start_up must be a "
                            "coroutine (async def)"
                        )
                    )
                await handler.start_up()
            elif isinstance(handler, VideoStreamHandler):
                await run_in_thread(handler.start_up)
            else:
                return
            # The time limit counts from here (see `first_step_done`)
            first_step_done()
        except (HandlerFailedError, MediaStreamError):
            self.stop()

    async def start(self):
        if not self.has_started:
            self.has_started = True
            if self.track is not None:
                self.process_task = _spawn(self.process_frames())
            self.start_up_task = _spawn(self.start_up())

    async def recv(self):
        await self.start()
        try:
            await self.wait_for_channel()
            handler = self.handler
            while True:
                if isinstance(
                    handler, AsyncAudioVideoStreamHandler | AsyncVideoStreamHandler
                ):
                    outputs = await handler.video_emit()
                else:
                    outputs = await run_in_thread(handler.video_emit)

                array, outputs = split_output(outputs)
                if (
                    isinstance(outputs, AdditionalOutputs)
                    and self.set_additional_outputs
                ):
                    self.set_additional_outputs(outputs)
                if isinstance(outputs, CloseStream):
                    send_to_page(
                        self.channel, create_message("end_stream", outputs.msg)
                    )
                    self.stop()
                    raise MediaStreamError
                if array is not None:
                    break
                # No frame yet (e.g. the model is still starting up): ask again
                # a frame later, while the page keeps showing the last one
                await asyncio.sleep(self.frame_ptime)
                if self.thread_quit.is_set():
                    raise MediaStreamError

            if isinstance(
                handler, AsyncAudioVideoStreamHandler | AsyncVideoStreamHandler
            ):
                # A copy, as an async handler may write into its array again
                # on the loop meanwhile
                array = np.array(array)
            new_frame = await convert_in_thread(self.array_to_frame, array)
            pts, time_base = await self.next_timestamp()
            new_frame.pts = pts
            new_frame.time_base = time_base
            return new_frame
        except MediaStreamError:
            raise
        except Exception as e:
            raise track_ended_by(e) from e


class AudioCallback(AudioStreamTrack):
    """
    Audio track for the "send" and "send-receive" modes: resamples incoming
    frames for the handler's `receive()` and streams what `emit()` produces
    back to the client.
    """

    kind = "audio"

    def __init__(
        self,
        track: MediaStreamTrack | None,
        event_handler: StreamHandlerBase,
        context: Context,
        channel: DataChannel | None = None,
        set_additional_outputs: Callable | None = None,
        inputs: StreamInputs | None = None,
        emits: bool = True,
    ) -> None:
        super().__init__()
        self.track = track
        # False for an audio and video handler that sends no audio back: its
        # emit() is not polled
        self.emits = emits
        self.event_handler = cast(StreamHandlerImpl, event_handler)
        if inputs is None:
            inputs = self.event_handler._inputs
        else:
            self.event_handler._use_inputs(inputs)
        self.inputs = inputs
        self.event_handler._clear_queue = self.clear_queue
        self.current_timestamp = 0
        self.queue: asyncio.Queue = asyncio.Queue()
        self.thread_quit = asyncio.Event()
        self._clock_start: float | None = None
        self.has_started = False
        self.last_timestamp = 0.0
        self.channel = channel
        self.set_additional_outputs = set_additional_outputs
        self.context = context
        self.handler_context = HandlerContext.capture()
        self._resampler = None

    def clear_queue(self):
        """Drops the audio not yet sent. A handler can call it from its own
        thread (e.g. ReplyOnPause when the user talks over the reply), while
        the queue belongs to the event loop: the clearing runs there."""
        loop = self.event_handler._loop
        try:
            on_loop = asyncio.get_running_loop() is loop
        except RuntimeError:
            on_loop = False
        if loop is None or on_loop:
            self._clear()
        else:
            loop.call_soon_threadsafe(self._clear)

    def _clear(self):
        # The end of the track stays: recv() stops on it
        stopped = False
        while True:
            try:
                stopped = self.queue.get_nowait() is _STOPPED or stopped
            except asyncio.QueueEmpty:
                break
        if stopped:
            self.queue.put_nowait(_STOPPED)
        self._clock_start = None

    def resample(self, frame: AudioFrame) -> Generator[AudioFrame, None, None]:
        """Converts `frame` to the handler's input layout and sample rate."""
        import av

        if self._resampler is None:
            handler = self.event_handler
            self._resampler = av.AudioResampler(
                format="s16",
                layout=handler.expected_layout,
                rate=handler.input_sample_rate,
                # As long as the incoming frame, at the handler's rate
                frame_size=frame.samples
                * handler.input_sample_rate
                // frame.sample_rate,
            )
        yield from self._resampler.resample(frame)

    async def wait_for_channel(self):
        current_context.set(self.context)
        await wait_unless_stopped(self.event_handler.channel_set, self.thread_quit)
        if current_channel.get() != self.event_handler.channel:
            current_channel.set(self.event_handler.channel)

    def set_channel(self, channel: DataChannel):
        self.channel = channel
        self.event_handler.set_channel(channel)

    def set_args(self, args: list[Any]):
        self.inputs.set(args)

    def event_handler_receive(self, frame: tuple[int, np.ndarray]) -> None:
        current_channel.set(self.event_handler.channel)
        return cast(Callable, self.event_handler.receive)(frame)

    def event_handler_emit(self) -> AudioEmitType:
        current_channel.set(self.event_handler.channel)
        current_context.set(self.context)
        self.handler_context.apply()
        return cast(Callable, self.event_handler.emit)()

    async def _start_up(self, start_up: Awaitable[Any]) -> None:
        """Awaits the handler's start_up(), from which its time limit counts
        (see `first_step_done`), unless it starts it itself."""
        await start_up
        if not getattr(self.event_handler, "starts_its_time_limit", False):
            first_step_done()

    async def process_input_frames(self) -> None:
        while not self.thread_quit.is_set():
            try:
                track = cast(MediaStreamTrack, self.track)
                frame = cast(AudioFrame, await track.recv())
                for resampled in self.resample(frame):
                    numpy_array = audio_frame_to_array(resampled)
                    if isinstance(self.event_handler, AsyncHandler):
                        await self.event_handler.receive(
                            (resampled.sample_rate, numpy_array)
                        )
                    else:
                        await run_in_thread(
                            self.event_handler_receive,
                            (resampled.sample_rate, numpy_array),
                        )
            except HandlerFailedError:
                self.stop()
                break
            except MediaStreamError:
                logger.debug("MediaStreamError in process_input_frames")
                break
            except Exception as e:
                handler_failed(e)
                self.stop()
                break

    async def start(self):
        if not self.has_started:
            await self.wait_for_channel()
            if isinstance(self.event_handler, AsyncHandler):
                callable = self.event_handler.emit
                if not inspect.iscoroutinefunction(self.event_handler.start_up):
                    raise handler_failed(
                        TypeError(
                            "In AsyncStreamHandler, start_up must be a coroutine "
                            "(async def)"
                        )
                    )
                start_up = self.event_handler.start_up()
            else:
                callable = functools.partial(run_in_thread, self.event_handler_emit)
                start_up = run_in_thread(self.event_handler.start_up)
            if self.track is not None:
                self.process_input_task = _spawn(self.process_input_frames())
            self.start_up_task = _spawn(self._start_up(start_up))
            if self.emits:
                self.decode_task = _spawn(
                    player_worker_decode(
                        callable,
                        self.queue,
                        self.thread_quit,
                        self.set_additional_outputs,
                        self.event_handler.output_sample_rate,
                        self.event_handler.output_frame_size,
                    )
                )
            self.has_started = True

    async def recv(self):
        try:
            if self.readyState != "live":
                raise MediaStreamError

            await self.wait_for_channel()
            await self.start()

            frame = await self.queue.get()
            if frame is _STOPPED:
                raise MediaStreamError
            if isinstance(frame, CloseStream):
                send_to_page(self.channel, create_message("end_stream", frame.msg))
                self.stop()
                raise MediaStreamError

            data_time = frame.time

            if time.time() - self.last_timestamp > 10 * (
                self.event_handler.output_frame_size
                / self.event_handler.output_sample_rate
            ):
                self._clock_start = None

            if self._clock_start is None:
                self._clock_start = time.time() - data_time
            else:
                wait = self._clock_start + data_time - time.time()
                await asyncio.sleep(wait)
            self.last_timestamp = time.time()
            return frame
        except MediaStreamError:
            raise
        except Exception as e:
            raise track_ended_by(e) from e

    def stop(self):
        logger.debug("audio callback stop")
        self.thread_quit.set()
        self.queue.put_nowait(_STOPPED)
        super().stop()


class HandlerGenerator:
    """
    The generator of a receive-mode handler, which its track advances in
    worker threads. Closing it when the stream ends runs its own clean-up (a
    finally block, a with statement) then, rather than whenever it is
    collected.
    """

    def __init__(self) -> None:
        self.generator: Generator[Any, Any, Any] | None = None
        self.closed = False
        # Held while the generator runs, which closing it has to wait for
        self.lock = threading.Lock()

    def next(
        self, start: Callable[[], Any], latest: Callable[[], Any] | None = None
    ) -> Any:
        """The generator's next item. It is created with `start()`; after its
        first item it is sent `latest()` (the stream's current inputs), which
        a generator that does not read what it is sent just ignores."""
        # StopIteration cannot cross into the awaiting task, so the end of the
        # generator is reported with a sentinel instead
        with self.lock:
            if self.closed:
                return GENERATOR_DONE
            started = self.generator is not None
            if not started:
                self.generator = start()
            if self.generator is None:
                return GENERATOR_DONE
            if not isinstance(self.generator, Iterator):
                raise TypeError(
                    "A stream that only sends media to the page takes a "
                    "generator function that yields it, but the function "
                    f"returned a {type(self.generator).__name__}."
                )
            try:
                if (
                    started
                    and latest is not None
                    and isinstance(self.generator, Generator)
                ):
                    return self.generator.send(latest())
                return next(self.generator)
            except StopIteration:
                return GENERATOR_DONE

    def close(self) -> None:
        self.closed = True
        with self.lock:
            if self.generator is None:
                return
            try:
                self.generator.close()
            except Exception:
                logger.exception("Stream handler clean-up failed")


class ServerToClientVideo(VideoStreamTrack):
    """Video track for the "receive" mode: frames come from a generator handler."""

    kind = "video"

    def __init__(
        self,
        event_handler: Callable,
        context: Context,
        channel: DataChannel | None = None,
        set_additional_outputs: Callable | None = None,
        fps: float = 30,
        inputs: StreamInputs | None = None,
    ) -> None:
        super().__init__()
        self.event_handler = event_handler
        self.inputs = inputs if inputs is not None else StreamInputs()
        self.generator = HandlerGenerator()
        self.channel = channel
        self.set_additional_outputs = set_additional_outputs
        self.fps = fps
        self.frame_ptime = 1.0 / fps
        self.context = context
        self._clock_start: float | None = None
        self._clock_timestamp: int | None = None

    def array_to_frame(self, array: Any) -> VideoFrame:
        return rgb_frame(array)

    def set_channel(self, channel: DataChannel):
        self.channel = channel

    @property
    def latest_args(self) -> list[Any]:
        return self.inputs.latest

    @latest_args.setter
    def latest_args(self, values: list[Any]) -> None:
        self.inputs.values = list(values)

    @property
    def args_set(self) -> asyncio.Event:
        return self.inputs.arrived

    def set_args(self, args: list[Any]):
        self.inputs.set(args)

    async def next_timestamp(self) -> tuple[int, fractions.Fraction]:
        if self.readyState != "live":
            raise MediaStreamError

        if self._clock_start is None or self._clock_timestamp is None:
            self._clock_start = time.time()
            self._clock_timestamp = 0
        else:
            self._clock_timestamp += int(self.frame_ptime * VIDEO_CLOCK_RATE)
            wait = (
                self._clock_start
                + (self._clock_timestamp / VIDEO_CLOCK_RATE)
                - time.time()
            )
            if wait > 0:
                await asyncio.sleep(wait)
        return self._clock_timestamp, VIDEO_TIME_BASE

    def _next_item(self) -> Any:
        return self.generator.next(
            lambda: self.event_handler(*self.latest_args),
            lambda: list(self.latest_args),
        )

    async def close_generator(self) -> None:
        current_channel.set(self.channel)
        current_context.set(self.context)
        await run_in_thread(self.generator.close)

    async def recv(self):
        try:
            await self.args_set.wait()
            pts, time_base = await self.next_timestamp()
            current_channel.set(self.channel)
            current_context.set(self.context)
            while True:
                item = await run_in_thread(self._next_item)
                if item is GENERATOR_DONE:
                    self.stop()
                    raise MediaStreamError
                next_array, outputs = split_output(item)
                if isinstance(outputs, CloseStream):
                    send_to_page(
                        self.channel, create_message("end_stream", outputs.msg)
                    )
                    self.stop()
                    raise MediaStreamError
                if (
                    isinstance(outputs, AdditionalOutputs)
                    and self.set_additional_outputs
                ):
                    self.set_additional_outputs(outputs)
                # A yield without a frame (None, or AdditionalOutputs alone)
                # leaves this frame to the next one
                if next_array is not None:
                    break
                await asyncio.sleep(EMPTY_EMIT_WAIT)

            next_frame = await convert_in_thread(self.array_to_frame, next_array)
            next_frame.pts = pts
            next_frame.time_base = time_base
            return next_frame
        except MediaStreamError:
            raise
        except Exception as e:
            raise track_ended_by(e) from e


class ServerToClientAudio(AudioStreamTrack):
    """Audio track for the "receive" mode: frames come from a generator handler."""

    kind = "audio"

    def __init__(
        self,
        event_handler: Callable,
        context: Context,
        channel: DataChannel | None = None,
        set_additional_outputs: Callable | None = None,
        inputs: StreamInputs | None = None,
    ) -> None:
        self.generator = HandlerGenerator()
        self.event_handler = event_handler
        self.current_timestamp = 0
        self.inputs = inputs if inputs is not None else StreamInputs()
        # The generator waits for playback instead of running far ahead of it
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=RECEIVE_AUDIO_BUFFER)
        self.thread_quit = asyncio.Event()
        self.channel = channel
        self.set_additional_outputs = set_additional_outputs
        self.has_started = False
        self._clock_start: float | None = None
        self._last_sent = 0.0
        self.context = context
        self.handler_context = HandlerContext.capture()
        super().__init__()

    def clear_queue(self):
        while not self.queue.empty():
            self.queue.get_nowait()
        self._clock_start = None

    def set_channel(self, channel: DataChannel):
        self.channel = channel

    @property
    def latest_args(self) -> list[Any]:
        return self.inputs.latest

    @latest_args.setter
    def latest_args(self, values: list[Any]) -> None:
        self.inputs.values = list(values)

    @property
    def args_set(self) -> asyncio.Event:
        return self.inputs.arrived

    def set_args(self, args: list[Any]):
        self.inputs.set(args)

    async def next_in_thread(self) -> Any:
        # The inputs are awaited here rather than in the thread: a wait that
        # never ends (the client left before sending them) then holds no
        # thread, and the decoder cancels it when the stream stops
        await self.args_set.wait()
        return await run_in_thread(self.next)

    def next(self) -> Any:
        current_context.set(self.context)
        self.handler_context.apply()
        current_channel.set(self.channel)
        return self.generator.next(
            lambda: self.event_handler(*self.latest_args),
            lambda: list(self.latest_args),
        )

    async def close_generator(self) -> None:
        current_context.set(self.context)
        self.handler_context.apply()
        current_channel.set(self.channel)
        await run_in_thread(self.generator.close)

    async def start(self):
        if not self.has_started:
            self.decode_task = _spawn(
                player_worker_decode(
                    self.next_in_thread,
                    self.queue,
                    self.thread_quit,
                    self.set_additional_outputs,
                )
            )
            self.has_started = True

    async def recv(self):
        try:
            if self.readyState != "live":
                raise MediaStreamError

            await self.start()
            data = await self.queue.get()
            if isinstance(data, CloseStream):
                send_to_page(self.channel, create_message("end_stream", data.msg))
                self.stop()
                raise MediaStreamError
            if data is None or data is _STOPPED:
                self.stop()
                raise MediaStreamError

            data_time = data.time

            if data_time is not None:
                # After a pause of the generator, the clock starts again rather
                # than sending what comes next at once to catch up with it
                if time.time() - self._last_sent > 10 * data.samples / data.sample_rate:
                    self._clock_start = None
                if self._clock_start is None:
                    self._clock_start = time.time() - data_time
                else:
                    wait = self._clock_start + data_time - time.time()
                    await asyncio.sleep(wait)
                self._last_sent = time.time()

            return data
        except MediaStreamError:
            raise
        except Exception as e:
            raise track_ended_by(e) from e

    def stop(self):
        logger.debug("audio-to-client stop callback")
        self.thread_quit.set()
        # The queue is bounded; what it holds will not be played anyway
        self.clear_queue()
        self.queue.put_nowait(_STOPPED)
        super().stop()


Track = (
    VideoCallback
    | HandlerVideoTrack
    | AudioCallback
    | ServerToClientAudio
    | ServerToClientVideo
)
