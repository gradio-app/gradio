"""Helpers for stream functions and handler classes that do not depend on how
the media travels: return values, messages to the page, the running stream's
context and audio conversions.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import logging
import threading
import warnings
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

import numpy as np
from gradio_client.documentation import document
from numpy.typing import NDArray

logger = logging.getLogger(__name__)


class AdditionalOutputs:
    """
    The values of a stream's outputs besides the media, which
    `gradio.webrtc.transport.transport_event` builds from the function's one
    value per output. Internal: stream functions return one value per output.
    """

    def __init__(self, *args: Any) -> None:
        self.args = args


@document()
class CloseStream:
    """
    Return or yield it from a stream's function, or from a handler's `emit()` or `video_emit()`, in place of the outputs to end a stream with `transport="webrtc"`. The message is shown to the user as a warning.
    """

    def __init__(self, msg: str = "Stream closed") -> None:
        """
        Parameters:
            msg: the message shown to the user; an empty string ends the stream without one.
        """
        self.msg = msg


class DataChannel(Protocol):
    def send(self, message: str) -> None: ...


def send_to_page(channel: DataChannel | None, message: str) -> None:
    """
    Sends a message to the page over the stream's channel, unless the channel
    is not open: the page may have closed the stream first, which is no error.
    """
    if channel is None:
        return
    try:
        channel.send(message)
    except Exception:
        logger.debug("Could not send %s", message, exc_info=True)


MessageType = Literal["send_input", "end_stream"]


def create_message(type: MessageType, data: list[Any] | str) -> str:
    return json.dumps({"type": type, "data": data})


@dataclass
class Context:
    stream_id: str
    # Starts the stream's time limit (see `first_step_done`)
    on_first_step: Callable[[], None] | None = None


class StreamInputs:
    """
    The latest values of the extra inputs of a stream, which all its tracks
    and its handler read. `values` is None until they first arrive.
    """

    def __init__(self) -> None:
        self.values: list[Any] | None = None
        self.arrived = asyncio.Event()

    @property
    def latest(self) -> list[Any]:
        return self.values if self.values is not None else []

    def set(self, values: list[Any]) -> None:
        self.values = list(values)
        self.arrived.set()


def first_step_done() -> None:
    """Tells the running stream that its first step is done (a first call or
    output, or a handler's start_up()): its time limit counts from then, not
    while it got ready, e.g. waiting for a GPU."""
    context = current_context.get()
    if context is not None and context.on_first_step is not None:
        context.on_first_step()


current_context: ContextVar[Context | None] = ContextVar(
    "current_context", default=None
)


class StreamCalls:
    """
    The calls of one stream's function or handler that run in threads of
    their own. Closing the stream's connection stops none of them, so the
    next stream of a concurrency group with a limit of 1 waits for them, as
    it waits for a handler's shutdown(): two calls of the function then do
    not overlap.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = 0

    def track(self, fn: Callable) -> Callable:
        """`fn`, counted from now until it returns in its thread."""
        with self._lock:
            self._running += 1

        def run(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            finally:
                with self._lock:
                    self._running -= 1

        return run

    async def wait(self, timeout: float) -> None:
        """Returns once no call runs, or after `timeout` seconds."""
        deadline = asyncio.get_running_loop().time() + timeout
        while self._running and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)


# Set where a stream's handler starts, so that its calls in threads are counted
current_calls: ContextVar[StreamCalls | None] = ContextVar(
    "current_calls", default=None
)


def counted(fn: Callable) -> Callable:
    """`fn`, counted among the running stream's calls (see `StreamCalls`)."""
    calls = current_calls.get()
    return fn if calls is None else calls.track(fn)


@document()
def get_current_context() -> Context:
    """
    Returns the context of the stream whose function or handler is currently running, which holds the stream's id (`stream_id`), e.g. to keep per-stream state in a dict. Raises a RuntimeError outside a stream.
    """
    if not (ctx := current_context.get()):
        raise RuntimeError("No stream is active in this context.")
    return ctx


_SCALED_INTEGER_TYPES = (np.int32, np.uint16, np.uint8, np.int8)


def _scaled_integer_to_int16(audio: np.ndarray) -> NDArray[np.int16]:
    from gradio.processing_utils import convert_to_16_bit_audio

    with warnings.catch_warnings():
        # Accepted as is in a stream, not worth a warning per chunk
        warnings.simplefilter("ignore")
        return convert_to_16_bit_audio(audio)


@document()
def audio_to_float32(
    audio: NDArray[np.integer | np.floating],
) -> NDArray[np.float32]:
    """
    Converts an int16 audio array to float32 in the range [-1.0, 1.0). A float
    array (in [-1.0, 1.0]) is returned as float32. int32, uint16, uint8 and
    int8 arrays are first scaled to int16 as `gr.Audio` does.
    Parameters:
        audio: the audio array, e.g. the array of a `(sample_rate, array)` frame that a handler's `receive()` gets.
    """
    if audio.dtype == np.int16:
        return audio.astype(np.float32) / 32768.0
    if np.issubdtype(audio.dtype, np.floating):
        return audio.astype(np.float32, copy=False)
    if audio.dtype in _SCALED_INTEGER_TYPES:
        return _scaled_integer_to_int16(audio).astype(np.float32) / 32768.0
    raise TypeError(f"Unsupported audio data type: {audio.dtype}")


@document()
def audio_to_int16(
    audio: NDArray[np.integer | np.floating],
) -> NDArray[np.int16]:
    """
    Converts a float audio array in the range [-1.0, 1.0] to int16. Unlike
    `gr.Audio`, a float array is not scaled to its own peak, which would give
    every chunk of a stream the same loudness. An int16 array is returned
    unchanged, and int32, uint16, uint8 and int8 arrays are scaled as
    `gr.Audio` does.
    Parameters:
        audio: the audio array to convert.
    """
    if audio.dtype == np.int16:
        return cast(NDArray[np.int16], audio)
    if np.issubdtype(audio.dtype, np.floating):
        # Values just past full scale would otherwise wrap around to the
        # opposite sign, and NaN has no int16 value
        clipped = np.clip(np.nan_to_num(audio.astype(np.float32)), -1.0, 1.0)
        return np.multiply(clipped, 32767.0).astype(np.int16)
    if audio.dtype in _SCALED_INTEGER_TYPES:
        return _scaled_integer_to_int16(audio)
    raise TypeError(f"Unsupported audio data type: {audio.dtype}")


@document()
async def wait_for_item(queue: asyncio.Queue, timeout: float = 0.1) -> Any:
    """
    Waits for an item from an asyncio.Queue and returns None when the timeout
    is reached, so that an async handler's `emit()` does not wait for long
    when nothing is ready: `return await wait_for_item(self.queue)`.
    Parameters:
        queue: the queue the handler puts its outgoing values in.
        timeout: how many seconds to wait before returning None.
    """
    try:
        return await asyncio.wait_for(queue.get(), timeout=timeout)
    except TimeoutError:
        return None


def bind_special_args(fn: Callable, request: Any, token: Any = None) -> Callable:
    """
    Returns `fn` with its special parameters (`gr.Request`, `gr.OAuthProfile`,
    `gr.OAuthToken`) filled in for one stream, as for an event listener;
    the stream passes the other arguments. The values are computed on the
    first call, inside the handler, so that e.g. a missing sign-in is reported
    like any other handler error. `token` is a `gr.OAuthToken` an API client
    sent, for when the request has no signed-in session. A `gr.Progress` gets a
    tracker of its own on each call, as an event's does.
    """
    from gradio.helpers import Progress, create_tracker, special_args

    # The call special_args makes of the stream's arguments, by their number:
    # for each slot, the index of the argument that goes there, or the value
    # filled in (which may take an argument's place, as a gr.Header does), and
    # where gr.Progress goes
    layouts: dict[int, tuple[list[tuple[int | None, Any]], int | None]] = {}

    def prepared(args: tuple) -> tuple[Callable, list]:
        if len(args) not in layouts:
            marks = [object() for _ in args]
            index = {id(mark): i for i, mark in enumerate(marks)}
            filled, progress_index, *_ = special_args(
                fn, list(marks), request, token=token
            )
            layouts[len(args)] = (
                [(index.get(id(value)), value) for value in filled],
                progress_index,
            )
        layout, progress_index = layouts[len(args)]
        call = [value if i is None else args[i] for i, value in layout]
        # With fewer arguments than parameters before it, gr.Progress may not
        # be where special_args says; then the call stays as special_args made it
        if progress_index is None or not isinstance(call[progress_index], Progress):
            return fn, call
        call[progress_index], target = create_tracker(
            fn, call[progress_index].track_tqdm
        )
        return target, call

    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def async_bound(*args):
            target, call = prepared(args)
            return await target(*call)

        return async_bound

    @functools.wraps(fn)
    def bound(*args):
        target, call = prepared(args)
        return target(*call)

    return bound
