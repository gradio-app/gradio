from __future__ import annotations

import asyncio
import functools
import hashlib
import hmac
import importlib.resources
import json
import logging
import math
import mimetypes
import os
import pickle
import re
import secrets
import shutil
import tempfile
import threading
import traceback
import unicodedata
import uuid
import warnings
from collections import defaultdict, deque
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass as python_dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, _TemporaryFileWrapper
from typing import (
    TYPE_CHECKING,
    Any,
    BinaryIO,
    Optional,
    Union,
    cast,
)
from urllib.parse import quote, urlparse

import anyio
import fastapi
import gradio_client.utils as client_utils
import httpx
import safehttpx
from gradio_client.documentation import document
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.background import BackgroundTask
from starlette.datastructures import (
    FormData,
    Headers,
    MutableHeaders,
    State,
    UploadFile,
)
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException, MultipartPart
from starlette.requests import Request as StarletteRequest
from starlette.responses import (
    FileResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from gradio import history, processing_utils, utils
from gradio.data_classes import (
    BlocksConfigDict,
    DeveloperPath,
    MediaStreamChunk,
    PredictBody,
    PredictBodyInternal,
    UserProvidedPath,
)
from gradio.exceptions import Error, InvalidPathError
from gradio.state_holder import SessionState
from gradio.utils import get_package_version

if TYPE_CHECKING:
    from gradio.blocks import Block, BlockFunction, Blocks, BlocksConfig
    from gradio.helpers import EventData
    from gradio.oauth import OAuthToken
    from gradio.routes import App


config_lock = threading.Lock()
API_PREFIX = "/gradio_api"


mimetypes.init()

logger = logging.getLogger(__name__)


class Obj:
    """
    Using a class to convert dictionaries into objects. Used by the `Request` class.
    Credit: https://www.geeksforgeeks.org/convert-nested-python-dictionary-to-object/
    """

    def __init__(self, dict_):
        self.__dict__.update(dict_)
        for key, value in dict_.items():
            if isinstance(value, (dict, list)):
                value = Obj(value)
            setattr(self, key, value)

    def __getitem__(self, item):
        return self.__dict__[item]

    def __setitem__(self, item, value):
        self.__dict__[item] = value

    def __iter__(self):
        for key, value in self.__dict__.items():
            if isinstance(value, Obj):
                yield (key, dict(value))
            else:
                yield (key, value)

    def __contains__(self, item) -> bool:
        if item in self.__dict__:
            return True
        for value in self.__dict__.values():
            if isinstance(value, Obj) and item in value:
                return True
        return False

    def get(self, item, default=None):
        if item in self:
            return self.__dict__[item]
        return default

    def keys(self):
        return self.__dict__.keys()

    def values(self):
        return self.__dict__.values()

    def items(self):
        return self.__dict__.items()

    def __str__(self) -> str:
        return str(self.__dict__)

    def __repr__(self) -> str:
        return str(self.__dict__)

    def pop(self, item, default=None):
        if item in self:
            return self.__dict__.pop(item)
        return default


@document()
class Request:
    """
    A Gradio request object that can be used to access the request headers, cookies,
    query parameters and other information about the request from within the prediction
    function. The class is a thin wrapper around the fastapi.Request class. Attributes
    of this class include: `headers`, `client`, `query_params`, `session_hash`, and `path_params`. If
    auth is enabled, the `username` attribute can be used to get the logged in user. In some environments,
    the dict-like attributes (e.g. `requests.headers`, `requests.query_params`) of this class are automatically
    converted to dictionaries, so we recommend converting them to dictionaries before accessing
    attributes for consistent behavior in different environments.
    Example:
        import gradio as gr
        def echo(text, request: gr.Request):
            if request:
                print("Request headers dictionary:", dict(request.headers))
                print("Query parameters:", dict(request.query_params))
                print("IP address:", request.client.host)
                print("Gradio session hash:", request.session_hash)
            return text
        io = gr.Interface(echo, "textbox", "textbox").launch()
    Demos: request_ip_headers
    """

    def __init__(
        self,
        request: fastapi.Request | None = None,
        username: str | None = None,
        session_hash: str | None = None,
        **kwargs,
    ):
        """
        Can be instantiated with either a fastapi.Request or by manually passing in
        attributes (needed for queueing).
        Parameters:
            request: A fastapi.Request
            username: The username of the logged in user (if auth is enabled)
            session_hash: The session hash of the current session. It is unique for each page load.
        """

        self.request = request
        self.username = username
        self.session_hash: str | None = session_hash
        self.kwargs: dict[str, Any] = kwargs

    def dict_to_obj(self, d):
        if isinstance(d, dict):
            return json.loads(json.dumps(d), object_hook=Obj)
        else:
            return d

    def __getattr__(self, name: str):
        if self.request:
            return self.dict_to_obj(getattr(self.request, name))
        else:
            try:
                obj = self.kwargs[name]
            except KeyError as ke:
                raise AttributeError(
                    f"'Request' object has no attribute '{name}'"
                ) from ke
            return self.dict_to_obj(obj)

    def __getstate__(self) -> dict[str, Any]:
        self.kwargs.update(
            {
                "headers": dict(getattr(self, "headers", {})),
                "query_params": dict(getattr(self, "query_params", {})),
                "cookies": dict(getattr(self, "cookies", {})),
                "path_params": dict(getattr(self, "path_params", {})),
                "client": {
                    "host": getattr(self, "client", {}) and self.client.host,
                    "port": getattr(self, "client", {}) and self.client.port,
                },
                "url": getattr(self, "url", ""),
            }
        )
        state_obj = getattr(self, "state", None)
        if state_obj is not None:
            request_state = dict(getattr(state_obj, "_state", {}))
            if request_state:
                try:
                    pickle.dumps(request_state)
                    self.kwargs["request_state"] = request_state
                except pickle.PicklingError:
                    pass
        self.request = None
        return self.__dict__

    def __setstate__(self, state: dict[str, Any]):
        request_state = state.pop("request_state", None)
        self.__dict__ = state
        if request_state is not None:
            self.state = State(request_state)


@document()
class Header(str):
    """A string that represents a header value in an incoming HTTP request to the Gradio app.

    When you type a function argument of type `Header`, Gradio will automatically extract that header from the request and pass it to the function.
    Note that it's common for header values to use hyphens, e.g. `x-forwarded-host`, and these will automatically be converted to underscores.
    So make sure you use underscores in your function arguments.

    Example:
        import gradio as gr

        def make_api_request_on_behalf_of_user(prompt: str, x_api_token: gr.Header):
            return "Hello from the API" if not x_api_token else "Hello from the API with token!"

        demo = gr.Interface(
            make_api_request_on_behalf_of_user,
            [
                gr.Textbox(label="Prompt"),
            ],
            gr.Textbox(label="Response"),
        )

        demo.launch(mcp_server=True)
    """


class FnIndexInferError(Exception):
    pass


def get_fn(blocks: Blocks, api_name: str | None, body: PredictBody) -> BlockFunction:
    if body.session_hash:
        session_state = blocks.state_holder[body.session_hash]
        fns = session_state.blocks_config.fns
    else:
        fns = blocks.fns

    if body.fn_index is None:
        if api_name is not None:
            for fn in fns.values():
                if fn.api_name == api_name:
                    return fn
        raise FnIndexInferError(
            f"Could not infer function index for API name: {api_name}"
        )
    else:
        return fns[body.fn_index]


def compile_gr_request(
    body: PredictBodyInternal,
    fn: BlockFunction,
    username: str | None,
    request: fastapi.Request | None,
):
    # If this fn_index cancels jobs, then the only input we need is the
    # current session hash
    if fn.cancels:
        body.data = [body.session_hash]
    if body.request:
        if body.batched:
            gr_request = [
                Request(
                    username=username,
                    request=body.request,
                    session_hash=body.session_hash,
                )
            ]
        else:
            gr_request = Request(
                username=username, request=body.request, session_hash=body.session_hash
            )
    else:
        if request is None:
            raise ValueError("request must be provided if body.request is None")
        gr_request = Request(
            username=username, request=request, session_hash=body.session_hash
        )

    return gr_request


def restore_session_state(app: App, body: PredictBodyInternal):
    event_id = body.event_id
    session_hash = getattr(body, "session_hash", None)
    if session_hash is not None:
        session_state = app.state_holder[session_hash]
        # The should_reset set keeps track of the fn_indices
        # that have been cancelled. When a job is cancelled,
        # the /reset route will mark the jobs as having been reset.
        # That way if the cancel job finishes BEFORE the job being cancelled
        # the job being cancelled will not overwrite the state of the iterator.
        if event_id is None:
            iterator = None
        elif event_id in app.iterators_to_reset:
            iterator = None
            app.iterators_to_reset.remove(event_id)
        else:
            iterator = app.iterators.get(event_id)
    else:
        session_state = SessionState(app.get_blocks())
        iterator = None

    return session_state, iterator


def prepare_event_data(
    blocks_config: BlocksConfig,
    body: PredictBodyInternal,
) -> EventData:
    from gradio.helpers import EventData

    target = body.trigger_id
    event_data = EventData(
        blocks_config.blocks.get(target) if target else None,
        body.event_data,
    )
    # Set parent to None to avoid pickle issues in ZeroGPU
    # See https://github.com/gradio-app/gradio/issues/11551
    if hasattr(event_data.target, "parent"):
        event_data.target.parent = None  # type: ignore
    return event_data


def oauth_token_from_body(body: PredictBodyInternal) -> Optional[OAuthToken]:
    """Wrap a caller-supplied token so it can be injected as a gr.OAuthToken.

    Scope and expiry are empty because the request carries neither.
    """
    from gradio.oauth import OAuthToken as _OAuthToken

    token = getattr(body, "oauth_token", None)
    if not token or not isinstance(token, str):
        return None
    return _OAuthToken(token=token, scope="", expires_at=0)


async def call_process_api(
    app: App,
    body: PredictBodyInternal,
    gr_request: Union[Request, list[Request]],
    fn: BlockFunction,
    root_path: str,
    record_history: bool = True,
):
    session_state, iterator = restore_session_state(app=app, body=body)

    event_data = prepare_event_data(session_state.blocks_config, body)
    event_id = body.event_id

    session_hash = getattr(body, "session_hash", None)
    inputs = body.data

    batch_in_single_out = not body.batched and fn.batch
    if batch_in_single_out:
        inputs = [inputs]

    submitted_inputs = body.data
    started_at = history.now_utc_iso()

    try:
        from gradio.profiling import trace_phase

        with utils.MatplotlibBackendMananger():
            async with trace_phase("total"):
                output = await app.get_blocks().process_api(
                    block_fn=fn,
                    inputs=inputs,
                    request=gr_request,
                    state=session_state,
                    iterator=iterator,
                    session_hash=session_hash,
                    event_id=event_id,
                    event_data=event_data,
                    in_event_listener=True,
                    simple_format=body.simple_format,
                    root_path=root_path,
                    oauth_token=oauth_token_from_body(body),
                )
        iterator = output.pop("iterator", None)
        if event_id is not None:
            app.iterators[event_id] = iterator  # type: ignore
        elif iterator is not None:
            # Only the queue continues a generator, and it always carries an
            # event id, so nobody will come back for this run: its streams are
            # completed here, or they hold an encoder for the session's lifetime
            # with the tail of the only chunk it will ever get still inside.
            await app.get_blocks()._finish_run_streams(session_hash, iterator)
        if isinstance(output, Error):
            raise output
    except BaseException:
        iterator = app.iterators.get(event_id) if event_id is not None else None
        app.get_blocks()._drop_run_streams(session_hash, iterator)
        raise

    if batch_in_single_out:
        output["data"] = output["data"][0]

    record_run_history(
        app,
        fn=fn,
        gr_request=gr_request,
        inputs=submitted_inputs,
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


def _is_automatic_run(
    fns: dict[int, BlockFunction], fn: BlockFunction, trigger_id: int | None
) -> bool:
    """Whether a Timer tick or a page load started this call; must match
    `is_automatic_run` in `client/js/src/utils/run_history.ts`."""
    if trigger_id is None:
        return False
    original = fn
    for _ in range(100):
        if original.trigger_after is None or original.trigger_after not in fns:
            break
        original = fns[original.trigger_after]
    events = [event for block_id, event in original.targets if block_id == trigger_id]
    return bool(events) and all(event in ("tick", "load") for event in events)


def _blank_passwords(
    blocks: Sequence, session_blocks: dict[int, Block], values: Any
) -> Any:
    if not isinstance(values, list):
        return values
    # The session holds each component as updated by earlier runs and this one,
    # so a textbox switched to password at runtime is caught too.
    blocks = [session_blocks.get(block._id, block) for block in blocks]
    return [
        None
        if i < len(blocks)
        and blocks[i].get_block_name() == "textbox"
        and getattr(blocks[i], "type", None) == "password"
        else value
        for i, value in enumerate(values)
    ]


def _split_batched_run(
    gr_request: Union[Request, list[Request]],
    inputs: list[Any],
    outputs: list[Any] | None,
    *,
    has_outputs: bool,
) -> list[tuple[Request, list[Any], list[Any]]]:
    """Split a batched call into one run per sample, with the request that sent it.

    The queue passes one request per event; a direct batched call has a single
    caller for every sample. Any other mismatch returns no runs, rather than
    filing a sample under someone else's request.
    """
    requests = gr_request if isinstance(gr_request, list) else [gr_request]
    samples = [list(sample) for sample in zip(*inputs, strict=False)]
    if has_outputs:
        results = [list(result) for result in zip(*(outputs or []), strict=False)]
    else:
        results = [[] for _ in samples]
    if len(requests) == 1:
        requests = requests * len(samples)
    if not len(requests) == len(samples) == len(results):
        logger.warning(
            "history: %d requests for %d samples and %d results, not recording",
            len(requests),
            len(samples),
            len(results),
        )
        return []
    return list(zip(requests, samples, results, strict=True))


def record_run_history(
    app: App,
    *,
    fn: BlockFunction,
    gr_request: Union[Request, list[Request]],
    inputs: Any,
    outputs: Any,
    started_at: str,
    fns: dict[int, BlockFunction],
    blocks: dict[int, Block],
    trigger_id: int | None,
    is_final: bool = True,
    batched: bool = False,
    batch_trigger_ids: list[int | None] | None = None,
) -> None:
    """Hand a finished run to the recorder; records only public endpoints."""
    if not is_final or fn.is_cancel_function or fn.api_visibility != "public":
        return
    try:
        if batched:
            runs = _split_batched_run(
                gr_request, inputs, outputs, has_outputs=bool(fn.outputs)
            )
            # The queue builds both lists from the same events, and a split
            # either keeps every event or returns no runs.
            trigger_ids = batch_trigger_ids or [trigger_id] * len(runs)
        elif fn.batch and isinstance(gr_request, list):
            # A streaming batch loses body.batched after its first chunk, so
            # the zipped batch arrives here as if it were one sample.
            logger.debug("history: batch ran unbatched, not recording")
            runs = []
            trigger_ids = []
        else:
            runs = [(gr_request, inputs, outputs)]
            trigger_ids = [trigger_id]
        for (run_request, run_inputs, run_outputs), run_trigger_id in zip(
            runs, trigger_ids, strict=False
        ):
            if _is_automatic_run(fns, fn, run_trigger_id):
                continue
            history.schedule_record_run(
                app,
                request=run_request,
                inputs=_blank_passwords(fn.inputs, blocks, run_inputs),
                outputs=_blank_passwords(fn.outputs, blocks, run_outputs),
                api_name=fn.api_name,
                fn_index=fn._id,
                started_at=started_at,
            )
    except Exception:
        logger.debug("history: scheduling failed", exc_info=True)


def get_first_header_value(request: fastapi.Request, header_name: str):
    header_value = request.headers.get(header_name)
    if header_value:
        return header_value.split(",")[0].strip()
    return None


def get_request_origin(request: fastapi.Request, route_path: str) -> httpx.URL:
    """
    Examines the request headers to determine the origin of the request.
    If the request includes the x-forwarded-host header, it is used directly to determine the origin.
    Otherwise, the request url is used and the route path is stripped off.

    The returned URL is a httpx.URL object without a trailing slash, e.g. "https://example.com"
    """

    x_forwarded_host = get_first_header_value(request, "x-forwarded-host")
    x_gradio_server = get_first_header_value(request, "x-gradio-server")
    root_url = (
        f"http://{x_forwarded_host}"
        if x_forwarded_host
        else str(x_gradio_server or request.url)
    )
    root_url = httpx.URL(root_url)
    root_url = root_url.copy_with(query=None)
    root_url = str(root_url).rstrip("/")

    if get_first_header_value(request, "x-forwarded-proto") == "https":
        root_url = root_url.replace("http://", "https://")

    route_path = route_path.rstrip("/")

    if len(route_path) > 0 and not x_forwarded_host and root_url.endswith(route_path):
        root_url = root_url[: -len(route_path)]

    root_url = root_url.rstrip("/")
    root_url = httpx.URL(root_url)

    return root_url


def get_api_call_path(request: fastapi.Request) -> str:
    """
    Extracts the API call path from the request URL.

    If the URL (without query parameters) ends with "{API_PREFIX}/queue/join", that exact path is returned.
    Otherwise, if the URL contains "{API_PREFIX}/call", the substring starting from "{API_PREFIX}/call" is returned.
    This allows for dynamic API calls to methods other than "predict".

    Raises:
        ValueError: If the request URL does not match any recognized API call pattern.
    """
    queue_api_url = f"{API_PREFIX}/queue/join"
    generic_api_url = f"{API_PREFIX}/call"
    request_path = request.url.path.rstrip("/")

    if request_path.endswith(queue_api_url):
        return queue_api_url

    start_index = request_path.rfind(generic_api_url)
    if start_index >= 0:
        return request_path[start_index : len(request_path)]

    raise ValueError(f"Request url '{request.url!s}' has an unknown api call pattern.")


def get_root_url(
    request: fastapi.Request, route_path: str, root_path: str | None
) -> str:
    """
    Gets the root url of the Gradio app (i.e. the public url of the app) without a trailing slash.

    This is how the root_url is resolved:
    1. If a user provides a `root_path` manually that is a full URL, it is returned directly.
    2. If the request has an x-forwarded-host header (e.g. because it is behind a proxy), the root url is
    constructed from the x-forwarded-host header. In this case, `route_path` is not used to construct the root url.
    3. Otherwise, the root url is constructed from the request url. The query parameters and `route_path` are stripped off.
    And if a relative `root_path` is provided, and it is not already the subpath of the URL, it is appended to the root url.

    In cases (2) and (3), We also check to see if the x-forwarded-proto header is present, and if so, convert the root url to https.
    And if there are multiple hosts in the x-forwarded-host or multiple protocols in the x-forwarded-proto, the first one is used.
    """

    if root_path and client_utils.is_http_url_like(root_path):
        return root_path.rstrip("/")

    root_url = get_request_origin(request, route_path)

    if root_path and root_url.path != root_path:
        root_url = root_url.copy_with(path=root_path)

    return str(root_url).rstrip("/")


def _user_safe_decode(src: bytes, codec: str) -> str:
    try:
        return src.decode(codec)
    except (UnicodeDecodeError, LookupError):
        return src.decode("latin-1")


class GradioUploadFile(UploadFile):
    """UploadFile with a sha attribute."""

    def __init__(
        self,
        file: BinaryIO,
        *,
        size: int | None = None,
        filename: str | None = None,
        headers: Headers | None = None,
    ) -> None:
        super().__init__(file, size=size, filename=filename, headers=headers)
        self.sha = hashlib.sha256()
        self.sha.update(processing_utils.hash_seed)


@python_dataclass(frozen=True)
class FileUploadProgressUnit:
    filename: str
    chunk_size: int


@python_dataclass
class FileUploadProgressTracker:
    deque: deque[FileUploadProgressUnit]
    is_done: bool


class FileUploadProgressNotTrackedError(Exception):
    pass


class FileUploadProgressNotQueuedError(Exception):
    pass


class FileUploadProgress:
    def __init__(self) -> None:
        self._statuses: dict[str, FileUploadProgressTracker] = {}
        self._signals = defaultdict(asyncio.Event)

    def track(self, upload_id: str):
        if upload_id not in self._statuses:
            self._statuses[upload_id] = FileUploadProgressTracker(deque(), False)
            self._signals[upload_id].set()

    async def is_tracked(self, upload_id: str) -> bool:
        return await self._signals[upload_id].wait()

    def append(self, upload_id: str, filename: str, message_bytes: bytes):
        if upload_id not in self._statuses:
            self.track(upload_id)
        queue = self._statuses[upload_id].deque

        if len(queue) == 0:
            queue.append(FileUploadProgressUnit(filename, len(message_bytes)))
        else:
            last_unit = queue.popleft()
            if last_unit.filename != filename:
                queue.append(FileUploadProgressUnit(filename, len(message_bytes)))
            else:
                queue.append(
                    FileUploadProgressUnit(
                        filename,
                        last_unit.chunk_size + len(message_bytes),
                    )
                )

    def set_done(self, upload_id: str):
        if upload_id not in self._statuses:
            self.track(upload_id)
        self._statuses[upload_id].is_done = True

    def is_done(self, upload_id: str):
        if upload_id not in self._statuses:
            raise FileUploadProgressNotTrackedError()
        return self._statuses[upload_id].is_done

    def stop_tracking(self, upload_id: str):
        if upload_id in self._statuses:
            del self._statuses[upload_id]

    def pop(self, upload_id: str) -> FileUploadProgressUnit:
        if upload_id not in self._statuses:
            raise FileUploadProgressNotTrackedError()
        try:
            return self._statuses[upload_id].deque.pop()
        except IndexError as e:
            raise FileUploadProgressNotQueuedError() from e


class GradioMultiPartParser:
    """Vendored from starlette.MultipartParser.

    Thanks starlette!

    Made the following modifications
        - Use GradioUploadFile instead of UploadFile
        - Use NamedTemporaryFile instead of SpooledTemporaryFile, optionally
          placing it in Gradio's upload directory
        - Compute hash of data as the request is streamed

    """

    max_header_size = 1024 * 8

    def __init__(
        self,
        headers: Headers,
        stream: AsyncGenerator[bytes, None],
        *,
        max_files: float = 1000,
        max_fields: float = 1000,
        upload_dir: str | Path | None = None,
        upload_id: str | None = None,
        upload_progress: FileUploadProgress | None = None,
        max_file_size: float,
        max_header_size: int = max_header_size,
    ) -> None:
        self.headers = headers
        self.stream = stream
        self.max_files = max_files
        self.max_fields = max_fields
        self.upload_dir = upload_dir
        self.items: list[tuple[str, Union[str, UploadFile]]] = []
        self.upload_id = upload_id
        self.upload_progress = upload_progress
        self._current_files = 0
        self._current_fields = 0
        self.max_file_size = max_file_size
        self.max_header_size = max_header_size
        self._current_partial_header_name: bytes = b""
        self._current_partial_header_value: bytes = b""
        self._current_header_size: int = 0
        self._current_part = MultipartPart()
        self._charset = ""
        self._file_parts_to_write: list[tuple[MultipartPart, bytes]] = []
        self._file_parts_to_finish: list[MultipartPart] = []
        self._files_to_close_on_error: list[_TemporaryFileWrapper] = []

    def on_part_begin(self) -> None:
        self._current_part = MultipartPart()
        self._current_header_size = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        message_bytes = data[start:end]
        if self.upload_progress is not None:
            self.upload_progress.append(
                self.upload_id,  # type: ignore
                self._current_part.file.filename,  # type: ignore
                message_bytes,
            )
        if self._current_part.file is None:
            self._current_part.data += message_bytes
        else:
            self._file_parts_to_write.append((self._current_part, message_bytes))

    def on_part_end(self) -> None:
        if self._current_part.file is None:
            data = self._current_part.data
            data_bytes = bytes(data) if isinstance(data, bytearray) else data
            self.items.append(
                (
                    self._current_part.field_name,
                    _user_safe_decode(data_bytes, str(self._charset)),
                )
            )
        else:
            self._file_parts_to_finish.append(self._current_part)
            # The file can be added to the items right now even though it's not
            # finished yet, because it will be finished in the `parse()` method, before
            # self.items is used in the return value.
            self.items.append((self._current_part.field_name, self._current_part.file))

    def _check_header_size(self, additional_bytes: int):
        if self._current_header_size + additional_bytes > self.max_header_size:
            raise MultiPartException(
                f"Headers exceeded maximum allowed size of {self.max_header_size} bytes."
            )

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        additional_header_bytes = end - start
        self._check_header_size(additional_header_bytes)
        self._current_partial_header_name += data[start:end]
        self._current_header_size += additional_header_bytes

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        additional_header_bytes = end - start
        self._check_header_size(additional_header_bytes)
        self._current_partial_header_value += data[start:end]
        self._current_header_size += additional_header_bytes

    def on_header_end(self) -> None:
        field = self._current_partial_header_name.lower()
        if field == b"content-disposition":
            self._current_part.content_disposition = self._current_partial_header_value
        self._current_part.item_headers.append(
            (field, self._current_partial_header_value)
        )
        self._current_partial_header_name = b""
        self._current_partial_header_value = b""

    def on_headers_finished(self) -> None:
        _, options = parse_options_header(self._current_part.content_disposition or b"")
        try:
            self._current_part.field_name = _user_safe_decode(
                options[b"name"], str(self._charset)
            )
        except KeyError as e:
            raise MultiPartException(
                'The Content-Disposition header field "name" must be provided.'
            ) from e
        if b"filename" in options:
            self._current_files += 1
            if self._current_files > self.max_files:
                raise MultiPartException(
                    f"Too many files. Maximum number of files is {self.max_files}."
                )
            filename = _user_safe_decode(options[b"filename"], str(self._charset))
            tempfile = NamedTemporaryFile(delete=False, dir=self.upload_dir)
            self._files_to_close_on_error.append(tempfile)
            self._current_part.file = GradioUploadFile(
                file=tempfile,  # type: ignore[arg-type]
                size=0,
                filename=filename,
                headers=Headers(raw=self._current_part.item_headers),
            )
        else:
            self._current_fields += 1
            if self._current_fields > self.max_fields:
                raise MultiPartException(
                    f"Too many fields. Maximum number of fields is {self.max_fields}."
                )
            self._current_part.file = None

    def on_end(self) -> None:
        pass

    async def parse(self) -> FormData:
        # Parse the Content-Type header to get the multipart boundary.
        _, params = parse_options_header(self.headers["Content-Type"])
        charset = params.get(b"charset", "utf-8")
        if isinstance(charset, bytes):
            charset = charset.decode("latin-1")
        self._charset = charset
        try:
            boundary = params[b"boundary"]
        except KeyError as e:
            raise MultiPartException("Missing boundary in multipart.") from e

        # Callbacks dictionary.
        callbacks = {
            "on_part_begin": self.on_part_begin,
            "on_part_data": self.on_part_data,
            "on_part_end": self.on_part_end,
            "on_header_field": self.on_header_field,
            "on_header_value": self.on_header_value,
            "on_header_end": self.on_header_end,
            "on_headers_finished": self.on_headers_finished,
            "on_end": self.on_end,
        }

        # Create the parser.
        parser = MultipartParser(boundary, callbacks)  # type: ignore
        try:
            # Feed the parser with data from the request.
            async for chunk in self.stream:
                parser.write(chunk)
                # Write file data, it needs to use await with the UploadFile methods
                # that call the corresponding file methods *in a threadpool*,
                # otherwise, if they were called directly in the callback methods above
                # (regular, non-async functions), that would block the event loop in
                # the main thread.
                for part, data in self._file_parts_to_write:
                    assert part.file  # for type checkers  # noqa: S101
                    if (part.file.size or 0) + len(data) > self.max_file_size:
                        if self.upload_progress is not None:
                            self.upload_progress.set_done(self.upload_id)  # type: ignore
                        raise MultiPartException(
                            f"File size exceeded maximum allowed size of {self.max_file_size} bytes."
                        )
                    await part.file.write(data)
                    part.file.sha.update(data)  # type: ignore
                for part in self._file_parts_to_finish:
                    assert part.file  # for type checkers  # noqa: S101
                    await part.file.seek(0)
                self._file_parts_to_write.clear()
                self._file_parts_to_finish.clear()
        except (MultiPartException, MultipartParseError) as exc:
            # Close all the files if there was an error.
            for file in self._files_to_close_on_error:
                file.close()
                Path(file.name).unlink()
            if isinstance(exc, MultipartParseError):
                # python_multipart enforces its own per-part header limits and
                # aborts the parse before our header callbacks run, so surface it
                # as a MultiPartException like every other parse failure here.
                message = str(exc)
                raise MultiPartException(
                    "Headers exceeded maximum allowed size."
                    if "header" in message.lower()
                    else f"Could not parse multipart request: {message}"
                ) from exc
            raise exc

        parser.finalize()
        if self.upload_progress is not None:
            self.upload_progress.set_done(self.upload_id)  # type: ignore
        return FormData(self.items)


def move_uploaded_files_to_cache(files: list[str], destinations: list[str]) -> None:
    for file, dest in zip(files, destinations, strict=False):
        shutil.move(file, dest)


def update_root_in_config(config: BlocksConfigDict, root: str) -> BlocksConfigDict:
    """
    Updates the root "key" in the config dictionary to the new root url. If the
    root url has changed, all of the urls in the config that correspond to component
    file urls are updated to use the new root url.
    """
    previous_root = config.get("root")
    if previous_root is None or previous_root != root:
        config["root"] = root
        config = processing_utils.add_root_url(config, root, previous_root)  # type: ignore
    return config


def update_example_values_to_use_public_url(api_info: dict[str, Any]) -> dict[str, Any]:
    """
    Updates the example values in the api_info dictionary to use a public url
    """

    def _add_root_url(file_dict: dict):
        default_value = file_dict.get("parameter_default")
        if default_value is not None and client_utils.is_file_obj_with_url(
            default_value
        ):
            if client_utils.is_http_url_like(default_value["url"]):
                return file_dict
            # If the default value's url is not already a full public url,
            # we use the example_input url. This makes it so that the example
            # value for images, audio, and video components pass SSRF checks.
            default_value["url"] = file_dict["example_input"]["url"]
        return file_dict

    return client_utils.traverse(
        api_info,
        _add_root_url,
        lambda d: isinstance(d, dict) and "parameter_default" in d,
    )


def compare_passwords_securely(input_password: str, correct_password: str) -> bool:
    return hmac.compare_digest(input_password.encode(), correct_password.encode())


def starts_with_protocol(string: str) -> bool:
    """This regex matches strings that start with a scheme (one or more characters not including colon, slash, or space)
    followed by ://, or start with just //, \\/, /\\, or \\ as they are interpreted as SMB paths on Windows.
    """
    pattern = r"^(?:[a-zA-Z][a-zA-Z0-9+\-.]*://|//|\\\\|\\/|/\\)"
    return re.match(pattern, string) is not None


def get_hostname(url: str) -> str:
    """
    Returns the hostname of a given url, or an empty string if the url cannot be parsed.
    Examples:
        get_hostname("https://www.gradio.app") -> "www.gradio.app"
        get_hostname("localhost:7860") -> "localhost"
        get_hostname("127.0.0.1") -> "127.0.0.1"
    """
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    try:
        return urlparse(url).hostname or ""
    except Exception:
        return ""


# Any of these hosts suggests that the Gradio app is running locally.
LOCALHOST_ALIASES = ("localhost", "127.0.0.1", "0.0.0.0")


def is_cross_origin_browser_request(request: fastapi.Request) -> bool:
    """Whether a browser sent this request on behalf of a page from another origin.

    `Sec-Fetch-Site` is the reliable signal: browsers set it on every request to
    a secure origin and page scripts cannot change it. Where it is missing (older
    browsers, plain-HTTP hosts) the `Origin` is compared with `Host`, and with
    `X-Forwarded-Host` for proxies that replace `Host`. Another site's page
    cannot send `X-Forwarded-Host` itself: it is not a header browsers allow
    without a CORS preflight, and `CustomCORSMiddleware` refuses it there.
    Requests with neither header come from non-browser clients, which carry no
    visitor cookies.
    """
    return _is_cross_origin(request.headers, scheme=request.url.scheme)


# Headers a proxy sets to describe the original request. Pages on other origins
# are not allowed to send them (see `CustomCORSMiddleware.preflight_response`).
FORWARDED_HEADERS = ("forwarded", "x-forwarded-host", "x-forwarded-proto")


def _is_cross_origin(
    headers: Headers, scheme: str | None = None, trust_forwarded: bool = True
) -> bool:
    """`scheme` is the scheme the request arrived with, if known. Pass
    `trust_forwarded=False` when the forwarded headers may not be a proxy's own."""
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site.strip().lower() not in ("same-origin", "none")
    origin = headers.get("origin")
    if origin is None:
        return False

    def forwarded(name: str) -> str | None:
        value = headers.get(name) if trust_forwarded else None
        return value.split(",")[0].strip().lower() if value else None

    parsed = urlparse(origin.strip().lower())
    # Some proxies append the default port to Host; browsers leave it out of Origin.
    default_port = {"http": ":80", "https": ":443"}.get(parsed.scheme, ":")
    hosts = [
        host.strip().lower().removesuffix(default_port)
        for host in (headers.get("host"), forwarded("x-forwarded-host"))
        if host
    ]
    if parsed.netloc.removesuffix(default_port) not in hosts:
        return True
    # The plain-HTTP origin of an HTTPS app is another origin, and one that a
    # network attacker can serve pages from. Only this direction is checked: a
    # proxy that terminates TLS without saying so makes HTTPS requests look
    # like HTTP ones.
    request_scheme = forwarded("x-forwarded-proto") or (scheme or "").lower()
    return parsed.scheme == "http" and request_scheme in ("https", "wss")


def forwarded_headers_can_be_forged(*apps: Any) -> bool:
    """Whether a Starlette CORSMiddleware on one of `apps` answers preflights
    in a way that lets pages on other origins send `X-Forwarded-Host`. Gradio's
    own CORS middleware refuses that header, but it steps aside when the
    developer configures CORS themselves."""
    from starlette.middleware.cors import CORSMiddleware

    for app in apps:
        for middleware in getattr(app, "user_middleware", []):
            if middleware.cls is CORSMiddleware:
                allowed = [
                    header.lower()
                    for header in (getattr(middleware, "kwargs", None) or {}).get(
                        "allow_headers", ()
                    )
                ]
                if "*" in allowed or any(h in allowed for h in FORWARDED_HEADERS):
                    return True
    return False


def resolve_trusted_origins(
    trusted_origins: Sequence[str] | str | None, *apps: Any
) -> list[re.Pattern]:
    """The origins whose pages may use a visitor's login, as patterns: from the
    `trusted_origins` argument, else the GRADIO_TRUSTED_ORIGINS environment
    variable (comma-separated). A `*` in an origin stands for any run of
    characters within the host.

    Origins that a Starlette CORSMiddleware on one of `apps` (the Gradio app
    itself, e.g. a `gr.Server`, or the FastAPI app it is mounted in) allows
    credentials for are trusted too, since the developer has already opted
    them in.
    """
    if trusted_origins is None:
        trusted_origins = os.getenv("GRADIO_TRUSTED_ORIGINS", "")
    if isinstance(trusted_origins, str):
        trusted_origins = trusted_origins.split(",")
    origins = [o.strip() for o in trusted_origins if o.strip()]
    patterns: list[re.Pattern] = []
    from starlette.middleware.cors import CORSMiddleware

    for app in apps:
        for middleware in getattr(app, "user_middleware", []):
            options = getattr(middleware, "kwargs", None) or {}
            if middleware.cls is CORSMiddleware and options.get("allow_credentials"):
                origins += [o for o in options.get("allow_origins", ()) if o != "*"]
                if options.get("allow_origin_regex"):
                    patterns.append(
                        re.compile(options["allow_origin_regex"], re.IGNORECASE)
                    )
    for origin in origins:
        if origin == "*":
            patterns.append(re.compile(".*"))
            continue
        parts = origin.rstrip("/").lower().split("*")
        patterns.append(re.compile(r"[^/]*".join(re.escape(part) for part in parts)))
    return patterns


class CrossOriginCredentialsMiddleware:
    """Treats a request made by another site's page as coming from a logged-out
    visitor, by removing its cookies before anything else sees them.

    Other origins may call a Gradio app (that is what makes embedding work), and
    a visitor's login cookies are sent along in iframes and so on other sites'
    requests too. Without this, any website a signed-in visitor opened could act
    in the app as them: read their OAuth token or private data from a handler,
    or trigger one that writes with their access.

    Cookies are kept for the app's own pages, for origins in `trusted_origins`,
    and for GET navigations (following a link to the app, loading it in an
    iframe, the OAuth redirect back from Hugging Face), whose responses the
    other site cannot read. Clients that are not browsers are unaffected.
    """

    # Origins are reported once each; the cap keeps a hostile site from
    # flooding the logs with made-up ones.
    MAX_REPORTED_ORIGINS = 20

    def __init__(
        self,
        app: ASGIApp,
        trusted_origins: Sequence[str] | str | None = None,
        strict_cors: bool = True,
        gradio_app: Any | None = None,
        parent_app: Any | None = None,
    ) -> None:
        self.app = app
        self._trusted_origins_arg = trusted_origins
        self._apps = (gradio_app, parent_app)
        self._trusted_origins: list[re.Pattern] | None = None
        self._trust_forwarded: bool | None = None
        self.reported_origins: set[str] = set()
        self.localhost_aliases = list(LOCALHOST_ALIASES)
        if not strict_cors or os.getenv("GRADIO_LOCAL_DEV_MODE") is not None:
            self.localhost_aliases.append("null")

    @property
    def trusted_origins(self) -> list[re.Pattern]:
        # Resolved on first use rather than at construction, so that it sees
        # middleware the developer adds to their app after this one.
        if self._trusted_origins is None:
            self._trusted_origins = resolve_trusted_origins(
                self._trusted_origins_arg, *self._apps
            )
        return self._trusted_origins

    @property
    def trust_forwarded(self) -> bool:
        if self._trust_forwarded is None:
            self._trust_forwarded = not forwarded_headers_can_be_forged(*self._apps)
        return self._trust_forwarded

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and self.drops_credentials(scope):
            scope = dict(scope)
            scope["headers"] = [
                (name, value) for name, value in scope["headers"] if name != b"cookie"
            ]
            # When Gradio is mounted in another app, that app's middleware has
            # already turned the cookies into a session or a user. Those are
            # the visitor's login too, so this request does not get them. The
            # parent keeps its own scope, so its session cookie is unaffected.
            # Parent middleware can also store a cookie-derived identity on
            # request.state. Replace the mapping only on our copy of the scope.
            scope["state"] = {}
            if "session" in scope:
                scope["session"] = {}
            if "user" in scope or "auth" in scope:
                from starlette.authentication import (
                    AuthCredentials,
                    UnauthenticatedUser,
                )

                scope["user"] = UnauthenticatedUser()
                scope["auth"] = AuthCredentials()
        await self.app(scope, receive, send)

    def drops_credentials(self, scope: Scope) -> bool:
        headers = Headers(scope=scope)
        if "cookie" not in headers or not _is_cross_origin(
            headers, scheme=scope.get("scheme"), trust_forwarded=self.trust_forwarded
        ):
            return False
        if (
            scope.get("method") in ("GET", "HEAD")
            and headers.get("sec-fetch-mode") == "navigate"
        ):
            return False
        origin = self.request_origin(headers)
        if self.is_trusted_origin(origin, headers):
            return False
        self.report(origin)
        return True

    @staticmethod
    def request_origin(headers: Headers) -> str:
        # Requests for images and other subresources carry no Origin, but their
        # Referer names the page's origin and a page cannot forge it.
        origin = headers.get("origin")
        if origin is None:
            referer = urlparse(headers.get("referer", ""))
            origin = f"{referer.scheme}://{referer.netloc}" if referer.netloc else ""
        return origin.strip().lower()

    def is_trusted_origin(self, origin: str, headers: Headers) -> bool:
        if any(pattern.fullmatch(origin) for pattern in self.trusted_origins):
            return True
        # Local development: the frontend dev server and other local pages are
        # on a different port of the same machine.
        return (
            get_hostname(headers.get("host", "")) in LOCALHOST_ALIASES
            and get_hostname(origin) in self.localhost_aliases
        )

    def report(self, origin: str) -> None:
        if (
            not origin
            or origin in self.reported_origins
            or len(self.reported_origins) >= self.MAX_REPORTED_ORIGINS
        ):
            return
        self.reported_origins.add(origin)
        warnings.warn(
            f"A page on {origin!r} sent a request with a visitor's cookies. It was "
            "handled as a logged-out visitor, because other websites may not use a "
            "visitor's login in this app. If this is your own site and it should, "
            "add its origin to `trusted_origins` in `launch()` or to the "
            "GRADIO_TRUSTED_ORIGINS environment variable.",
            stacklevel=1,
        )


class CustomCORSMiddleware:
    # This is a modified version of the Starlette CORSMiddleware that restricts the allowed origins when the host is localhost.
    # Adapted from: https://github.com/encode/starlette/blob/89fae174a1ea10f59ae248fe030d9b7e83d0b8a0/starlette/middleware/cors.py

    def __init__(
        self,
        app: ASGIApp,
        strict_cors: bool = True,
        parent_app: Any | None = None,
    ) -> None:
        self.app = app
        self.parent_app = parent_app
        self._parent_configures_cors: bool | None = None
        self.all_methods = ("DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT")
        self.preflight_headers = {
            "Access-Control-Allow-Methods": ", ".join(self.all_methods),
            "Access-Control-Max-Age": str(600),
            "Access-Control-Allow-Credentials": "true",
        }
        self.simple_headers = {"Access-Control-Allow-Credentials": "true"}
        self.localhost_aliases = list(LOCALHOST_ALIASES)
        if not strict_cors or os.getenv("GRADIO_LOCAL_DEV_MODE") is not None:  # type: ignore
            # Note: "null" is a special case that happens if a Gradio app is running
            # as an embedded web component in a local static webpage. However, it can
            # also be used maliciously for CSRF attacks, so it is not allowed by default.
            self.localhost_aliases.append("null")

    def parent_configures_cors(self) -> bool:
        if self._parent_configures_cors is None:
            from starlette.middleware.cors import CORSMiddleware

            self._parent_configures_cors = any(
                middleware.cls is CORSMiddleware
                for middleware in getattr(self.parent_app, "user_middleware", [])
            )
        return self._parent_configures_cors

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self.parent_configures_cors():
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if origin is None:
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            response = self.preflight_response(request_headers=headers)
            await response(scope, receive, send)
            return
        await self.simple_response(scope, receive, send, request_headers=headers)

    def preflight_response(self, request_headers: Headers) -> Response:
        headers = dict(self.preflight_headers)
        origin = request_headers["Origin"]
        if self.is_valid_origin(request_headers):
            headers["Access-Control-Allow-Origin"] = origin
        requested_headers = request_headers.get("access-control-request-headers")
        if requested_headers is not None:
            # A page on another origin has no business describing itself as a
            # proxy; the same-origin check relies on these being a proxy's own.
            headers["Access-Control-Allow-Headers"] = ", ".join(
                header
                for header in requested_headers.split(",")
                if header.strip().lower() not in FORWARDED_HEADERS
            )
        return PlainTextResponse("OK", status_code=200, headers=headers)

    async def simple_response(
        self, scope: Scope, receive: Receive, send: Send, request_headers: Headers
    ) -> None:
        send = functools.partial(self._send, send=send, request_headers=request_headers)
        await self.app(scope, receive, send)

    async def _send(
        self, message: Message, send: Send, request_headers: Headers
    ) -> None:
        if message["type"] != "http.response.start":
            await send(message)
            return
        message.setdefault("headers", [])
        headers = MutableHeaders(scope=message)
        headers.update(self.simple_headers)
        origin = request_headers["Origin"]
        if self.is_valid_origin(request_headers):
            self.allow_explicit_origin(headers, origin)
        await send(message)

    def is_valid_origin(self, request_headers: Headers) -> bool:
        origin = request_headers["Origin"]
        host = request_headers["Host"]
        host_name = get_hostname(host)
        origin_name = get_hostname(origin)

        return (
            host_name not in self.localhost_aliases
            or origin_name in self.localhost_aliases
        )

    @staticmethod
    def allow_explicit_origin(headers: MutableHeaders, origin: str) -> None:
        headers["Access-Control-Allow-Origin"] = origin
        headers.add_vary_header("Origin")


def delete_files_created_by_app(blocks: Blocks, age: int | None) -> None:
    """Delete files that are older than age. If age is None, delete all files."""
    dont_delete = set()

    for component in blocks.blocks.values():
        dont_delete.update(getattr(component, "keep_in_cache", set()))
    for temp_set in blocks.temp_file_sets:
        # We use a copy of the set to avoid modifying the set while iterating over it
        # otherwise we would get an exception: Set changed size during iteration
        to_remove = set()
        for file in temp_set:
            if file in dont_delete:
                continue
            try:
                file_path = Path(file)
                stat = file_path.lstat()
                # On Windows `st_ctime` is the creation time and is never
                # refreshed, so the mtime is also considered: a cached copy that
                # is handed out again is touched to keep it alive.
                modified_time = datetime.fromtimestamp(
                    max(stat.st_ctime, stat.st_mtime)
                )
                if (
                    age is None
                    or (datetime.now() - modified_time).total_seconds() > age
                ):
                    os.remove(file)
                    to_remove.add(file)
            except FileNotFoundError:
                continue
        temp_set -= to_remove


async def delete_files_on_schedule(app: App, frequency: int, age: int) -> None:
    """Startup task to delete files created by the app based on time since last modification."""
    while True:
        await asyncio.sleep(frequency)
        await anyio.to_thread.run_sync(
            delete_files_created_by_app, app.get_blocks(), age
        )


async def _cancel_background_task(task: asyncio.Task) -> None:
    """Cancel a lifespan background task and wait for it to unwind."""
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        # These tasks were previously fire-and-forget, so a failure inside one
        # only ever got logged. Awaiting it must not turn that into an error
        # that aborts the rest of the shutdown sequence.
        traceback.print_exc()


@asynccontextmanager
async def _lifespan_handler(
    app: App, frequency: int = 1, age: int = 1
) -> AsyncGenerator:
    """A context manager that triggers the startup and shutdown events of the app."""
    # Keep the handle so the task can be cancelled below. It never finishes on
    # its own, and its pending `sleep` keeps it reachable from the event loop,
    # so not cancelling it leaves one `while True` task (and the `App` it closes
    # over) alive for the lifetime of the process on every launch.
    task = asyncio.create_task(delete_files_on_schedule(app, frequency, age))
    try:
        yield
    finally:
        await _cancel_background_task(task)
        delete_files_created_by_app(app.get_blocks(), age=None)


async def _delete_state(app: App):
    """Delete all expired state every second."""
    while True:
        app.state_holder.delete_all_expired_state()
        await asyncio.sleep(1)


@asynccontextmanager
async def _delete_state_handler(app: App):
    """When the server launches, regularly delete expired state."""
    task = asyncio.create_task(_delete_state(app))
    try:
        yield
    finally:
        await _cancel_background_task(task)


def create_lifespan_handler(
    user_lifespan: Callable[[App], AbstractAsyncContextManager] | None,
    frequency: int | None = 1,
    age: int | None = 1,
) -> Callable[[App], AbstractAsyncContextManager]:
    """Return a context manager that applies _lifespan_handler and user_lifespan if it exists."""

    @asynccontextmanager
    async def _handler(app: App):
        state = None
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(_delete_state_handler(app))
            if frequency and age:
                await stack.enter_async_context(_lifespan_handler(app, frequency, age))
            if user_lifespan is not None:
                state = await stack.enter_async_context(user_lifespan(app))
            yield state

    return _handler


class MediaStream:
    def __init__(self, desired_output_format: str | None = None):
        self.segments: list[MediaStreamChunk] = []
        self.combined_file: str | None = None
        self.ended = False
        self.max_duration = 1
        self.desired_output_format = desired_output_format
        # Cleanup for resources tied to this stream, such as a component's
        # encoder process. It hangs off the stream because `end_stream()` is
        # reached from several places, not just normal completion.
        self.on_end: list[Callable[[], None]] = []

    async def add_segment(self, data: MediaStreamChunk | None):
        if not data:
            return

        segment_id = str(uuid.uuid4())
        self.segments.append({"id": segment_id, **data})  # type: ignore
        self.max_duration = max(self.max_duration, math.ceil(data["duration"]))

    def end_stream(self):
        self.ended = True
        while self.on_end:
            callback = self.on_end.pop()
            try:
                callback()
            except Exception:
                # This runs inside exception handling, so a teardown failure
                # must not replace the error being propagated. It leaks, though.
                logger.warning("stream cleanup callback failed", exc_info=True)


def create_url_safe_hash(data: bytes, digest_size=8):
    """Create a URL-safe short hash of the data. Used to generate unique short deep links."""
    import base64

    hash_obj = hashlib.blake2b(data, digest_size=digest_size, usedforsecurity=False)
    url_safe_hash = base64.urlsafe_b64encode(hash_obj.digest()).decode().rstrip("=")

    return url_safe_hash


def slugify(value):
    """
    Convert to ASCII. Convert spaces or repeated dashes to single dashes.
    Remove characters that aren't alphanumerics, underscores, or hyphens.
    Convert to lowercase. Also strip leading and trailing whitespace,
    dashes, and underscores.
    """
    value = str(value)
    value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    )
    value = re.sub(r"[^\w\s-]", "", value.lower())
    return re.sub(r"[-\s]+", "-", value).strip("-_")


# Prefixes that identify "dumb" routes safe to proxy to static workers.
# These routes serve files, static assets, or handle uploads — no queue/state needed.
STATIC_ROUTE_PREFIXES = (
    "/svelte/",
    "/static/",
    "/assets/",
    "/favicon.ico",
    "/file=",
    "/file/",
    "/upload",
    "/custom_component/",
)


def requote_proxied_url(url_path: str) -> str:
    """Restore the encoding of a URL that reached the `/proxy=` route.

    The ASGI server percent-decodes the request path once before routing, so a
    filename that legitimately contains `%`, `#` or `?` arrives here with those
    characters literal. Re-encoding everything after the authority hands the
    upstream server the same path we were originally asked to proxy, instead of
    one that decodes a level too far (or, for `#`, gets truncated as a fragment).
    """
    scheme, separator, rest = url_path.partition("://")
    if not separator:
        return url_path
    authority, slash, path = rest.partition("/")
    if not slash:
        return url_path
    return f"{scheme}://{authority}/{quote(path, safe='/=')}"


def routes_safe_join(directory: DeveloperPath, path: UserProvidedPath) -> str:
    """Safely join the user path to the directory while performing some additional http-related checks,
    e.g. ensuring that the full path exists on the local file system and is not a directory
    """
    if path == "":
        raise fastapi.HTTPException(400)
    if starts_with_protocol(path):
        raise fastapi.HTTPException(403)
    try:
        fullpath = Path(utils.safe_join(directory, path))
    except InvalidPathError as e:
        raise fastapi.HTTPException(403) from e
    if fullpath.is_dir():
        raise fastapi.HTTPException(403)
    if not fullpath.exists():
        raise fastapi.HTTPException(404)
    return str(fullpath)


STATIC_TEMPLATE_LIB = cast(
    DeveloperPath,
    importlib.resources.files("gradio").joinpath("templates").as_posix(),  # type: ignore
)
STATIC_PATH_LIB = cast(
    DeveloperPath,
    importlib.resources.files("gradio")
    .joinpath("templates/frontend/static")
    .as_posix(),  # type: ignore
)
BUILD_PATH_LIB = cast(
    DeveloperPath,
    importlib.resources.files("gradio")
    .joinpath("templates/frontend/assets")
    .as_posix(),  # type: ignore
)
VERSION = get_package_version()
XSS_SAFE_MIMETYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "audio/aac",
    "audio/aiff",
    "audio/flac",
    "audio/mp4",
    "audio/mpeg",
    "audio/ogg",
    "audio/wav",
    "audio/webm",
    "audio/x-aiff",
    "audio/x-flac",
    "audio/x-m4a",
    "audio/x-matroska",
    "audio/x-wav",
    "video/mp4",
    "video/mpeg",
    "video/ogg",
    "video/quicktime",
    "video/webm",
    "video/x-matroska",
    "video/x-msvideo",
    "text/plain",
    "application/json",
}

MEDIA_MIMETYPE_OVERRIDES = {
    ".aac": "audio/aac",
    ".aif": "audio/aiff",
    ".aifc": "audio/aiff",
    ".aiff": "audio/aiff",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".mka": "audio/x-matroska",
    ".wav": "audio/wav",
    ".weba": "audio/webm",
    ".avi": "video/x-msvideo",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
}


def register_media_mimetypes() -> None:
    """Teach `mimetypes` the media types in `MEDIA_MIMETYPE_OVERRIDES`.

    Must be called after `mimetypes.init()`, which rebuilds the database from
    scratch and would otherwise discard these entries.
    """
    for extension, mime_type in MEDIA_MIMETYPE_OVERRIDES.items():
        mimetypes.add_type(mime_type, extension)


DEFAULT_TEMP_DIR = os.environ.get("GRADIO_TEMP_DIR") or str(
    Path(tempfile.gettempdir()) / "gradio"
)


def file_response(developer_path: DeveloperPath, user_path: UserProvidedPath):
    return FileResponse(routes_safe_join(developer_path, user_path))


def favicon(favicon_path: str | Path | None = None):
    if favicon_path is None:
        return file_response(STATIC_PATH_LIB, UserProvidedPath("img/logo.svg"))
    else:
        return FileResponse(favicon_path)


_FILE_STREAM_MAX_REDIRECTS = 20
_FILE_STREAM_PASSTHROUGH_HEADERS = (
    "content-length",
    "content-range",
    "accept-ranges",
    "last-modified",
    "etag",
)


async def secure_url_stream_response(url: str, request: StarletteRequest):
    """
    SSRF-safe way to serve an http(s) URL from the `/gradio_api/file=<url>`
    endpoint. Instead of redirecting the caller to `url` (an open redirect, and
    a client-side SSRF vector because `gradio_client` follows redirects), the
    server fetches `url` itself through `safehttpx` — which resolves the host,
    confirms it maps to a public IP, and pins that IP for the connection so a DNS
    rebind cannot swap in an internal address — and streams the bytes back,
    re-validating every redirect hop. Hosts that are unresolvable or resolve to a
    private / loopback / link-local / reserved address are rejected. See #13593.
    """
    forward_headers = {}
    range_header = request.headers.get("Range")
    if range_header:
        forward_headers["Range"] = range_header

    current_url = url
    redirects = 0
    while True:
        try:
            parsed = httpx.URL(current_url)
        except Exception as e:
            raise HTTPException(403, f"File not allowed: {url}.") from e
        if parsed.scheme not in ("http", "https") or not parsed.host:
            raise HTTPException(403, f"File not allowed: {url}.")
        try:
            verified_ip = await safehttpx.async_validate_url(parsed.host)
        except Exception as e:
            raise HTTPException(403, f"File not allowed: {url}.") from e

        transport = safehttpx.AsyncSecureTransport(verified_ip)
        client = httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(None, connect=10.0)
        )
        try:
            req = client.build_request(
                request.method, current_url, headers=forward_headers
            )
            upstream = await client.send(req, stream=True)
        except Exception as e:
            await client.aclose()
            raise HTTPException(502, f"Could not fetch file: {url}.") from e

        if upstream.has_redirect_location:
            location = upstream.headers.get("location", "")
            await upstream.aclose()
            await client.aclose()
            redirects += 1
            if redirects > _FILE_STREAM_MAX_REDIRECTS or not location:
                raise HTTPException(502, f"Could not fetch file: {url}.")
            current_url = str(httpx.URL(current_url).join(location))
            continue

        # An extension can fill in a missing type, but must never authorize
        # serving a different, unsafe upstream type inline.
        upstream_mime = (
            upstream.headers.get("content-type", "").split(";")[0].strip().lower()
        )
        mime_type = upstream_mime or mimetypes.guess_type(current_url)[0]
        if mime_type and mime_type in XSS_SAFE_MIMETYPES:
            content_type = mime_type
            content_disposition = "inline"
        else:
            content_type = "application/octet-stream"
            content_disposition = "attachment"

        response_headers = {
            "Content-Type": content_type,
            "Content-Disposition": content_disposition,
            "X-Content-Type-Options": "nosniff",
        }
        for header in _FILE_STREAM_PASSTHROUGH_HEADERS:
            if header in upstream.headers:
                response_headers[header] = upstream.headers[header]

        async def _close(upstream=upstream, client=client) -> None:
            await upstream.aclose()
            await client.aclose()

        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=response_headers,
            background=BackgroundTask(_close),
        )


def file_fetch(
    path_or_url,
    request,
    blocks_or_config,
    upload_dir,
):
    # NOTE: http(s) URLs are intentionally NOT handled here. Previously this
    # returned a 302 redirect to the URL, which was an open redirect and — since
    # `gradio_client` follows redirects — a client-side SSRF vector (#13593).
    # They are now served by `secure_url_stream_response()` from the async route,
    # which fetches through `safehttpx` (public-IP validated, IP-pinned) and
    # streams the bytes back. Any http(s) URL reaching this sync path falls
    # through to the `starts_with_protocol` guard below and is rejected.
    if starts_with_protocol(path_or_url):
        raise HTTPException(403, f"File not allowed: {path_or_url}.")

    abs_path = utils.abspath(path_or_url)
    try:
        if abs_path.is_dir() or not abs_path.exists():
            raise HTTPException(403, f"File not allowed: {path_or_url}.")
    except Exception as e:
        raise HTTPException(403, f"File not allowed: {path_or_url}.") from e

    from gradio.data_classes import _StaticFiles

    allowed, reason = utils.is_allowed_file(
        abs_path,
        blocked_paths=blocks_or_config.blocked_paths,
        allowed_paths=blocks_or_config.allowed_paths + _StaticFiles.all_paths,
        created_paths=[upload_dir, str(utils.get_cache_folder())],
    )
    if not allowed:
        raise HTTPException(403, f"File not allowed: {path_or_url}.")

    mime_type, _ = mimetypes.guess_type(abs_path)
    if mime_type in XSS_SAFE_MIMETYPES or reason == "allowed":
        media_type = mime_type or "application/octet-stream"
        content_disposition_type = "inline"
    else:
        media_type = "application/octet-stream"
        content_disposition_type = "attachment"

    range_val = request.headers.get("Range", "").strip()
    if range_val.startswith("bytes=") and "-" in range_val:
        range_val = range_val[6:]
        start, end = range_val.split("-")
        if start.isnumeric() and end.isnumeric():
            from gradio import ranged_response  # type: ignore

            start = int(start)
            end = int(end)
            headers = dict(request.headers)
            headers["Content-Disposition"] = content_disposition_type
            headers["Content-Type"] = media_type
            return ranged_response.RangedFileResponse(
                abs_path,
                ranged_response.OpenRange(start, end),
                headers,
                stat_result=os.stat(abs_path),
            )

    return FileResponse(
        abs_path,
        headers={"Accept-Ranges": "bytes"},
        content_disposition_type=content_disposition_type,
        media_type=media_type,
        filename=abs_path.name,
    )


async def upload_fn(
    request: StarletteRequest,
    upload_dir,
    max_file_size,
    upload_id,
    force_move: bool = True,
    upload_progress: FileUploadProgress | None = None,
):
    content_type_header = request.headers.get("Content-Type")
    content_type: bytes
    content_type, _ = parse_options_header(content_type_header or "")
    if content_type != b"multipart/form-data":
        raise HTTPException(status_code=400, detail="Invalid content type.")

    Path(upload_dir).mkdir(exist_ok=True, parents=True)
    if upload_id and upload_progress:
        upload_progress.track(upload_id)

    multipart_parser = GradioMultiPartParser(
        request.headers,
        request.stream(),
        max_files=1000,
        max_fields=1000,
        upload_dir=upload_dir,
        max_file_size=max_file_size,
        upload_id=upload_id,
        upload_progress=upload_progress,
    )
    form = await multipart_parser.parse()

    output_files = []
    files_to_copy = []
    locations = []
    for temp_file in form.getlist("files"):
        if not isinstance(temp_file, GradioUploadFile):
            raise TypeError("File is not an instance of GradioUploadFile")
        if temp_file.filename:
            file_name = Path(temp_file.filename).name
            name = client_utils.strip_invalid_filename_characters(file_name)
        else:
            name = f"tmp{secrets.token_hex(5)}"
        directory = Path(upload_dir) / temp_file.sha.hexdigest()
        directory.mkdir(exist_ok=True, parents=True)
        try:
            dest = utils.safe_join(
                DeveloperPath(str(directory)), UserProvidedPath(name)
            )
        except InvalidPathError as err:
            raise HTTPException(
                status_code=400, detail=f"Invalid file name: {name}"
            ) from err
        temp_file.file.close()
        try:
            os.rename(temp_file.file.name, dest)
        except OSError:
            if force_move:
                import shutil

                shutil.move(temp_file.file.name, dest)
            else:
                files_to_copy.append(temp_file.file.name)
                locations.append(dest)
        output_files.append(dest)

    return output_files, files_to_copy, locations
