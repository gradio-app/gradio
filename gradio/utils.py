"""Utility helpers shared across Gradio."""

import asyncio
import copy
import dataclasses
import functools
import hashlib
import importlib
import importlib.metadata
import importlib.resources
import inspect
import json
import math
import numbers
import os
import pickle as pkl
import pkgutil
import posixpath
import re
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import typing
import urllib.parse
import uuid
import warnings
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import (
    Awaitable,
    Callable,
    Hashable,
    Iterator,
    MutableMapping,
    Sequence,
)
from contextlib import AbstractContextManager, ExitStack, contextmanager
from contextvars import ContextVar
from functools import wraps
from io import BytesIO
from pathlib import Path
from types import ModuleType, NoneType
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    Optional,
    ParamSpec,
    TypeVar,
    get_args,
    get_origin,
)

import anyio
import gradio_client.utils as client_utils
import httpx2
import orjson
from gradio_client.documentation import document
from gradio_client.exceptions import AppError
from packaging import version

import gradio
from gradio import themes
from gradio.context import get_blocks_context
from gradio.data_classes import (
    BlocksConfigDict,
    DeveloperPath,
    FileData,
    UserProvidedPath,
)
from gradio.exceptions import Error, InvalidPathError
from gradio.themes import Default as DefaultTheme
from gradio.themes import ThemeClass as Theme

if TYPE_CHECKING:  # Only import for type checking (is False at runtime).
    from gradio_components.button import Button

    from gradio.blocks import BlockContext, Blocks
    from gradio.components.base import Component
    from gradio.routes import App, Request
    from gradio.state_holder import SessionState

P = ParamSpec("P")
T = TypeVar("T")

BUILT_IN_THEMES: dict[str, Theme] = {  # type: ignore
    t.name: t
    for t in [
        themes.Base(),
        themes.Default(),
        themes.Monochrome(),
        themes.Soft(),
        themes.Glass(),
        themes.Origin(),
        themes.Citrus(),
        themes.Ocean(),
        themes.Mario(),
    ]
}


def get_package_version() -> str:
    try:
        package_json_data = (
            pkgutil.get_data(__name__, "package.json").decode("utf-8").strip()  # type: ignore
        )
        package_data = json.loads(package_json_data)
        version = package_data.get("version", "")
        return version
    except Exception:
        return ""


class DynamicBoolean(int):
    def __init__(self, value: int):
        self.value = bool(value)

    def __bool__(self):
        return self.value

    def set(self, value: int):
        self.value = bool(value)


NO_RELOAD = DynamicBoolean(True)


class BaseReloader(ABC):
    @property
    @abstractmethod
    def running_app(self) -> "App":
        pass

    def get_attribute(self, attr: str, demo) -> Any:
        if (
            hasattr(demo, f"_deprecated_{attr}")
            and getattr(demo, f"_deprecated_{attr}") is not None
        ):
            return getattr(demo, f"_deprecated_{attr}")
        elif hasattr(demo, attr) and getattr(demo, attr) is not None:
            return getattr(demo, attr)
        else:
            return getattr(self.running_app.blocks, attr)

    def swap_blocks(self, demo: "Blocks"):
        assert self.running_app.blocks  # noqa: S101
        # Copy over the blocks to get new components and events but
        # not a new queue
        demo._queue = self.running_app.blocks._queue
        if demo._queue is not None:
            demo._queue.blocks = demo
        demo.app = self.running_app
        demo.has_launched = True
        demo.max_file_size = self.running_app.blocks.max_file_size
        demo.is_running = True
        # Carry over streaming state so that generators that were running
        # when the app was reloaded continue to send diffs, not full values
        demo.pending_streams = self.running_app.blocks.pending_streams
        demo.pending_diff_streams = self.running_app.blocks.pending_diff_streams
        demo._stream_run_ids = self.running_app.blocks._stream_run_ids
        demo.allowed_paths = self.running_app.blocks.allowed_paths
        demo.blocked_paths = self.running_app.blocks.blocked_paths

        demo.theme = self.get_attribute("theme", demo)
        demo.css = self.get_attribute("css", demo)
        demo.css_paths = self.get_attribute("css_paths", demo)
        demo.js = self.get_attribute("js", demo)
        demo.head = self.get_attribute("head", demo)
        demo.head_paths = self.get_attribute("head_paths", demo)
        demo.server = self.get_attribute("server", demo)
        demo._set_html_css_theme_variables()
        self.running_app.api_info = None
        self.running_app.all_app_info = None
        self.running_app.page_api_info.clear()
        self.running_app.state_holder.set_blocks(demo)
        for session in self.running_app.state_holder.session_data.values():
            session.blocks_config = copy.copy(demo.default_config)
        self.running_app.blocks = demo
        reassign_pending_event_fns(demo)


class ServerReloader(BaseReloader):
    @property
    @abstractmethod
    def stop_event(self) -> threading.Event:
        pass

    def stop(self) -> None:
        self.stop_event.set()

    def get_demo_name(self, module: ModuleType, default_name: str) -> str:
        def log(*args):
            print("GRADIO_HOT_RELOAD:", *args)

        if (demo := self.running_app.blocks) is None:
            log("Unexpected undefined blocks in launching app")
            return default_name
        if default_name:
            target = module.__dict__.get(default_name)
            if target is not demo and target is not self.running_app:
                log(f"'{default_name}' in {module.__name__} is not the launched demo")
            return default_name
        for name, value in module.__dict__.copy().items():
            if value is demo or value is self.running_app:
                if name != "demo":
                    log(f"Using '{name}' for demo name")
                return name
        log(f"Launching demo not found in {module.__name__}. Using 'demo'")
        return "demo"

    def resolve_blocks(self, target: Any) -> "Blocks | None":
        from gradio.server import Server

        if isinstance(target, Server):
            if target is self.running_app:
                return self.running_app.blocks
            return (
                target.blocks if target.blocks is not None else target._build_blocks()
            )
        return target

    def swap_server_routes(self, server: Any) -> None:
        from gradio.server import Server

        if (
            not isinstance(server, Server)
            or server is self.running_app
            or not isinstance(self.running_app, Server)
        ):
            return
        user_route_count = getattr(self.running_app, "_user_route_count", None)
        if user_route_count is None:
            return
        server._check_static_mounts()
        new_routes = list(server.router.routes)
        start = server._docs_start
        new_routes[start : start + len(server._docs_routes)] = (
            self.running_app._docs_routes
        )
        self.running_app.router.routes[:user_route_count] = new_routes
        self.running_app._user_route_count = len(new_routes)
        self.running_app.openapi_schema = None


class SpacesReloader(ServerReloader):
    def __init__(
        self,
        app: "App",
        watch_dirs: list[str],
        watch_module: ModuleType,
        stop_event: threading.Event,
        demo_name: str,
    ):
        from gradio.cli.commands.reload import reload_thread

        self.app = app
        self.demo_name = self.get_demo_name(watch_module, demo_name)
        self.watch_dirs = watch_dirs
        self.watch_module = watch_module
        self.reload_thread = reload_thread
        self._stop_event = stop_event

    @property
    def running_app(self) -> "App":
        return self.app

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_event

    def prerun(self, *_args, **_kwargs):
        NO_RELOAD.set(False)
        self.reload_thread.running_reload = True

    def postrun(self, *_args, **_kwargs):
        NO_RELOAD.set(True)
        target = getattr(self.watch_module, self.demo_name)
        demo = self.resolve_blocks(target)
        if demo is not None and demo is not self.running_app.blocks:
            self.swap_server_routes(target)
            self.swap_blocks(demo)
            return True
        return False

    def swap_blocks(self, demo: "Blocks"):
        super().swap_blocks(demo)
        demo.config = demo.get_config_file()


class SourceFileReloader(ServerReloader):
    def __init__(
        self,
        app: "App",
        watch_dirs: list[str],
        watch_module_name: str,
        demo_file: str,
        watch_module: ModuleType,
        stop_event: threading.Event,
        demo_name: str,
        encoding="utf-8",
    ) -> None:
        super().__init__()
        self.app = app
        self.watch_dirs = watch_dirs
        self.watch_module_name = watch_module_name
        self._stop_event = stop_event
        self.demo_name = self.get_demo_name(watch_module, demo_name)
        print("Watching demo:", self.demo_name)
        self.demo_file = Path(demo_file)
        self.watch_module = watch_module
        self.encoding = encoding

    @property
    def running_app(self) -> "App":
        return self.app

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_event

    def should_watch(self) -> bool:
        return not self.stop_event.is_set()

    def alert_change(self, change_type: Literal["reload", "error"] = "reload"):
        self.app.change_type = change_type
        self.app.change_count += 1

    def swap_blocks(self, demo: "Blocks"):
        old_blocks = self.running_app.blocks
        super().swap_blocks(demo)
        if old_blocks:
            reassign_keys(old_blocks, demo)
        demo.config = demo.get_config_file()
        self.alert_change("reload")


def watchfn_spaces(reloader: SpacesReloader):
    try:
        spaces_version = importlib.metadata.version("spaces")
    except importlib.metadata.PackageNotFoundError:
        raise RuntimeError(
            "`spaces` package is required to run hot-reloading in Spaces"
        ) from None

    min_version = version.parse("0.43.0")
    if version.parse(spaces_version) < min_version:
        raise RuntimeError(f"Spaces hot-reloading requires `spaces>{min_version}`")

    from spaces.reloading import (  # noqa: I001
        start_reload_server,
    )

    start_reload_server(
        prerun=reloader.prerun,
        postrun=reloader.postrun,
        stop_event=reloader.stop_event,
    )


def watchfn(reloader: SourceFileReloader) -> None:
    """Watch python files in a given module.

    get_changes is taken from uvicorn's default file watcher.
    """

    # The thread running watchfn will be the thread reloading
    # the app. So we need to modify this thread_data attr here
    # so that subsequent calls to reload don't launch the app
    from gradio.cli.commands.reload import reload_thread

    NO_RELOAD.set(False)

    reload_thread.running_reload = True

    def get_changes() -> Path | None:
        for file in iter_py_files():
            try:
                mtime = file.stat().st_mtime
            except OSError:  # pragma: nocover
                continue

            old_time = mtimes.get(file)
            if old_time is None:
                mtimes[file] = mtime
                continue
            elif mtime > old_time:
                return file
        return None

    def iter_py_files() -> Iterator[Path]:
        for reload_dir in reload_dirs:
            for path in list(reload_dir.rglob("*.py")):
                yield path.resolve()
            for path in list(reload_dir.rglob("*.css")):
                yield path.resolve()

    reload_dirs = [Path(dir_) for dir_ in reloader.watch_dirs]
    import sys

    site_packages_dirs = [Path(p).resolve() for p in site.getsitepackages()]

    def is_in_watch_dirs_and_not_sitepackages(file_path):
        if not file_path:
            return False
        try:
            file_path = Path(file_path).resolve()
        except Exception:
            return False
        in_watch = any(file_path.is_relative_to(watch_dir) for watch_dir in reload_dirs)
        in_sitepkg = any(
            file_path.is_relative_to(site_dir) for site_dir in site_packages_dirs
        )
        return in_watch and not in_sitepkg

    for dir_ in reload_dirs:
        sys.path.insert(0, str(dir_))

    mtimes = {}
    # Need to import the module in this thread so that the
    # module is available in the namespace of this thread
    module = reloader.watch_module
    no_reload_source_code = Path(str(reloader.demo_file)).read_text(
        encoding=reloader.encoding
    )
    # Reset the context to id 0 so that the loaded module is the same as the original
    # See https://github.com/gradio-app/gradio/issues/10253
    from gradio.context import Context

    Context.id = 0
    exec(no_reload_source_code, module.__dict__)
    # After re-executing the module, ensure Context.id is higher than all
    # existing block IDs. When child modules (e.g., pages in a multi-page app)
    # are already imported and not re-executed, their blocks retain their
    # original IDs. Without this adjustment, dynamically created blocks
    # (e.g., from gr.render) may receive IDs that collide with existing blocks,
    # causing DuplicateBlockError.
    # See https://github.com/gradio-app/gradio/issues/12078
    target = getattr(module, reloader.demo_name, None)
    demo = reloader.resolve_blocks(target)
    if demo is not None and hasattr(demo, "blocks") and demo.blocks:
        Context.id = max(Context.id, max(demo.blocks.keys()) + 1)
    sys.modules[reloader.watch_module_name] = module

    while reloader.should_watch():
        changed = get_changes()
        if changed:
            print(f"Changes detected in: {changed}")
            try:
                # Remove all modules whose __file__ is in any of the watch_dirs but not in site-packages
                # Also skip gradio.cli.commands.reload to avoid resetting the reload_thread variable
                for modname, mod in list(sys.modules.items()):
                    file = getattr(mod, "__file__", None)
                    if (
                        file
                        and is_in_watch_dirs_and_not_sitepackages(file)
                        and modname
                        not in {
                            "gradio.cli.commands.reload",
                            "gradio.utils",
                            "gradio.context",
                        }
                    ):
                        del sys.modules[modname]

                NO_RELOAD.set(False)
                # Remove the gr.no_reload code blocks and exec in the new module's dict
                no_reload_source_code = Path(str(reloader.demo_file)).read_text(
                    encoding=reloader.encoding
                )
                exec(no_reload_source_code, module.__dict__)

                target = getattr(module, reloader.demo_name)
                demo = reloader.resolve_blocks(target)
                if demo is None:
                    raise RuntimeError(
                        f"Reloaded '{reloader.demo_name}' has no Blocks to swap."
                    )
                reloader.swap_server_routes(target)
                reloader.swap_blocks(demo)
                mtimes = {}
            except Exception as error:
                print(
                    f"Reloading {reloader.watch_module_name} failed with the following exception: "
                )
                if not isinstance(error, Error) or error.print_exception:
                    traceback.print_exc()
                mtimes = {}
                reloader.alert_change("error")
                reloader.app.reload_error_message = traceback.format_exc()
                continue
        time.sleep(0.05)


def deep_equal(a: Any, b: Any) -> bool:
    """
    Deep equality check for component values.

    Prefer orjson for performance and compatibility with numpy arrays/dataframes/torch tensors.
    If objects are not serializable by orjson, fall back to regular equality check.
    """

    def _serialize(a: Any) -> bytes:
        return orjson.dumps(
            a,
            option=orjson.OPT_SERIALIZE_NUMPY | orjson.OPT_PASSTHROUGH_DATETIME,
        )

    try:
        return _serialize(a) == _serialize(b)
    except TypeError:
        try:
            return a == b
        except Exception:
            return False


def reassign_pending_event_fns(new_blocks: "Blocks"):
    """
    Points pending and in-progress queue events at the corresponding BlockFunction
    objects of the newly-loaded app (matched by api_name) so that events that were
    running when the app was hot-reloaded continue to work against the new config.
    See https://github.com/gradio-app/gradio/issues/8712.
    """
    queue = new_blocks._queue
    if queue is None:
        return
    new_fns_by_api_name = {
        fn.api_name: fn
        for fn in new_blocks.default_config.fns.values()
        if fn.api_name is not None
    }

    def all_events():
        # Snapshot each collection: reload runs on a watcher thread while the
        # server's event loop mutates these queue structures concurrently.
        for job in list(queue.active_jobs):
            if job:
                yield from job
        for event_queue in list(queue.event_queue_per_concurrency_id.values()):
            yield from list(event_queue.queue)
        yield from list(queue.event_ids_to_events.values())

    for event in all_events():
        fn = getattr(event, "fn", None)
        if fn is None:
            continue
        new_fn = new_fns_by_api_name.get(fn.api_name)
        if new_fn is not None and new_fn.connection == fn.connection:
            event.fn = new_fn


def reassign_keys(old_blocks: "Blocks", new_blocks: "Blocks"):
    from gradio.blocks import Block, BlockContext

    new_keys = [
        block.key for block in new_blocks.blocks.values() if block.key is not None
    ]

    def reassign_context_keys(
        old_block: Block | None,
        new_block: Block,
    ):
        same_block_type = old_block.__class__.__name__ == new_block.__class__.__name__
        if new_block.key is None:
            if (
                same_block_type
                and old_block is not None
                and old_block.key not in new_keys
                and deep_equal(
                    getattr(old_block, "value", None),
                    getattr(new_block, "value", None),
                )
            ):
                new_block.key = old_block.key
            else:
                new_block.key = f"__{new_block._id}__"

        if isinstance(new_block, BlockContext) and same_block_type:
            for i, new_block_child in enumerate(new_block.children):
                old_children = getattr(old_block, "children", [])
                old_block_child = old_children[i] if i < len(old_children) else None
                reassign_context_keys(old_block_child, new_block_child)

    reassign_context_keys(old_blocks, new_blocks)


def colab_check() -> bool:
    """
    Check if interface is launching from Google Colab
    :return is_colab (bool): True or False
    """
    is_colab = False
    try:  # Check if running interactively using ipython.
        from IPython.core.getipython import get_ipython

        from_ipynb = get_ipython()
        if "google.colab" in str(from_ipynb):
            is_colab = True
    except (ImportError, NameError):
        pass
    return is_colab


def get_browser_streams() -> Literal["auto", "per_event", "per_session"]:
    """
    How browsers receive queued events' messages, from GRADIO_BROWSER_STREAMS:
    "per_event" (sse_v4, one request per event), "per_session" (the session's
    shared stream), or "auto", which uses per_event when the browser speaks
    HTTP/2 or later to the app and per_session on HTTP/1.1.
    """
    modes: dict[str, Literal["auto", "per_event", "per_session"]] = {
        "auto": "auto",
        "per_event": "per_event",
        "per_session": "per_session",
    }
    value = os.environ.get("GRADIO_BROWSER_STREAMS", "auto").strip().lower()
    mode = modes.get(value)
    if mode is None:
        warnings.warn(
            f"Ignoring GRADIO_BROWSER_STREAMS={value!r}: expected 'auto', "
            "'per_event' or 'per_session'."
        )
        return "auto"
    return mode


def is_hosted_notebook() -> bool:
    """
    Check if Gradio app is launching from a hosted notebook such as Kaggle or Sagemaker.
    """
    return bool(
        os.environ.get("KAGGLE_KERNEL_RUN_TYPE")
        or os.path.exists("/home/ec2-user/SageMaker")
    )


def ipython_check() -> bool:
    """
    Check if interface is launching from iPython (not colab)
    :return is_ipython (bool): True or False
    """
    is_ipython = False
    try:  # Check if running interactively using ipython.
        from IPython.core.getipython import get_ipython

        if get_ipython() is not None:
            is_ipython = True
    except (ImportError, NameError):
        pass
    return is_ipython


def get_space() -> str | None:
    if os.getenv("SYSTEM") == "spaces":
        return os.getenv("SPACE_ID")
    return None


def is_zero_gpu_space() -> bool:
    return os.getenv("SPACES_ZERO_GPU") in ("1", "true")


def get_theme(theme: Theme | str | None) -> Theme:
    if theme is None:
        theme = DefaultTheme()
    elif isinstance(theme, str):
        if theme.lower() in BUILT_IN_THEMES:
            theme = BUILT_IN_THEMES[theme.lower()]
        else:
            try:
                theme = Theme.from_hub(theme)
            except Exception as e:
                warnings.warn(f"Cannot load {theme}. Caught Exception: {str(e)}")
                theme = DefaultTheme()
    return theme


def download_if_url(article: str) -> str:
    try:
        result = urllib.parse.urlparse(article)
        is_url = all([result.scheme, result.netloc, result.path])
        is_url = is_url and result.scheme in ["http", "https"]
    except ValueError:
        is_url = False

    if not is_url:
        return article

    try:
        response = httpx2.get(article, timeout=3)
        if response.status_code == httpx2.codes.OK:  # pylint: disable=no-member
            article = response.text
    except (httpx2.InvalidURL, httpx2.RequestError, httpx2.TimeoutException):
        pass

    return article


HASH_SEED_PATH = os.path.join(os.path.dirname(gradio.__file__), "hash_seed.txt")


def get_hash_seed() -> str:
    try:
        if os.path.exists(HASH_SEED_PATH):
            with open(HASH_SEED_PATH) as j:
                return j.read().strip()
        else:
            with open(HASH_SEED_PATH, "w") as j:
                seed = uuid.uuid4().hex
                j.write(seed)
                return seed
    except Exception:
        return uuid.uuid4().hex


def get_default_args(func: Callable) -> list[Any]:
    signature = inspect.signature(func)
    return [
        v.default if v.default is not inspect.Parameter.empty else None
        for v in signature.parameters.values()
    ]


def safe_deepcopy(obj: Any) -> Any:
    try:
        return copy.deepcopy(obj)
    except Exception:
        if isinstance(obj, dict):
            return {
                safe_deepcopy(key): safe_deepcopy(value) for key, value in obj.items()
            }
        elif isinstance(obj, list):
            return [safe_deepcopy(item) for item in obj]
        elif isinstance(obj, tuple):
            return tuple(safe_deepcopy(item) for item in obj)
        elif isinstance(obj, set):
            return {safe_deepcopy(item) for item in obj}
        else:
            return copy.copy(obj)


def assert_configs_are_equivalent_besides_ids(
    config1: BlocksConfigDict, config2: BlocksConfigDict, root_keys: tuple = ("mode",)
):
    """Allows you to test if two different Blocks configs produce the same demo.

    Parameters:
    config1 (dict): nested dict with config from the first Blocks instance
    config2 (dict): nested dict with config from the second Blocks instance
    root_keys (Tuple): an interable consisting of which keys to test for equivalence at
        the root level of the config. By default, only "mode" is tested,
        so keys like "version" are ignored.
    """
    config1 = copy.deepcopy(config1)
    config2 = copy.deepcopy(config2)
    config1 = json.loads(json.dumps(config1))  # convert tuples to lists
    config2 = json.loads(json.dumps(config2))

    for key in root_keys:
        if config1[key] != config2[key]:
            raise ValueError(f"Configs have different: {key}")

    if len(config1["components"]) != len(config2["components"]):
        raise ValueError("# of components are different")

    def assert_same_components(config1_id, config2_id):
        c1 = list(filter(lambda c: c["id"] == config1_id, config1["components"]))
        if len(c1) == 0:
            raise ValueError(f"Could not find component with id {config1_id}")
        c1 = c1[0]
        c2 = list(filter(lambda c: c["id"] == config2_id, config2["components"]))
        if len(c2) == 0:
            raise ValueError(f"Could not find component with id {config2_id}")
        c2 = c2[0]
        c1 = copy.deepcopy(c1)
        c1.pop("id")
        c2 = copy.deepcopy(c2)
        c2.pop("id")
        if c1 != c2:
            raise ValueError(f"{c1} does not match {c2}")

    def same_children_recursive(children1, chidren2):
        for child1, child2 in zip(children1, chidren2, strict=False):
            assert_same_components(child1["id"], child2["id"])
            if "children" in child1 or "children" in child2:
                same_children_recursive(child1["children"], child2["children"])

    if "layout" in config1:
        if "layout" not in config2:
            raise ValueError(
                "The first config has a layout key, but the second does not"
            )
        children1 = config1["layout"].get("children", [])
        children2 = config2["layout"].get("children", [])
        same_children_recursive(children1, children2)

    if "dependencies" in config1:
        if "dependencies" not in config2:
            raise ValueError(
                "The first config has a dependencies key, but the second does not"
            )
        for d1, d2 in zip(
            config1["dependencies"], config2["dependencies"], strict=False
        ):
            for t1, t2 in zip(d1.pop("targets"), d2.pop("targets"), strict=False):
                # Steps chained with .then() / .success() have no target component
                if t1[0] is None or t2[0] is None:
                    if t1 != t2:
                        raise ValueError(f"{t1} does not match {t2}")
                    continue
                assert_same_components(t1[0], t2[0])
            for i1, i2 in zip(d1.pop("inputs"), d2.pop("inputs"), strict=False):
                assert_same_components(i1, i2)
            for o1, o2 in zip(d1.pop("outputs"), d2.pop("outputs"), strict=False):
                assert_same_components(o1, o2)
            if d1 != d2:
                raise ValueError(f"{d1} does not match {d2}")

    return True


def delete_none(
    _dict: dict, skip_value: bool = False, skip_props: list[str] | None = None
) -> dict:
    """
    Delete keys whose values are None from a dictionary
    """
    skip_props = [] if skip_props is None else skip_props
    for key, value in list(_dict.items()):
        if key in skip_props:
            continue
        if skip_value and key == "value":
            continue
        elif value is None:
            del _dict[key]
    return _dict


def resolve_singleton(_list: list[Any] | Any) -> Any:
    if len(_list) == 1:
        return _list[0]
    else:
        return _list


def get_all_components() -> "list[type[Component] | type[BlockContext]]":
    import gradio as gr

    classes_to_check = (
        gr.components.Component.__subclasses__()
        + gr.blocks.BlockContext.__subclasses__()
    )
    subclasses = []
    seen = set()

    while classes_to_check:
        subclass = classes_to_check.pop()
        if subclass in seen:
            continue
        seen.add(subclass)
        classes_to_check.extend(subclass.__subclasses__())
        subclasses.append(subclass)
    return [
        c
        for c in subclasses
        if c.__name__
        not in [
            "ChatInterface",
            "Interface",
            "Blocks",
            "TabbedInterface",
            "Workflow",
            "NativePlot",
            "SketchBox",
        ]
    ]


def core_gradio_components():
    return [
        class_
        for class_ in get_all_components()
        if class_.__module__.startswith(("gradio.", "gradio_components."))
    ]


def component_or_layout_class(cls_name: str) -> "type[Component] | type[BlockContext]":
    """
    Returns the component, template, or layout class with the given class name, or
    raises a ValueError if not found.

    Parameters:
    cls_name (str): lower-case string class name of a component
    Returns:
    cls: the component class
    """
    import gradio.components as components_module
    from gradio import _components_package
    from gradio.components.base import Component

    modules = [components_module]
    if _components_package.is_installed():
        # Importing it defines every built-in component, so that each is found below
        modules.append(_components_package.require("this component"))

    components = {c.__name__.lower(): c for c in get_all_components()}
    # add aliases such as 'text'
    for module in modules:
        for name, cls in module.__dict__.items():
            if isinstance(cls, type) and issubclass(cls, Component):
                components[name.lower()] = cls

    if cls_name.replace("_", "") in components:
        return components[cls_name.replace("_", "")]

    if not _components_package.is_installed():
        raise _components_package.not_installed_error(f"the {cls_name!r} component")

    raise ValueError(
        f"No such component or layout: {cls_name}. "
        "It is possible it is a custom component, "
        "in which case make sure it is installed and imported in your python session."
    )


def run_coro_in_background(func: Callable, *args, **kwargs):
    """
    Runs coroutines in background.

    Warning, be careful to not use this function in other than FastAPI scope, because the event_loop has not started yet.
    You can use it in any scope reached by FastAPI app.

    correct scope examples: endpoints in routes, Blocks.process_api
    incorrect scope examples: Blocks.launch

    Use startup_events in routes.py if you need to run a coro in background in Blocks.launch().


    Example:
        utils.run_coro_in_background(fn, *args, **kwargs)

    Args:
        func:
        *args:
        **kwargs:

    Returns:

    """
    event_loop = asyncio.get_event_loop()
    return event_loop.create_task(func(*args, **kwargs))


def run_sync_iterator_async(iterator):
    """Helper for yielding StopAsyncIteration from sync iterators."""
    try:
        return next(iterator)
    except StopIteration:
        # raise a ValueError here because co-routines can't raise StopIteration themselves
        raise StopAsyncIteration() from None


class SyncToAsyncIterator:
    """Treat a synchronous iterator as async one."""

    def __init__(self, iterator, limiter) -> None:
        self.iterator = iterator
        self.limiter = limiter

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await anyio.to_thread.run_sync(
            run_sync_iterator_async, self.iterator, limiter=self.limiter
        )

    async def aclose(self, timeout=60.0, retry_interval=0.05):
        start = time.monotonic()
        while True:
            try:
                self.iterator.close()
                break
            except ValueError as e:
                if "already executing" in str(e) and time.monotonic() - start < timeout:
                    await asyncio.sleep(retry_interval)
                else:
                    raise


async def async_iteration(iterator):
    return await anext(iterator)


def is_generator_function(fn: Any) -> bool:
    return inspect.isgeneratorfunction(fn) or inspect.isasyncgenfunction(fn)


def check_stream_generator(fn: Callable) -> None:
    """A generator function given to `.stream()` gets the inputs' values with
    `send()`, so it is called with the special parameters only (gr.Request and
    the like)."""
    name = getattr(fn, "__name__", "The function")
    if hasattr(fn, "cache"):
        raise ValueError(
            f"{name}() is a generator that the stream sends values to, so its "
            "outputs depend on what it was sent before and gr.cache cannot "
            "cache them."
        )
    takes = [p.name for p in get_positional_input_parameters(fn)]
    # *args would take them as well, and fail on the first value
    takes += [
        f"*{p.name}"
        for p in inspect.signature(fn).parameters.values()
        if p.kind is p.VAR_POSITIONAL
    ]
    if takes:
        raise ValueError(
            f"{name}() is a generator, so the stream sends it the inputs' values "
            "with send() (`value = yield output`) instead of passing them as "
            f"arguments, but it takes {', '.join(takes)}. Remove those "
            "parameters, or make it a plain function that returns its outputs."
        )


class StreamGenerator:
    """
    The generator of one stream whose function is a generator: each value the
    stream sends goes in with `send()`, and what the generator yields next is
    the output for it. The generator is created and started on the first value,
    so that a `@spaces.GPU` one gets its GPU when the stream starts, and what
    it yields first is dropped: nothing has been sent yet that it answers.

    Steps never overlap, and closing waits for a running step, since a
    generator cannot be closed while it runs. A sync generator runs in a worker
    thread (`run_in_thread`), an async one on the loop. `step()` returns
    `ENDED` once the generator has returned or the stream has closed it.
    """

    ENDED: Any = object()

    def __init__(
        self,
        create: Callable[[], Any],
        is_async: bool,
        run_in_thread: Callable[..., Awaitable[Any]] | None = None,
    ) -> None:
        self.create = create
        self.is_async = is_async
        self.run_in_thread = run_in_thread or anyio.to_thread.run_sync
        self.generator: Any = None
        self.done = False
        # What it yielded for the last value sent, which its stream's
        # completion shows again once it returns (see Blocks)
        self.last: Any = None
        # A sync generator's steps run in threads, an async one's on the loop
        self.thread_lock = threading.Lock()
        self.loop_lock: asyncio.Lock | None = None

    def step_sync(self, value: Any) -> Any:
        """One step of a sync generator, in the calling thread."""
        with self.thread_lock:
            if self.done:
                return self.ENDED
            try:
                if self.generator is None:
                    self.generator = self.create()
                    next(self.generator)
                return self.generator.send(value)
            except StopIteration:
                self.done = True
                return self.ENDED
            except BaseException:
                self.done = True
                raise

    async def step(self, value: Any) -> Any:
        if not self.is_async:
            return await self.run_in_thread(self.step_sync, value)
        if self.loop_lock is None:
            self.loop_lock = asyncio.Lock()
        async with self.loop_lock:
            if self.done:
                return self.ENDED
            try:
                if self.generator is None:
                    self.generator = self.create()
                    await anext(self.generator)
                return await self.generator.asend(value)
            except StopAsyncIteration:
                self.done = True
                return self.ENDED
            except BaseException:
                self.done = True
                raise

    def close_sync(self) -> None:
        """Closes a sync generator, after the step that is running, if any."""
        with self.thread_lock:
            self.done = True
            if self.generator is not None:
                self.generator.close()

    async def aclose(self) -> None:
        if not self.is_async:
            await self.run_in_thread(self.close_sync)
            return
        if self.loop_lock is None:
            self.loop_lock = asyncio.Lock()
        async with self.loop_lock:
            self.done = True
            if self.generator is not None:
                await self.generator.aclose()


@contextmanager
def set_directory(path: Path | str):
    """Context manager that sets the working directory to the given path."""
    origin = Path().absolute()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(origin)


@contextmanager
def no_raise_exception():
    """Context manager that suppresses exceptions."""
    try:
        yield
    except Exception:
        pass


def sanitize_value_for_csv(value: str | float) -> str | float:
    """
    Sanitizes a value that is being written to a CSV file to prevent CSV injection attacks.
    Reference: https://owasp.org/www-community/attacks/CSV_Injection
    """
    # Numbers are always safe in CSV context
    if isinstance(value, (float, int)):
        return value

    # Coerce non-strings (e.g. tuples) to string defensively
    if not isinstance(value, str):
        value = str(value)

    # Special handling for JSON-like values
    if value.startswith(("{", "[")):
        try:
            parsed = json.loads(value)
            # Return normalized, safe JSON
            return json.dumps(parsed)
        except (json.JSONDecodeError, ValueError, TypeError):
            # Not valid JSON → treat as normal string
            pass

    # Typical CSV injection protection
    unsafe_prefixes = ["=", "+", "-", "@", "\t", "\n"]
    unsafe_sequences = [",=", ",+", ",-", ",@", ",\t", ",\n"]

    # If starts with any unsafe prefix or contains an unsafe sequence
    if any(value.startswith(prefix) for prefix in unsafe_prefixes) or any(
        sequence in value for sequence in unsafe_sequences
    ):
        return f"'{value}"

    return value


def sanitize_list_for_csv(values: list[Any]) -> list[Any]:
    """
    Sanitizes a list of values (or a list of list of values) that is being written to a
    CSV file to prevent CSV injection attacks.
    """
    sanitized_values = []
    for value in values:
        if isinstance(value, list):
            sanitized_value = [sanitize_value_for_csv(v) for v in value]
            sanitized_values.append(sanitized_value)
        else:
            sanitized_value = sanitize_value_for_csv(value)
            sanitized_values.append(sanitized_value)
    return sanitized_values


def parse_escaped_json(payload: Any) -> Any:
    """
    Parses a JSON value read back from a flagging or example-cache CSV file,
    tolerating the CSV-injection escape character ("'") that
    sanitize_value_for_csv() prepends to values starting with "-", such as
    negative numbers (see issue #13591).
    """
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        if isinstance(payload, str) and payload.startswith("'"):
            return json.loads(payload[1:])
        raise


def append_unique_suffix(name: str, list_of_names: list[str]):
    """Appends a numerical suffix to `name` so that it does not appear in `list_of_names`."""
    set_of_names: set[str] = set(list_of_names)  # for O(1) lookup
    if name not in set_of_names:
        return name
    else:
        suffix_counter = 1
        new_name = f"{name}_{suffix_counter}"
        while new_name in set_of_names:
            suffix_counter += 1
            new_name = f"{name}_{suffix_counter}"
        return new_name


def validate_url(possible_url: str) -> bool:
    headers = {"User-Agent": "gradio (https://gradio.app/; gradio-team@huggingface.co)"}
    try:
        head_request = httpx2.head(possible_url, headers=headers, follow_redirects=True)
        # some URLs, such as AWS S3 presigned URLs, return a 405 or a 403 for HEAD requests
        if head_request.status_code in (403, 405):
            return httpx2.get(
                possible_url, headers=headers, follow_redirects=True
            ).is_success
        return head_request.is_success
    except Exception:
        return False


def is_prop_update(val):
    return isinstance(val, dict) and "update" in val.get("__type__", "")


def function_wrapper(
    f: Callable,
    context_factory: Callable[[], AbstractContextManager],
):
    """Run each call or generator step in a fresh context, exiting before yielding."""
    if inspect.isasyncgenfunction(f):

        @functools.wraps(f)
        async def asyncgen_wrapper(*args, **kwargs):
            with context_factory():
                iterator = f(*args, **kwargs)
            # What the caller sends goes on to `f`'s generator (a .stream()
            # generator gets its values this way); next() sends None
            sent = None
            try:
                while True:
                    try:
                        with context_factory():
                            response = await iterator.asend(sent)
                    except StopAsyncIteration:
                        break
                    sent = yield response
            finally:
                with context_factory():
                    await iterator.aclose()

        return asyncgen_wrapper

    elif inspect.iscoroutinefunction(f):

        @functools.wraps(f)
        async def async_wrapper(*args, **kwargs):
            with context_factory():
                return await f(*args, **kwargs)

        return async_wrapper

    elif inspect.isgeneratorfunction(f):

        @functools.wraps(f)
        def gen_wrapper(*args, **kwargs):
            with context_factory():
                iterator = f(*args, **kwargs)
            # What the caller sends goes on to `f`'s generator (a .stream()
            # generator gets its values this way); next() sends None
            sent = None
            try:
                while True:
                    try:
                        with context_factory():
                            response = iterator.send(sent)
                    except StopIteration:
                        break
                    sent = yield response
            finally:
                with context_factory():
                    iterator.close()

        return gen_wrapper

    else:

        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            with context_factory():
                return f(*args, **kwargs)

        return wrapper


def get_function_with_locals(
    fn: Callable,
    blocks: "Blocks",
    event_id: str | None,
    in_event_listener: bool,
    request: "Request | None",
    state: "SessionState | None",
):
    def set_and_reset(stack: ExitStack, var: ContextVar[V], value: V):
        stack.callback(var.reset, var.set(value))

    @contextmanager
    def context():
        from gradio.context import LocalContext
        from gradio.zerogpu import maybe_setup_zerogpu_context

        with ExitStack() as stack:
            set_and_reset(stack, LocalContext.blocks, blocks)
            set_and_reset(stack, LocalContext.in_event_listener, in_event_listener)
            set_and_reset(stack, LocalContext.event_id, event_id)
            set_and_reset(stack, LocalContext.request, request)
            if state:
                set_and_reset(stack, LocalContext.blocks_config, state.blocks_config)
            with maybe_setup_zerogpu_context(blocks, request):
                yield

    return function_wrapper(fn, context)


async def cancel_tasks(task_ids: set[str]) -> list[str]:
    tasks = [(task, task.get_name()) for task in asyncio.all_tasks()]
    event_ids: list[str] = []
    matching_tasks = []
    for task, name in tasks:
        if "<gradio-sep>" not in name:
            continue
        task_id, event_id = name.split("<gradio-sep>")
        if task_id in task_ids:
            matching_tasks.append(task)
            event_ids.append(event_id)
            task.cancel()
    await asyncio.gather(*matching_tasks, return_exceptions=True)
    return event_ids


async def cancel_event_tasks(event_ids: set[str]) -> list[str]:
    """Cancels the queue tasks running exactly these events, and returns the ids
    of the events it cancelled. Batched runs have no task name (see
    `set_task_name`), so they are never cancelled here: they also carry other
    sessions' events."""
    matching_tasks = []
    cancelled = []
    for task in asyncio.all_tasks():
        name = task.get_name()
        if "<gradio-sep>" not in name:
            continue
        event_id = name.split("<gradio-sep>")[1]
        if event_id in event_ids:
            matching_tasks.append(task)
            cancelled.append(event_id)
            task.cancel()
    await asyncio.gather(*matching_tasks, return_exceptions=True)
    return cancelled


def set_task_name(task, session_hash: str, fn_index: int, event_id: str, batch: bool):
    if not batch:
        task.set_name(f"{session_hash}_{fn_index}<gradio-sep>{event_id}")


def get_cancelled_fn_indices(
    dependencies: list[dict[str, Any]],
) -> list[int]:
    fn_indices = []
    for dep in dependencies:
        root_block = get_blocks_context()
        if root_block:
            fn_index = next(
                i for i, d in root_block.fns.items() if d.get_config() == dep
            )
            fn_indices.append(fn_index)

    return fn_indices


def get_type_hints(fn):
    if inspect.isfunction(fn) or inspect.ismethod(fn):
        pass
    elif callable(fn):
        fn = fn.__call__
    else:
        return {}
    try:
        return typing.get_type_hints(fn)
    except (NameError, TypeError):
        return {}


def is_special_typed_parameter(name, parameter_types):
    from gradio.helpers import EventData
    from gradio.oauth import OAuthProfile, OAuthToken
    from gradio.route_utils import Header
    from gradio.routes import Request

    """Checks if parameter has a type hint designating it as a gr.Request, gr.EventData, gr.OAuthProfile or gr.OAuthToken."""
    hint = parameter_types.get(name)
    if not hint:
        return False
    is_request = hint in (Request, Optional[Request])
    is_oauth_arg = hint in (
        OAuthProfile,
        Optional[OAuthProfile],
        OAuthToken,
        Optional[OAuthToken],
        Header,
        Optional[Header],
    )
    is_event_data = inspect.isclass(hint) and issubclass(hint, EventData)
    return is_request or is_event_data or is_oauth_arg


def oauth_token_requirement(
    fn: Callable | None,
) -> Literal["required", "optional"] | None:
    """Returns "required" for `gr.OAuthToken`, "optional" for `gr.OAuthToken | None`,
    and None when `fn` never receives one."""
    from gradio.oauth import OAuthToken

    if fn is None:
        return None
    hints = get_type_hints(fn) or getattr(fn, "__annotations__", {}) or {}
    try:
        parameters = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return None
    # Iterate over parameters, not hints, which also holds the return annotation.
    for name in parameters:
        hint = hints.get(name)
        if hint is OAuthToken:
            return "required"
        # `Optional[X]` and PEP 604 `X | None` compare equal, so this covers both.
        if hint == Optional[OAuthToken]:
            return "optional"
    return None


def get_positional_parameters(fn: Callable) -> list[inspect.Parameter]:
    """
    Returns the leading positional parameters of `fn`, including the ones Gradio fills in
    itself. This is exactly the list that `helpers.special_args()` walks, so the indices
    it reports (`progress_index`, `event_data_index`, `component_prop_indices`) are
    indices into this list.
    """
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return []
    parameters = []
    for parameter in signature.parameters.values():
        if parameter.kind not in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            break
        parameters.append(parameter)
    return parameters


def get_positional_input_parameters(fn: Callable) -> list[inspect.Parameter]:
    """
    Returns the parameters of `fn`, in order, that the components in an event's `inputs`
    are passed to. This is `get_positional_parameters()` minus the ones Gradio fills in
    itself: `gr.Request`, `gr.EventData`, `gr.OAuthProfile` and `gr.OAuthToken`
    (recognized by annotation), and `gr.Progress` and `gr.Cache` (recognized by default
    value).
    """
    from gradio.caching import Cache
    from gradio.helpers import Progress

    type_hints = get_type_hints(fn)
    return [
        parameter
        for parameter in get_positional_parameters(fn)
        if not is_special_typed_parameter(parameter.name, type_hints)
        and not isinstance(parameter.default, (Progress, Cache))
    ]


def check_function_inputs_match(
    fn: Callable,
    inputs: Sequence,
    inputs_as_dict: bool,
    inputs_kwargs: dict[str, Any] | None = None,
):
    """
    Checks if the input component set matches the function
    Returns: None if valid or if the function does not have a signature (e.g. is a built in),
    or a string error message if mismatch
    """
    from gradio.caching import Cache
    from gradio.helpers import Progress

    try:
        signature = inspect.signature(fn)
    except ValueError:
        return None
    parameter_types = get_type_hints(fn)
    min_args = 0
    max_args = 0
    infinity = -1
    input_keyword_names = set(inputs_kwargs or {})
    arg_count = 1 if inputs_as_dict else len(inputs)
    # The same accounting that `special_args()` and `Blocks.call_function()` use, so that
    # the names rejected here are exactly the ones the positional inputs will fill.
    positional_input_names = {
        parameter.name for parameter in get_positional_input_parameters(fn)[:arg_count]
    }
    accepts_kwargs = False
    for name, param in signature.parameters.items():
        has_default = param.default != param.empty
        if param.kind in [param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD]:
            if not is_special_typed_parameter(name, parameter_types):
                if not has_default and name not in input_keyword_names:
                    min_args += 1
                max_args += 1
        elif param.kind == param.VAR_POSITIONAL:
            max_args = infinity
        elif param.kind == param.VAR_KEYWORD:
            accepts_kwargs = True
        elif (
            param.kind == param.KEYWORD_ONLY
            and not has_default
            and name not in input_keyword_names
        ):
            return f"Keyword-only args must have default values for function {fn}"
    positional_only_keyword_names = {
        name
        for name in input_keyword_names
        if name in signature.parameters
        and signature.parameters[name].kind == inspect.Parameter.POSITIONAL_ONLY
    }
    if positional_only_keyword_names:
        raise ValueError(
            "Positional-only arguments cannot be provided through `inputs_kwargs`: "
            f"{sorted(positional_only_keyword_names)}."
        )
    duplicate_names = input_keyword_names & positional_input_names
    if duplicate_names:
        raise ValueError(
            "Arguments cannot be provided through both `inputs` and "
            f"`inputs_kwargs`: {sorted(duplicate_names)}."
        )
    unexpected_keyword_names = input_keyword_names - signature.parameters.keys()
    if unexpected_keyword_names and not accepts_kwargs:
        raise ValueError(
            f"Unexpected keyword arguments for function {fn}: "
            f"{sorted(unexpected_keyword_names)}."
        )
    gradio_owned_keyword_names = {
        name
        for name in input_keyword_names & signature.parameters.keys()
        if is_special_typed_parameter(name, parameter_types)
        or isinstance(signature.parameters[name].default, (Progress, Cache))
    }
    if gradio_owned_keyword_names:
        raise ValueError(
            "Parameters that Gradio fills in itself (such as gr.Request, gr.EventData, "
            "gr.OAuthProfile, gr.OAuthToken, gr.Progress and gr.Cache) cannot be "
            f"provided through `inputs_kwargs`: {sorted(gradio_owned_keyword_names)}."
        )
    if min_args == max_args and max_args != arg_count:
        warnings.warn(
            f"Expected {max_args} arguments for function {fn}, received {arg_count}."
        )
    if arg_count < min_args:
        warnings.warn(
            f"Expected at least {min_args} arguments for function {fn}, received {arg_count}."
        )
    if max_args != infinity and arg_count > max_args:
        warnings.warn(
            f"Expected maximum {max_args} arguments for function {fn}, received {arg_count}."
        )


class TupleNoPrint(tuple):
    # To remove printing function return in notebook
    def __repr__(self):
        return ""

    def __str__(self):
        return ""


class MatplotlibBackendMananger:
    """Uses matplotlib's "agg" backend while a function runs. This wraps every
    call, so it switches backends only when another one is set."""

    def __enter__(self):
        self._original_backend = None
        try:
            import matplotlib
        except ImportError:
            return
        backend = matplotlib.get_backend()
        if backend.lower() != "agg":
            self._original_backend = backend
            matplotlib.use("agg")

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._original_backend is not None:
            import matplotlib

            matplotlib.use(self._original_backend)


def tex2svg(formula, *_args):
    with MatplotlibBackendMananger():
        import matplotlib.pyplot as plt

        fontsize = 20
        dpi = 300
        plt.rc("mathtext", fontset="cm")
        fig = plt.figure(figsize=(0.01, 0.01))
        fig.text(0, 0, rf"${formula}$", fontsize=fontsize)
        output = BytesIO()
        fig.savefig(
            output,
            dpi=dpi,
            transparent=True,
            format="svg",
            bbox_inches="tight",
            pad_inches=0.0,
        )
        plt.close(fig)
        output.seek(0)
        xml_code = output.read().decode("utf-8")
        svg_start = xml_code.index("<svg ")
        svg_code = xml_code[svg_start:]
        svg_code = re.sub(r"<metadata>.*<\/metadata>", "", svg_code, flags=re.DOTALL)
        svg_code = re.sub(r' width="[^"]+"', "", svg_code)
        height_match = re.search(r'height="([\d.]+)pt"', svg_code)
        if height_match:
            height = float(height_match.group(1))
            new_height = height / fontsize  # conversion from pt to em
            svg_code = re.sub(
                r'height="[\d.]+pt"', f'height="{new_height}em"', svg_code
            )
        copy_code = f"<span style='font-size: 0px'>{formula}</span>"
    return f"{copy_code}{svg_code}"


def abspath(path: str | Path) -> Path:
    return Path(os.path.abspath(str(path)))


def is_in_or_equal(path_1: str | Path, path_2: str | Path) -> bool:
    """
    True if path_1 is a descendant (i.e. located within) path_2 or if the paths are the
    same, returns False otherwise.
    Parameters:
        path_1: str or Path (to file or directory)
        path_2: str or Path (to file or directory)
    """
    path_1, path_2 = abspath(path_1).resolve(), abspath(path_2).resolve()
    try:
        path_1.relative_to(path_2)
        return True
    except ValueError:
        return False


@document()
def set_static_paths(paths: str | Path | list[str | Path]) -> None:
    """
    Set the static paths to be served by the gradio app.

    Static files are are served directly from the file system instead of being copied. They are served to users with The Content-Disposition HTTP header set to "inline"
    when sending these files to users. This indicates that the file should be displayed directly in the browser window if possible.
    This function is useful when you want to serve files that you know will not be modified during the lifetime of the gradio app (like files used in gr.Examples).
    By setting static paths, your app will launch faster and it will consume less disk space.
    Calling this function will set the static paths for all gradio applications defined in the same interpreter session until it is called again or the session ends.

    Parameters:
        paths: filepath or list of filepaths or directory names to be served by the gradio app. If it is a directory name, ALL files located within that directory will be considered static and not moved to the gradio cache. This also means that ALL files in that directory will be accessible over the network.
    Example:
        import gradio as gr

        # Paths can be a list of strings or pathlib.Path objects
        # corresponding to filenames or directories.
        gr.set_static_paths(paths=["test/test_files/"])

        # The example files and the default value of the input
        # will not be copied to the gradio cache and will be served directly.
        demo = gr.Interface(
            lambda s: s.rotate(45),
            gr.Image(value="test/test_files/cheetah1.jpg", type="pil"),
            gr.Image(),
            examples=["test/test_files/bus.png"],
        )

        demo.launch()
    """
    from gradio.data_classes import _StaticFiles

    if isinstance(paths, (str, Path)):
        paths = [Path(paths)]
    _StaticFiles.all_paths.extend([Path(p).resolve() for p in paths])


def is_static_file(file_path: Any):
    """Returns True if the file is a static file (and not moved to cache)"""
    from gradio.data_classes import _StaticFiles

    return _is_static_file(file_path, _StaticFiles.all_paths)


def _is_static_file(file_path: Any, static_files: list[Path]) -> bool:
    """
    Returns True if the file is a static file (i.e. is is in the static files list).
    """
    if not isinstance(file_path, (str, Path, FileData)):
        return False
    if isinstance(file_path, FileData):
        file_path = file_path.path
    if isinstance(file_path, str):
        file_path = Path(file_path)
        if not file_path.exists():
            return False
    return any(is_in_or_equal(file_path, static_file) for static_file in static_files)


HTML_TAG_RE = re.compile("<[^\n>]*(?:\n[^\n>]*)*>", re.DOTALL)


def remove_html_tags(raw_html: str | None) -> str:
    return re.sub(HTML_TAG_RE, "", raw_html or "")


def find_user_stack_level() -> int:
    """
    Find the first stack frame not inside Gradio.
    """
    frame = inspect.currentframe()
    n = 0
    while frame:
        fname = inspect.getfile(frame)
        if "/gradio/" not in fname.replace(os.sep, "/"):
            break
        frame = frame.f_back
        n += 1
    return n


class NamedString(str):
    """
    Subclass of str that includes a .name attribute equal to the value of the string itself. This class is used when returning
    a value from the `.preprocess()` methods of the File and UploadButton components. Before Gradio 4.0, these methods returned a file
    object which was then converted to a string filepath using the `.name` attribute. In Gradio 4.0, these methods now return a str
    filepath directly, but to maintain backwards compatibility, we use this class instead of a regular str.
    """

    def __init__(self, *args):
        super().__init__()
        self.name = str(self) if args else ""


def default_input_labels():
    """
    A generator that provides default input labels for components when the user's function
    does not have named parameters. The labels are of the form "input 0", "input 1", etc.
    """
    n = 0
    while True:
        yield f"input {n}"
        n += 1


def get_extension_from_file_path_or_url(file_path_or_url: str) -> str:
    """
    Returns the file extension (without the dot) from a file path or URL. If the file path or URL does not have a file extension, returns an empty string.
    For example, "https://example.com/avatar/xxxx.mp4?se=2023-11-16T06:51:23Z&sp=r" would return "mp4".
    """
    parsed_url = urllib.parse.urlparse(file_path_or_url)
    file_extension = os.path.splitext(os.path.basename(parsed_url.path))[1]
    return file_extension[1:] if file_extension else ""


K = TypeVar("K")
V = TypeVar("V")


class LRUCache(OrderedDict, Generic[K, V]):
    def __init__(self, max_size: int = 100):
        super().__init__()
        self.max_size: int = max_size

    def __setitem__(self, key: K, value: V) -> None:
        if key in self:
            self.move_to_end(key)
        elif len(self) >= self.max_size:
            self.popitem(last=False)
        super().__setitem__(key, value)

    def __getitem__(self, key: K) -> V:
        return super().__getitem__(key)


def get_cache_folder() -> Path:
    return Path(os.environ.get("GRADIO_EXAMPLES_CACHE", ".gradio/cached_examples"))


def diff(old, new):
    def compare_objects(obj1, obj2, path=None):
        if path is None:
            path = []
        edits: list[list[Any]] = []

        if obj1 == obj2:
            return edits

        if type(obj1) is not type(obj2):
            edits.append(["replace", path, obj2])
            return edits

        if isinstance(obj1, str) and obj2.startswith(obj1):
            edits.append(["append", path, obj2[len(obj1) :]])
            return edits

        if isinstance(obj1, list):
            common_length = min(len(obj1), len(obj2))
            for i in range(common_length):
                edits.extend(compare_objects(obj1[i], obj2[i], path + [i]))
            for i in range(common_length, len(obj1)):
                edits.append(["delete", path + [i], None])
            for i in range(common_length, len(obj2)):
                edits.append(["add", path + [i], obj2[i]])
            # Deletes are always placed at the end
            # So subtract 1 since deleting one element will shift all the indices
            deletes_seen = 0
            for edit in edits:
                if edit[0] == "delete" and isinstance(edit[1][-1], int):
                    edit[1][-1] -= deletes_seen
                    deletes_seen += 1
            return edits

        if isinstance(obj1, dict):
            for key in obj1:
                if key in obj2:
                    edits.extend(compare_objects(obj1[key], obj2[key], path + [key]))
                else:
                    edits.append(["delete", path + [key], None])
            for key in obj2:
                if key not in obj1:
                    edits.append(["add", path + [key], obj2[key]])
            return edits

        edits.append(["replace", path, obj2])
        return edits

    return compare_objects(old, new)


def get_upload_folder() -> str:
    return os.environ.get("GRADIO_TEMP_DIR") or str(
        (Path(tempfile.gettempdir()) / "gradio").resolve()
    )


def get_function_params(func: Callable) -> list[tuple[str, bool, Any, Any]]:
    """
    Gets the parameters of a function as a list of tuples of the form (name, has_default, default_value, type_hint).
    Excludes *args and **kwargs, as well as args that are Gradio-specific, such as gr.Request, gr.EventData, gr.OAuthProfile, and gr.OAuthToken.
    """
    params_info = []
    try:
        signature = inspect.signature(func)
    except ValueError:
        signature = inspect.Signature()
    type_hints = get_type_hints(func)
    for name, parameter in signature.parameters.items():
        if parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            break
        if is_special_typed_parameter(name, type_hints):
            continue
        if parameter.default is inspect.Parameter.empty:
            params_info.append((name, False, None, type_hints.get(name, None)))
        else:
            params_info.append(
                (name, True, parameter.default, type_hints.get(name, None))
            )
    return params_info


def check_transport(fn: Any, transport: Any) -> None:
    """Raises for a handler class from `gradio.streaming` without `transport=`:
    it needs a transport that runs it for the whole stream. A handler exists
    only once its module is imported, so this never imports it (nor numpy)."""
    handlers = sys.modules.get("gradio.streaming.handlers")
    if transport is None and handlers is not None and handlers.is_handler(fn):
        name = getattr(fn, "__name__", type(fn).__name__)
        raise ValueError(
            f"{name} is a stream handler class, which runs only on a stream "
            'with transport="webrtc": pass it to an event listener such as '
            '.stream(), or to gr.Server.api(), with transport="webrtc", or '
            "pass a function instead."
        )


def get_return_types(func: Callable) -> list:
    return_hint = inspect.signature(func).return_annotation

    if return_hint in {inspect.Signature.empty, None, NoneType}:
        return []

    if get_origin(return_hint) is tuple:
        return list(get_args(return_hint))

    return [return_hint]


def simplify_file_data_in_str(s):
    """
    If a FileData dictionary has been dumped as part of a string, this function will replace the dict with just the str filepath
    """
    try:
        payload = json.loads(s)
    except json.JSONDecodeError:
        return s
    payload = client_utils.traverse(
        payload, lambda x: x["path"], client_utils.is_file_obj_with_meta
    )
    if isinstance(payload, str):
        return payload
    return json.dumps(payload)


def sync_fn_to_generator(fn):
    def wrapped(*args, **kwargs):
        yield fn(*args, **kwargs)

    return wrapped


def async_fn_to_generator(fn):
    async def wrapped(*args, **kwargs):
        yield await fn(*args, **kwargs)

    return wrapped


def async_lambda(f: Callable) -> Callable:
    """Turn a function into an async function.
    Useful for internal event handlers defined as lambda functions used in the codebase
    """

    @wraps(f)
    async def function_wrapper(*args, **kwargs):
        return f(*args, **kwargs)

    return function_wrapper


class FileSize:
    B = 1
    KB = 1024 * B
    MB = 1024 * KB
    GB = 1024 * MB
    TB = 1024 * GB


def _parse_file_size(size: str | int | None) -> int | None:
    if isinstance(size, int) or size is None:
        return size

    size = size.replace(" ", "")

    last_digit_index = next(
        (i for i, c in enumerate(size) if not c.isdigit()), len(size)
    )
    size_int, unit = int(size[:last_digit_index]), size[last_digit_index:].upper()
    multiple = getattr(FileSize, unit, None)
    if not multiple:
        raise ValueError(f"Invalid file size unit: {unit}")
    return multiple * size_int


def get_heartbeat_rate() -> float:
    """
    The interval, in seconds, between heartbeats sent to keep a client session
    alive (and, on disconnect, to trigger unload events and session cleanup).

    Configurable via the GRADIO_HEARTBEAT_INTERVAL environment variable (a
    positive number of seconds). A shorter interval is useful in environments
    such as Kubernetes, where the default 15 seconds can delay the detection of
    client disconnections. If the variable is unset, non-numeric, or not
    positive, falls back to 0.25 seconds during end-to-end tests and 15 seconds
    otherwise.
    """
    interval = os.getenv("GRADIO_HEARTBEAT_INTERVAL")
    if interval:
        try:
            rate = float(interval)
        except ValueError:
            warnings.warn(
                f"Invalid GRADIO_HEARTBEAT_INTERVAL value: {interval!r}. "
                "Expected a number of seconds; falling back to the default.",
                UserWarning,
            )
        else:
            if rate > 0:
                return rate
            # A non-positive interval would make asyncio.sleep() return
            # immediately, turning the heartbeat into a tight loop.
            warnings.warn(
                f"Ignoring non-positive GRADIO_HEARTBEAT_INTERVAL value: {interval!r}. "
                "Expected a positive number of seconds; falling back to the default.",
                UserWarning,
            )
    return 0.25 if os.getenv("GRADIO_IS_E2E_TEST") else 15


def connect_heartbeat(config: BlocksConfigDict, blocks, fns=None) -> bool:
    """
    Determines whether a heartbeat is required for a given config.
    """
    from gradio.caching import Cache
    from gradio.components.state import State

    any_state = any(isinstance(block, State) for block in blocks)
    any_unload = False
    any_stream = False
    any_per_session_cache = False

    if "dependencies" not in config:
        raise ValueError(
            "Dependencies not found in config. Cannot determine whether"
            "heartbeat is required."
        )

    for dep in config["dependencies"]:
        for target in dep["targets"]:
            if isinstance(target, (list, tuple)) and len(target) == 2:
                if target[1] == "unload":
                    any_unload = True
                elif target[1] == "stream":
                    any_stream = True
        if any_unload and any_stream:
            break

    if fns is not None:
        for block_fn in fns:
            fn = getattr(block_fn, "fn", None)
            if fn is None:
                continue
            cache_store = getattr(fn, "cache", None)
            if getattr(cache_store, "_per_session", False):
                any_per_session_cache = True
                break
            try:
                signature = inspect.signature(fn)
            except (TypeError, ValueError):
                continue
            if any(
                isinstance(param.default, Cache) and param.default._store._per_session
                for param in signature.parameters.values()
            ):
                any_per_session_cache = True
                break

    return any_state or any_unload or any_stream or any_per_session_cache


def deep_hash(obj):
    """Compute a hash for a deeply nested data structure."""
    hasher = hashlib.sha256()
    if isinstance(obj, (int, float, str, bytes)):
        items = obj
    elif isinstance(obj, dict):
        items = tuple(
            [
                (k, deep_hash(v))
                for k, v in sorted(obj.items(), key=lambda x: hash(x[0]))
            ]
        )
    elif isinstance(obj, (list, tuple)):
        items = tuple(deep_hash(x) for x in obj)
    elif isinstance(obj, set):
        items = tuple(deep_hash(x) for x in sorted(obj, key=hash))
    elif isinstance(obj, Hashable):
        items = str(hash(obj)).encode("utf-8")
    else:
        items = str(id(obj)).encode("utf-8")
    hasher.update(repr(items).encode("utf-8"))
    return hasher.hexdigest()


def error_payload(
    error: BaseException | None, show_error: bool
) -> dict[str, bool | str | float | None]:
    content: dict[str, bool | str | float | None] = {"error": None}
    show_error = show_error or isinstance(error, AppError)
    if show_error:
        if isinstance(error, AppError):
            content["error"] = error.message
            content["duration"] = error.duration
            content["visible"] = error.visible
            content["title"] = error.title
        else:
            content["error"] = str(error)
            content["visible"] = show_error
    return content


class UnhashableKeyDict(MutableMapping):
    """
    Essentially a list of key-value tuples that allows for keys that are not hashable,
    but acts like a dictionary for convenience.
    """

    def __init__(self):
        self.data = []

    def __getitem__(self, key):
        for k, v in self.data:
            if deep_equal(k, key):
                return v
        raise KeyError(key)

    def __setitem__(self, key, value):
        for i, (k, _) in enumerate(self.data):
            if deep_equal(k, key):
                self.data[i] = (key, value)
                return
        self.data.append((key, value))

    def __delitem__(self, key):
        for i, (k, _) in enumerate(self.data):
            if deep_equal(k, key):
                del self.data[i]
                return
        raise KeyError(key)

    def __iter__(self):
        return (k for k, _ in self.data)

    def __len__(self):
        return len(self.data)

    def as_list(self):
        return [v for _, v in self.data]


def safe_join(directory: DeveloperPath, path: UserProvidedPath) -> str:
    """Safely path to a base directory to avoid escaping the base directory.
    Borrowed from: werkzeug.security.safe_join"""
    _os_alt_seps: list[str] = [
        sep for sep in [os.path.sep, os.path.altsep] if sep is not None and sep != "/"
    ]

    filename = posixpath.normpath(path)
    fullpath = os.path.join(directory, filename)
    if (
        any(sep in filename for sep in _os_alt_seps)
        or os.path.isabs(filename)
        or filename.startswith("/")
        or filename == ".."
        or filename.startswith("../")
    ):
        raise InvalidPathError()

    return fullpath


def is_allowed_file(
    path: Path,
    blocked_paths: Sequence[str | Path],
    allowed_paths: Sequence[str | Path],
    created_paths: Sequence[str | Path],
) -> tuple[
    bool, Literal["in_blocklist", "allowed", "created", "not_created_or_allowed"]
]:
    in_blocklist = any(
        is_in_or_equal(str(path).lower(), str(blocked_path).lower())
        for blocked_path in blocked_paths
    )
    if in_blocklist:
        return False, "in_blocklist"
    if any(is_in_or_equal(path, allowed_path) for allowed_path in allowed_paths):
        return True, "allowed"
    if any(is_in_or_equal(path, created_path) for created_path in created_paths):
        return True, "created"
    return False, "not_created_or_allowed"


def get_node_path():
    env_node_path = os.environ.get("GRADIO_NODE_PATH")
    if env_node_path:
        return env_node_path

    which_node_path = shutil.which("node")
    if which_node_path:
        return which_node_path

    try:
        # On Windows, try using 'where' command. Suppress stderr so a missing
        # node does not print "INFO: Could not find files for the given pattern(s)."
        if sys.platform == "win32":
            windows_path = (
                subprocess.check_output(["where", "node"], stderr=subprocess.DEVNULL)
                .decode()
                .strip()
                .split("\r\n")[0]
            )
            if os.path.exists(windows_path):
                return windows_path
    except subprocess.CalledProcessError:
        # Command failed, fall back to checking common install locations
        pass

    try:
        # On Unix-like systems, try using 'which' command
        if sys.platform != "win32":
            return (
                subprocess.check_output(["which", "node"], stderr=subprocess.DEVNULL)
                .decode()
                .strip()
            )
    except (subprocess.CalledProcessError, FileNotFoundError):
        # Command failed, fall back to checking common install locations
        pass

    # Check common install locations
    common_paths = [
        sys.executable,
        "/usr/bin/node",
        "/usr/local/bin/node",
        "C:\\Program Files\\nodejs\\node.exe",
        "C:\\Program Files (x86)\\nodejs\\node.exe",
    ]

    for node_path in common_paths:
        if os.path.exists(node_path):
            return node_path

    # Check PATH environment variable
    env_path = os.environ.get("PATH", "")
    path_dirs = env_path.split(os.pathsep)

    for directory in path_dirs:
        full_path = os.path.join(
            directory, "node.exe" if sys.platform == "win32" else "node"
        )
        if os.path.exists(full_path):
            return full_path

    print("Unable to find node install path, falling back to SPA mode.")
    print(
        "If you wish to use the node backend, please install a supported Node release and/or set the path with the GRADIO_NODE_PATH environment variable."
    )
    return None


def none_or_singleton_to_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def get_icon_path(icon_name: str) -> str:
    """Get the path to an icon file in the "gradio/icons/" directory
    and return it as a static file path so that it can be used by components.

    Parameters:
        icon_name: Name of the icon file (e.g. "plus.svg")
    Returns:
        str: Full path to the icon file served as a static file
    """
    icon_path = str(
        importlib.resources.files("gradio").joinpath(str(Path("icons") / icon_name))
    )
    if Path(icon_path).exists():
        set_static_paths(icon_path)
        return icon_path
    raise ValueError(f"Icon file not found: {icon_name}")


def dict_factory(items):
    """
    A utility function to convert a dataclass that includes pydantic fields to a dictionary.
    """
    d = {}
    for key, value in items:
        if hasattr(value, "model_dump"):
            d[key] = value.model_dump()
        else:
            d[key] = value
    return d


def shallow_asdict(obj) -> dict:
    """
    Like dataclasses.asdict, but without deep-copying the field values, which
    fails for values such as bokeh figures.
    """
    return dict_factory(
        [(f.name, getattr(obj, f.name)) for f in dataclasses.fields(obj)]
    )


def get_function_description(fn: Callable) -> tuple[str, dict[str, str], list[str]]:
    """
    Get the description of a function, its parameters, and return values by parsing the docstring.
    The docstring should be formatted as follows: first lines are the description
    of the function, then a line starts with "Args:", "Parameters:", or "Arguments:",
    followed by lines of the form "param_name: description", then optionally lines
    that starts with "Returns:" followed by descriptions of return values. All lines
    after the "Returns:" line are added in the `returns` list (including e.g. "Examples").

    Parameters:
        fn: The function to get the docstring for.

    Returns:
        - The docstring of the function
        - A dictionary of parameter names and their descriptions
        - A list of return value descriptions
    """
    fn_docstring = inspect.getdoc(fn)
    description = ""
    try:  # This can fail if the function is a builtin
        parameters: dict[str, str] = {
            param.name: "" for param in inspect.signature(fn).parameters.values()
        }
    except ValueError:
        parameters: dict[str, str] = {}
    returns = []

    if not fn_docstring:
        return description, parameters, returns

    lines = fn_docstring.strip().split("\n")

    description_lines = []
    for line in lines:
        line = line.strip()
        if line.startswith(("Args:", "Parameters:", "Arguments:", "Returns:")):
            break
        if line:
            description_lines.append(line)

    description = " ".join(description_lines)

    try:
        param_start_idx = next(
            (
                i
                for i, line in enumerate(lines)
                if line.strip().startswith(("Args:", "Parameters:", "Arguments:"))
            ),
            len(lines),
        )

        returns_start_idx = next(
            (i for i, line in enumerate(lines) if line.strip().startswith("Returns:")),
            len(lines),
        )

        # Parse parameters section (from param_start_idx to returns_start_idx or end)
        param_end_idx = (
            returns_start_idx if returns_start_idx < len(lines) else len(lines)
        )
        for line in lines[param_start_idx + 1 : param_end_idx]:
            line = line.strip()
            if not line:
                continue
            if line.startswith("Returns:"):
                break

            try:
                if ":" in line:
                    param_name, param_desc = line.split(":", 1)
                    param_name = param_name.split(" ")[0].strip()
                    if param_name and param_name in parameters:
                        parameters[param_name] = param_desc.strip()
            except Exception:
                continue

        # Parse returns section
        if returns_start_idx < len(lines):
            for line in lines[returns_start_idx + 1 :]:
                line = line.strip()
                if not line:
                    continue

                returns.append(line)

    except Exception:
        pass

    return description, parameters, returns


async def safe_aclose_iterator(iterator):
    """
    Safely close an async iterator by calling its aclose method.
    For SyncToAsyncIterator, the retry logic for "generator already executing"
    is handled in SyncToAsyncIterator.aclose() itself.
    """
    await iterator.aclose()


def set_default_buttons(
    buttons: "Sequence[str | Button] | None" = None,
    default_buttons: list[str] | None = None,
) -> "Sequence[str | Button]":
    from gradio_components.button import Button

    if buttons is None:
        return default_buttons or []
    else:
        [btn.unrender() for btn in buttons if isinstance(btn, Button)]
        return buttons


def resolve_resume_sessions(resume_sessions: bool | None) -> bool:
    """The `resume_sessions` setting of `launch()`, falling back to the
    GRADIO_RESUME_SESSIONS environment variable, and to True."""
    if resume_sessions is not None:
        return resume_sessions
    value = os.environ.get("GRADIO_RESUME_SESSIONS", "True").strip().lower()
    return value not in ("false", "0", "no", "off")


class ShmFdQueue(Generic[T]):
    def __init__(self):
        self._rx, self._tx = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)

    def close(self):
        self._rx.close()
        self._tx.close()

    def get(self) -> T:
        _, (fd,), _, _ = socket.recv_fds(self._rx, 1, 1)
        with open(fd, "rb") as f:
            f.seek(0)
            return pkl.load(f)

    def put(self, obj: T):
        with tempfile.TemporaryFile(dir="/dev/shm") as f:
            pkl.dump(obj, f)
            f.flush()
            socket.send_fds(self._tx, [b"\0"], [f.fileno()])


def is_eta_number(eta: Any) -> bool:
    return isinstance(eta, numbers.Real) and not isinstance(eta, bool)


def validate_eta(eta: Any) -> None:
    """Raises if an event listener's `eta=` is not None, a regular (non-async)
    function, or a non-negative finite number of seconds."""
    if eta is None:
        return
    if callable(eta):
        if inspect.iscoroutinefunction(eta) or inspect.isasyncgenfunction(eta):
            raise TypeError(
                "`eta` must be a regular function returning a number of seconds, "
                f"not an async function: {eta!r}"
            )
        return
    if not is_eta_number(eta):
        raise TypeError(
            f"`eta` must be a number of seconds or a function, got {type(eta).__name__}: {eta!r}"
        )
    if not math.isfinite(eta) or eta < 0:
        raise ValueError(
            f"`eta` must be a non-negative, finite number of seconds, got {eta!r}"
        )
