from __future__ import annotations

import copy
import dataclasses
import hashlib
import inspect
import json
import os
import random
import re
import secrets
import string
import sys
import threading
import time
import uuid
import warnings
import weakref
import webbrowser
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence, Set
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, Union, cast
from urllib.parse import quote, urlencode, urlparse, urlunparse

import anyio
import fastapi
import httpx2
from anyio import CapacityLimiter
from gradio_client import utils as client_utils
from gradio_client.documentation import document

from gradio import (
    _components_package,
    analytics,
    components,
    networking,
    oauth,
    processing_utils,
    queueing,
    utils,
)
from gradio.block_function import BlockFunction
from gradio.blocks_events import BLOCKS_EVENTS, BlocksEvents, BlocksMeta
from gradio.caching import TrackManualCacheUsage, used_manual_cache
from gradio.client_state import app_fingerprint
from gradio.context import (
    Context,
    LocalContext,
    get_blocks_context,
    get_render_context,
    set_render_context,
)
from gradio.data_classes import (
    APIEndpointInfo,
    APIInfo,
    BlocksConfigDict,
    DeveloperPath,
    FileData,
    GradioModel,
    GradioRootModel,
    Layout,
)
from gradio.events import (
    EventData,
    EventListener,
    EventListenerMethod,
)
from gradio.exceptions import (
    ChecksumMismatchError,
    ComponentProcessingError,
    DuplicateBlockError,
    Error,
    InvalidApiNameError,
    InvalidComponentError,
    ServerFailedToStartError,
    ShareCertificateWriteError,
)
from gradio.helpers import create_tracker, skip, special_args
from gradio.i18n import I18n, I18nData
from gradio.node_server import (
    get_ssr_unavailable_reason,
    node_proxy_forwarded_allow_ips,
    start_node_server,
)
from gradio.route_utils import API_PREFIX, MediaStream, slugify
from gradio.routes import INTERNAL_ROUTES, VERSION, App, Request
from gradio.state_holder import SessionState, StateHolder
from gradio.themes import ThemeClass as Theme
from gradio.tunneling import (
    BINARY_FILENAME,
    BINARY_FOLDER,
    BINARY_PATH,
    BINARY_URL,
    CURRENT_TUNNELS,
)
from gradio.utils import (
    TupleNoPrint,
    check_function_inputs_match,
    component_or_layout_class,
    get_cancelled_fn_indices,
    get_node_path,
    get_package_version,
    get_upload_folder,
)
from gradio.zerogpu import maybe_setup_zerogpu_middleware

if TYPE_CHECKING:  # Only import for type checking (is False at runtime).
    from gradio.components.base import Component
    from gradio.mcp import GradioMCPServer
    from gradio.processing.worker import Worker
    from gradio.renderable import Renderable


class Block:
    def __init__(
        self,
        *,
        elem_id: str | None = None,
        elem_classes: list[str] | str | None = None,
        render: bool = True,
        key: int | str | tuple[int | str, ...] | None = None,
        preserved_by_key: list[str] | str | None = "value",
        visible: bool | Literal["hidden"] = True,
        proxy_url: str | None = None,
    ):
        if getattr(self, "_is_initialized", False):
            return
        self._is_initialized = True
        key_to_id_map = LocalContext.key_to_id_map.get(None)
        if key is not None and key_to_id_map and key in key_to_id_map:
            self.is_render_replacement = True
            self._id = key_to_id_map[key]
        else:
            self.is_render_replacement = False
            self._id = Context.id
            Context.id += 1
            if key is not None and key_to_id_map is not None:
                key_to_id_map[key] = self._id
        self.visible = visible
        self.elem_id = elem_id
        self.elem_classes = (
            [elem_classes] if isinstance(elem_classes, str) else elem_classes
        ) or []
        self.proxy_url = proxy_url
        self.share_token = secrets.token_urlsafe(32)
        self.parent: BlockContext | None = None
        self.rendered_in: Renderable | None = None
        self.page: str
        self.is_rendered: bool = False
        self._constructor_args: list[dict]
        self.state_session_capacity = 10000
        self.temp_files: set[str] = set()
        self.GRADIO_CACHE = get_upload_folder()
        self.key = key
        self.preserved_by_key = (
            [preserved_by_key]
            if isinstance(preserved_by_key, str)
            else (preserved_by_key or [])
        )
        self.mcp_server_obj = None

        # Keep tracks of files that should not be deleted when the delete_cache parameter is set
        # These files are the default value of the component and files that are used in examples
        self.keep_in_cache = set()
        self.has_launched = False

        if render:
            self.render()

    def unique_key(self) -> int | None:
        if self.key is None:
            return None
        return hash((self.rendered_in._id if self.rendered_in else None, self.key))

    @property
    def stateful(self) -> bool:
        return False

    @property
    def skip_api(self) -> bool:
        return False

    @property
    def constructor_args(self) -> dict[str, Any]:
        """Get the arguments passed to the component's initializer.

        Only set classes whose metaclass is ComponentMeta
        """
        # the _constructor_args list is appended based on the mro of the class
        # so the first entry is for the bottom of the hierarchy
        return self._constructor_args[0] if self._constructor_args else {}

    @property
    def events(
        self,
    ) -> list[EventListener]:
        return getattr(self, "EVENTS", [])

    def render(self):
        """
        Adds self into appropriate BlockContext
        """
        root_context = get_blocks_context()
        render_context = get_render_context()
        self.rendered_in = LocalContext.renderable.get(None)
        if (
            root_context is not None
            and self._id in root_context.blocks
            and not self.is_render_replacement
        ):
            raise DuplicateBlockError(
                f"A block with id: {self._id} has already been rendered in the current Blocks."
            )
        if render_context is not None:
            if root_context:
                self.page = root_context.root_block.current_page
            render_context.add(self)
            self.parent = render_context
        if root_context is not None:
            root_context.blocks[self._id] = self
            self.is_rendered = True
            if isinstance(self, components.Component):
                root_context.root_block.temp_file_sets.append(self.temp_files)
        return self

    def unrender(self):
        """
        Removes self from BlockContext if it has been rendered (otherwise does nothing).
        Removes self from the layout and collection of blocks, but does not delete any event triggers.
        """
        root_context = get_blocks_context()
        if hasattr(self, "parent") and self.parent is not None:
            try:
                self.parent.children.remove(self)
                self.parent = None
            except ValueError:
                pass
        if root_context is not None:
            try:
                del root_context.blocks[self._id]
                self.is_rendered = False
            except KeyError:
                pass
        return self

    def get_block_name(self) -> str:
        """
        Gets block's class name. If it is template component it gets the parent's class name.
        This is used to identify the Svelte file to use in the frontend. Override this method
        if a component should use a different Svelte file than the default naming convention.
        """
        return (
            self.__class__.__base__.__name__.lower()  # type: ignore
            if hasattr(self, "is_template")
            else self.__class__.__name__.lower()
        )

    def get_block_class(self) -> str:
        """
        Gets block's class name. If it is template component it gets the parent's class name.
        Very similar to the get_block_name method, but this method is used to reconstruct a
        Gradio app that is loaded from a Space using gr.load(). This should generally
        NOT be overridden.
        """
        return (
            self.__class__.__base__.__name__.lower()  # type: ignore
            if hasattr(self, "is_template")
            else self.__class__.__name__.lower()
        )

    def get_expected_parent(self) -> type[BlockContext] | None:
        return None

    def breaks_grouping(self) -> bool:
        """
        Whether this component breaks FormComponent grouping chains.
        Components that return False will not reset the pseudo_parent
        when encountered during fill_expected_parents grouping.
        """
        return True

    def get_config(self, cls: type[Block] | None = None) -> dict[str, Any]:
        config = {}
        if cls is None:
            cls = self.__class__
        signature = inspect.signature(cls.__init__)
        for parameter in signature.parameters.values():
            if hasattr(self, parameter.name):
                value = getattr(self, parameter.name)
                if dataclasses.is_dataclass(value):
                    value = dataclasses.asdict(value)
                elif isinstance(value, Block):
                    block_instance = value
                    value = block_instance.get_config()
                    value["id"] = block_instance._id
                elif isinstance(value, (list, tuple)):
                    serialized_list = []
                    for item in value:
                        if isinstance(item, Block):
                            item_config = item.get_config()
                            item_config["id"] = item._id
                            serialized_list.append(item_config)
                        else:
                            serialized_list.append(item)
                    value = serialized_list
                config[parameter.name] = value
        for e in self.events:
            to_add = e.config_data()
            if to_add:
                config = {**to_add, **config}
        config.pop("render", None)
        config = {
            **config,
            "proxy_url": getattr(self, "proxy_url", None),
            "name": self.get_block_class(),
        }
        for event_attribute in ["_selectable", "_undoable", "_retryable", "likeable"]:
            if (attributable := getattr(self, event_attribute, None)) is not None:
                config[event_attribute] = attributable
        return config

    @classmethod
    def recover_kwargs(
        cls, props: dict[str, Any], additional_keys: list[str] | None = None
    ):
        """
        Recovers kwargs from a dict of props.
        """
        additional_keys = additional_keys or []
        signature = inspect.signature(cls.__init__)
        kwargs = {}
        for parameter in signature.parameters.values():
            if parameter.name in props and parameter.name not in additional_keys:
                kwargs[parameter.name] = props[parameter.name]
        return kwargs

    async def async_move_resource_to_block_cache(
        self, url_or_file_path: str | Path | None
    ) -> str | None:
        """Moves a file or downloads a file from a url to a block's cache directory, adds
        to to the block's temp_files, and returns the path to the file in cache. This
        ensures that the file is accessible to the Block and can be served to users.

        This async version of the function is used when this is being called within
        a FastAPI route, as this is not blocking.
        """
        if url_or_file_path is None:
            return None
        if isinstance(url_or_file_path, Path):
            url_or_file_path = str(url_or_file_path)

        if client_utils.is_http_url_like(url_or_file_path):
            temp_file_path = await processing_utils.async_ssrf_protected_download(
                url_or_file_path, cache_dir=self.GRADIO_CACHE
            )

            self.temp_files.add(temp_file_path)
        else:
            url_or_file_path = str(utils.abspath(url_or_file_path))
            if not utils.is_in_or_equal(url_or_file_path, self.GRADIO_CACHE):
                try:
                    temp_file_path = processing_utils.save_file_to_cache(
                        url_or_file_path, cache_dir=self.GRADIO_CACHE
                    )
                except FileNotFoundError:
                    # This can happen if when using gr.load() and the file is on a remote Space
                    # but the file is not the `value` of the component. For example, if the file
                    # is the `avatar_image` of the `Chatbot` component. In this case, we skip
                    # copying the file to the cache and just use the remote file path.
                    return url_or_file_path
            else:
                temp_file_path = url_or_file_path
            self.temp_files.add(temp_file_path)

        return temp_file_path

    def move_resource_to_block_cache(
        self, url_or_file_path: str | Path | None
    ) -> str | None:
        """Moves a file or downloads a file from a url to a block's cache directory, adds
        to to the block's temp_files, and returns the path to the file in cache. This
        ensures that the file is accessible to the Block and can be served to users.

        This sync version of the function is used when this is being called outside of
        a FastAPI route, e.g. when examples are being cached.
        """
        if url_or_file_path is None:
            return None
        if isinstance(url_or_file_path, Path):
            url_or_file_path = str(url_or_file_path)

        if client_utils.is_http_url_like(url_or_file_path):
            temp_file_path = processing_utils.save_url_to_cache(
                url_or_file_path, cache_dir=self.GRADIO_CACHE
            )

            self.temp_files.add(temp_file_path)
        else:
            url_or_file_path = str(utils.abspath(url_or_file_path))
            if not utils.is_in_or_equal(url_or_file_path, self.GRADIO_CACHE):
                try:
                    temp_file_path = processing_utils.save_file_to_cache(
                        url_or_file_path, cache_dir=self.GRADIO_CACHE
                    )
                except FileNotFoundError:
                    # This can happen if when using gr.load() and the file is on a remote Space
                    # but the file is not the `value` of the component. For example, if the file
                    # is the `avatar_image` of the `Chatbot` component. In this case, we skip
                    # copying the file to the cache and just use the remote file path.
                    return url_or_file_path
            else:
                temp_file_path = url_or_file_path
            self.temp_files.add(temp_file_path)

        return temp_file_path

    def serve_static_file(
        self, url_or_file_path: str | Path | dict | None
    ) -> dict | None:
        """If a file is a local file, moves it to the block's cache directory and returns
        a FileData-type dictionary corresponding to the file. If the file is a URL, returns a
        FileData-type dictionary corresponding to the URL. This ensures that the file is
        accessible in the frontend and can be served to users.

        Examples:
        >>> block.serve_static_file("https://gradio.app/logo.png") -> {"path": "https://gradio.app/logo.png", "url": "https://gradio.app/logo.png"}
        >>> block.serve_static_file("logo.png") -> {"path": "logo.png", "url": "/file=logo.png"}
        >>> block.serve_static_file({"path": "logo.png", "url": "/file=logo.png"}) -> {"path": "logo.png", "url": "/file=logo.png"}
        """
        if url_or_file_path is None:
            return None
        if isinstance(url_or_file_path, dict):
            return url_or_file_path
        if isinstance(url_or_file_path, Path):
            url_or_file_path = str(url_or_file_path)
        if client_utils.is_http_url_like(url_or_file_path):
            return FileData(
                path=str(url_or_file_path), url=str(url_or_file_path)
            ).model_dump()
        else:
            data = {"path": url_or_file_path, "meta": {"_type": "gradio.FileData"}}
            try:
                return processing_utils.move_files_to_cache(data, self)
            except AttributeError:  # Can be raised if this function is called before the Block is fully initialized.
                return data

    @classmethod
    def get_component_class_id(cls) -> str:
        try:
            module_path = inspect.getfile(cls)
        except OSError:
            module_path = cls.__module__
        module_hash = hashlib.sha256(
            f"{cls.__name__}_{module_path}".encode()
        ).hexdigest()
        return module_hash

    @property
    def component_class_id(self):
        return self.get_component_class_id()

    def postprocess(self, value):
        return value


class BlockContext(Block):
    def __init__(
        self,
        elem_id: str | None = None,
        elem_classes: list[str] | str | None = None,
        visible: bool | Literal["hidden"] = True,
        render: bool = True,
        key: int | str | tuple[int | str, ...] | None = None,
        preserved_by_key: list[str] | str | None = None,
    ):
        """
        Parameters:
            elem_id: An optional string that is assigned as the id of this component in the HTML DOM. Can be used for targeting CSS styles.
            elem_classes: An optional string or list of strings that are assigned as the class of this component in the HTML DOM. Can be used for targeting CSS styles.
            visible: If False, this will be hidden but included in the Blocks config file (its visibility can later be updated).
            render: If False, this will not be included in the Blocks config file at all.
        """
        self.children: list[Block] = []
        Block.__init__(
            self,
            elem_id=elem_id,
            elem_classes=elem_classes,
            visible=visible,
            render=render,
            key=key,
            preserved_by_key=preserved_by_key,
        )

    TEMPLATE_DIR = DeveloperPath("./templates/")
    FRONTEND_DIR = "../../frontend/"

    @property
    def skip_api(self):
        return True

    def add_child(self, child: Block):
        self.children.append(child)

    def __enter__(self):
        render_context = get_render_context()
        self.parent = render_context
        set_render_context(self)
        return self

    def add(self, child: Block):
        child.parent = self
        self.children.append(child)

    def fill_expected_parents(self):
        root_context = get_blocks_context()
        children = []
        pseudo_parent = None
        for child in self.children:
            expected_parent = child.get_expected_parent()
            if not expected_parent or isinstance(self, expected_parent):
                if child.breaks_grouping():
                    pseudo_parent = None
                children.append(child)
            else:
                if pseudo_parent is not None and isinstance(
                    pseudo_parent, expected_parent
                ):
                    pseudo_parent.add_child(child)
                else:
                    key = None
                    if child.key is not None:
                        if isinstance(child.key, tuple):
                            key = child.key + ("_parent",)
                        else:
                            key = (child.key, "_parent")
                    pseudo_parent = expected_parent(render=False, key=key)
                    pseudo_parent.parent = self
                    children.append(pseudo_parent)
                    pseudo_parent.add_child(child)
                    pseudo_parent.page = child.page
                    if root_context:
                        root_context.blocks[pseudo_parent._id] = pseudo_parent
                child.parent = pseudo_parent
        self.children = children

    def __exit__(self, exc_type: type[BaseException] | None = None, *args):
        set_render_context(self.parent)
        if exc_type is not None:
            return
        self.fill_expected_parents()


def postprocess_update_dict(
    block: Component | BlockContext, update_dict: dict, postprocess: bool = True
):
    """
    Converts a dictionary of updates into a format that can be sent to the frontend to update the component.
    E.g. {"value": "2", "visible": True, "invalid_arg": "hello"}
    Into -> {"__type__": "update", "value": 2.0, "visible": True}
    Parameters:
        block: The Block that is being updated with this update dictionary.
        update_dict: The original update dictionary
        postprocess: Whether to postprocess the "value" key of the update dictionary.
    """
    HTML = _components_package.loaded_class("html", "HTML")  # noqa: N806

    value = update_dict.pop("value", components._Keywords.NO_VALUE)

    props = None
    if HTML is not None and isinstance(block, HTML):
        sig = inspect.signature(HTML.__init__)
        constructor_params = set(sig.parameters.keys())
        props = {k: v for k, v in update_dict.items() if k not in constructor_params}
    update_dict = {k: getattr(block, k) for k in update_dict if hasattr(block, k)}
    if props:
        update_dict["props"] = props

    if value is not components._Keywords.NO_VALUE:
        if postprocess:
            update_dict["value"] = block.postprocess(value)
            if isinstance(update_dict["value"], (GradioModel, GradioRootModel)):
                update_dict["value"] = update_dict["value"].model_dump()
        else:
            update_dict["value"] = value
    update_dict["__type__"] = "update"
    return update_dict


def convert_component_dict_to_list(
    outputs: Sequence[Block], predictions: dict
) -> list | dict:
    """
    Converts a dictionary of component updates into a list of updates in the order of
    the output components and including every output component. Leaves other types of dictionaries unchanged.
    E.g. {"textbox": "hello", "number": {"__type__": "generic_update", "value": "2"}}
    Into -> ["hello", {"__type__": "generic_update"}, {"__type__": "generic_update", "value": "2"}]
    """
    keys_are_blocks = [isinstance(key, Block) for key in predictions]
    if all(keys_are_blocks):
        outputs_ids = [block._id for block in outputs]
        reordered_predictions = [skip() for _ in outputs_ids]
        for component, value in predictions.items():
            if component._id in outputs_ids:
                output_index = outputs_ids.index(component._id)
            else:
                # The returned component object may be stale, e.g. created before
                # the app was hot-reloaded, so fall back to matching by key.
                output_index = next(
                    (
                        index
                        for index, block in enumerate(outputs)
                        if component.key is not None and block.key == component.key
                    ),
                    None,
                )
            if output_index is None:
                raise ValueError(
                    f"Returned component {component} not specified as output of function."
                )
            reordered_predictions[output_index] = value
        predictions = utils.resolve_singleton(reordered_predictions)
    elif any(keys_are_blocks):
        raise ValueError(
            "Returned dictionary included some keys as Components. Either all keys must be Components to assign Component values, or return a List of values to assign output values in order."
        )
    return predictions


def _find_free_port(host: str, start: int, try_count: int = 100) -> int:
    """Find an available port by scanning from *start*."""
    import socket

    for port in range(start, start + try_count):
        try:
            s = socket.socket()
            # On Windows SO_REUSEADDR lets bind succeed on a port that another
            # socket is listening on, so busy ports would look free.
            if sys.platform != "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host if host != "0.0.0.0" else "127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise OSError(f"Cannot find empty port in range: {start}-{start + try_count - 1}.")


def _port_is_free(host: str, port: int) -> bool:
    """Whether *port* can be bound, checked the same way as `_find_free_port`."""
    try:
        _find_free_port(host, start=port, try_count=1)
    except OSError:
        return False
    return True


def reject_dict_inputs(inputs: Any) -> None:
    """A dict is neither a Set nor a Sequence, so it would otherwise be treated as a
    single component and fail much later with an opaque error."""
    if isinstance(inputs, dict):
        raise ValueError(
            "`inputs` cannot be a dictionary. To pass component values to the event "
            "function by parameter name, use `inputs_kwargs` instead, e.g. "
            "`inputs_kwargs={'last_name': textbox}`."
        )


def _normalize_event_inputs(
    inputs: (
        Component
        | BlockContext
        | Sequence[Component | BlockContext]
        | Set[Component | BlockContext]
        | None
    ),
    inputs_kwargs: dict[str, Component | BlockContext] | None,
) -> tuple[
    list[Component | BlockContext],
    list[Component | BlockContext],
    dict[str, Component | BlockContext],
    bool,
]:
    reject_dict_inputs(inputs)
    if isinstance(inputs, Set):
        inputs_as_dict = True
        normalized_inputs = sorted(inputs, key=lambda component: component._id)
    else:
        inputs_as_dict = False
        if inputs is None:
            normalized_inputs = []
        elif isinstance(inputs, Sequence):
            normalized_inputs = list(inputs)
        else:
            normalized_inputs = [inputs]

    if inputs_as_dict and inputs_kwargs:
        raise ValueError("`inputs_kwargs` cannot be used when `inputs` is a set.")

    keyword_inputs = inputs_kwargs or {}
    invalid_keyword_inputs = [
        name
        for name, component in keyword_inputs.items()
        if not isinstance(component, (components.Component, BlockContext))
    ]
    if invalid_keyword_inputs:
        raise ValueError(
            "All values in `inputs_kwargs` must be Gradio components or block "
            f"contexts. Invalid keys: {invalid_keyword_inputs}."
        )
    all_inputs = normalized_inputs + list(keyword_inputs.values())
    return all_inputs, normalized_inputs, keyword_inputs, inputs_as_dict


def _get_input_parameter_names(
    fn: Callable | None,
    positional_input_count: int,
    keyword_input_names: Sequence[str],
) -> list[str | None]:
    positional_parameter_names: list[str | None] = []
    if fn is not None:
        positional_parameter_names = [
            parameter.name
            for parameter in utils.get_positional_input_parameters(fn)[
                :positional_input_count
            ]
        ]
    positional_parameter_names.extend(
        [None] * (positional_input_count - len(positional_parameter_names))
    )
    return [*positional_parameter_names, *keyword_input_names]


def _get_input_parameter_positions(
    fn: Callable | None,
    positional_input_count: int,
    keyword_input_names: Sequence[str],
) -> list[int | None]:
    """
    For each component in an event's `inputs` (the positional ones first, then the
    `inputs_kwargs` ones), the index of the parameter it ends up filling, as an index
    into `utils.get_positional_input_parameters()`. `None` means the value stays a
    keyword argument, which is the case for keyword-only parameters and `**kwargs`.

    This is the placement that `_merge_positional_keyword_inputs()` performs: positional
    inputs keep the leading slots, and a keyword value goes to the slot its name owns.
    `check_function_inputs_match()` rejects any overlap between the two.
    """
    positional_parameters = (
        utils.get_positional_input_parameters(fn) if fn is not None else []
    )
    parameter_indices = {
        parameter.name: index
        for index, parameter in enumerate(positional_parameters)
        if parameter.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
    }
    positions: list[int | None] = list(range(positional_input_count))
    positions.extend(parameter_indices.get(name) for name in keyword_input_names)
    return positions


def _get_component_prop_inputs(
    fn: Callable | None,
    component_prop_indices: list[int],
    parameter_positions: list[int | None],
) -> list[int]:
    """
    Translates the component-typed parameter indices that `special_args()` reports into
    indices into the event's `inputs`, which is how the frontend and `preprocess_data()`
    use them. With `inputs_kwargs` the two orders differ.
    """
    if fn is None or not component_prop_indices:
        return []
    all_parameters = utils.get_positional_parameters(fn)
    prop_parameter_names = {
        all_parameters[index].name
        for index in component_prop_indices
        if index < len(all_parameters)
    }
    input_parameters = utils.get_positional_input_parameters(fn)
    return [
        input_index
        for input_index, position in enumerate(parameter_positions)
        if position is not None
        and position < len(input_parameters)
        and input_parameters[position].name in prop_parameter_names
    ]


def _get_component_props(
    block_fn: BlockFunction, fn: Callable, processed_input: list[Any]
) -> dict[int, dict[str, Any]]:
    """
    Collects the full component props to hand to `special_args()`, keyed the way it
    expects: by index into `utils.get_positional_parameters()`. `block_fn`'s indices are
    into `fn.inputs`, and `processed_input` is in parameter order with the parameters
    Gradio injects not yet spliced in, so both have to be translated.
    """
    if not block_fn.component_prop_inputs:
        return {}
    parameter_positions = _get_input_parameter_positions(
        fn,
        len(block_fn.inputs) - len(block_fn.input_keyword_names),
        block_fn.input_keyword_names,
    )
    input_parameters = utils.get_positional_input_parameters(fn)
    all_parameter_indices = {
        parameter.name: index
        for index, parameter in enumerate(utils.get_positional_parameters(fn))
    }
    component_props = {}
    for input_index in block_fn.component_prop_inputs:
        if input_index >= len(parameter_positions):
            continue
        position = parameter_positions[input_index]
        if position is None or position >= min(
            len(processed_input), len(input_parameters)
        ):
            continue
        value = processed_input[position]
        parameter_index = all_parameter_indices.get(input_parameters[position].name)
        if parameter_index is not None and isinstance(value, dict):
            component_props[parameter_index] = value
    return component_props


def _split_call_inputs(
    block_fn: BlockFunction, processed_input: list[Any]
) -> tuple[list[Any], dict[str, Any]]:
    if not block_fn.input_keyword_names:
        return processed_input, {}

    keyword_count = len(block_fn.input_keyword_names)
    positional_values = processed_input[:-keyword_count]
    keyword_values = processed_input[-keyword_count:]
    keyword_values_by_name = dict(
        zip(block_fn.input_keyword_names, keyword_values, strict=True)
    )
    return positional_values, keyword_values_by_name


def _merge_positional_keyword_inputs(
    fn: Callable, positional_values: list[Any], keyword_values: dict[str, Any]
) -> tuple[list[Any], dict[str, Any]]:
    """Move named positional parameters into place before injecting special args."""
    if not keyword_values:
        return positional_values, keyword_values

    positional_parameters = utils.get_positional_input_parameters(fn)
    merged_values = list(positional_values)
    remaining_keyword_values = dict(keyword_values)

    for index, parameter in enumerate(positional_parameters):
        if (
            parameter.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD
            or parameter.name not in remaining_keyword_values
        ):
            continue
        while len(merged_values) < index:
            skipped_parameter = positional_parameters[len(merged_values)]
            default = skipped_parameter.default
            merged_values.append(
                None if default is inspect.Parameter.empty else default
            )
        if len(merged_values) > index:
            raise ValueError(
                f"Argument {parameter.name!r} was provided as both a positional and keyword input."
            )
        merged_values.append(remaining_keyword_values.pop(parameter.name))

    return merged_values, remaining_keyword_values


def _get_api_parameter_name(
    block_fn: BlockFunction,
    function_parameters: list[tuple[str, bool, Any, Any]],
    index: int,
) -> str:
    reserved_names = {"api_name", "fn_index", "result_callbacks"}
    if block_fn.input_parameter_names:
        # Built by `_get_input_parameter_names()`, which already accounts for the
        # parameters Gradio fills in itself and for `inputs_kwargs`. A `None` entry means
        # the parameter could not be named (e.g. a `*args` function), so don't guess.
        if index < len(block_fn.input_parameter_names):
            configured_name = block_fn.input_parameter_names[index]
            if configured_name is not None and configured_name not in reserved_names:
                return configured_name
    elif block_fn.fn and index < len(function_parameters):
        inferred_name = function_parameters[index][0]
        if inferred_name not in reserved_names:
            return inferred_name
    return f"param_{index}"


class BlocksConfig:
    def __init__(self, root_block: Blocks):
        self._id: int = 0
        self.root_block = root_block
        self.blocks: dict[int, Component | Block] = {}
        self.fns: dict[int, BlockFunction] = {}
        self.fn_id: int = 0
        self.renderables: list[Renderable] = root_block.renderables

    def set_event_trigger(
        self,
        targets: Sequence[EventListenerMethod],
        fn: Callable | None,
        inputs: (
            Component
            | BlockContext
            | Sequence[Component | BlockContext]
            | Set[Component | BlockContext]
            | None
        ),
        outputs: (
            Component
            | BlockContext
            | Sequence[Component | BlockContext]
            | Set[Component | BlockContext]
            | None
        ),
        preprocess: bool = True,
        postprocess: bool = True,
        scroll_to_output: bool = False,
        show_progress: Literal["full", "minimal", "hidden"] = "full",
        show_progress_on: Component | Sequence[Component] | None = None,
        api_name: str | None = None,
        api_description: str | None | Literal[False] = None,
        js: str | None = None,
        no_target: bool = False,
        queue: bool = True,
        batch: bool = False,
        max_batch_size: int = 4,
        cancels: list[int] | None = None,
        collects_event_data: bool | None = None,
        trigger_after: int | None = None,
        trigger_only_on_success: bool = False,
        trigger_only_on_failure: bool = False,
        trigger_mode: Literal["once", "multiple", "always_last"] | None = "once",
        concurrency_limit: int | None | Literal["default"] = "default",
        concurrency_id: str | None = None,
        api_visibility: Literal["public", "private", "undocumented"] = "public",
        renderable: Renderable | None = None,
        is_cancel_function: bool = False,
        connection: Literal["stream", "sse"] = "sse",
        time_limit: float | None = None,
        on_time_limit: Literal["rejoin", "stop"] = "rejoin",
        stream_every: float = 0.5,
        event_specific_args: list[str] | None = None,
        key: str | int | tuple[int | str, ...] | None = None,
        validator: Callable | None = None,
        eta: float | Callable[..., float | None] | None = None,
        component_prop_inputs: list[int] | None = None,
        inputs_kwargs: dict[str, Component | BlockContext] | None = None,
    ) -> tuple[BlockFunction, int]:
        """
        Adds an event to the component's dependencies.
        Parameters:
            targets: a list of EventListenerMethod objects that define the event trigger
            fn: the function to run when the event is triggered
            inputs: the list of input components whose values will be passed to the function
            inputs_kwargs: a dictionary mapping function parameter names to input components whose values will be passed as keyword arguments
            outputs: the list of output components whose values will be updated by the function
            preprocess: whether to run the preprocess methods of the input components before running the function
            postprocess: whether to run the postprocess methods of the output components after running the function
            scroll_to_output: whether to scroll to output of dependency on trigger
            show_progress: how to show the progress animation while event is running: "full" shows a spinner which covers the output component area as well as a runtime display in the upper right corner, "minimal" only shows the runtime display, "hidden" shows no progress animation at all
            show_progress_on: Component or list of components to show the progress animation on. If None, will show the progress animation on all of the output components.
            api_name: defines how the endpoint appears in the API docs. Can be a string or None. If set to a string, the endpoint will be exposed in the API docs with the given name. If None (default), the name of the function will be used as the API endpoint.
            api_description: Description of the API endpoint. Can be a string, None, or False. If set to a string, the endpoint will be exposed in the API docs with the given description. If None, the function's docstring will be used as the API endpoint description. If False, then no description will be displayed in the API docs.
            js: Optional frontend JavaScript to run before 'fn', provided as either a function or a raw code string. A function receives the values of 'inputs' and 'outputs' as arguments; raw code can access them through `arguments`. Return a list of values to pass as inputs to the Python function (`fn`).
            no_target: if True, sets "targets" to [], used for the Blocks.load() event and .then() events
            queue: If True, will place the request on the queue, if the queue has been enabled. If False, will not put this event on the queue, even if the queue has been enabled. If None, will use the queue setting of the gradio app.
            batch: whether this function takes in a batch of inputs
            max_batch_size: the maximum batch size to send to the function
            cancels: a list of other events to cancel when this event is triggered. For example, setting cancels=[click_event] will cancel the click_event, where click_event is the return value of another components .click method.
            collects_event_data: whether to collect event data for this event
            trigger_after: if set, this event will be triggered after 'trigger_after' function index
            trigger_only_on_success: if True, this event will only be triggered if the previous event was successful (only applies if `trigger_after` is set)
            trigger_only_on_failure: if True, this event will only be triggered if the previous event failed i.e. raised an exception (only applies if `trigger_after` is set)
            trigger_mode: If "once" (default for all events except `.change()`) would not allow any submissions while an event is pending. If set to "multiple", unlimited submissions are allowed while pending, and "always_last" (default for `.change()` and `.key_up()` events) would allow a second submission after the pending event is complete.
            concurrency_limit: If set, this is the maximum number of this event that can be running simultaneously. Can be set to None to mean no concurrency_limit (any number of this event can be running simultaneously). Set to "default" to use the default concurrency limit (defined by the `default_concurrency_limit` parameter in `queue()`, which itself is 1 by default).
            concurrency_id: If set, this is the id of the concurrency group. Events with the same concurrency_id will be limited by the lowest set concurrency_limit.
            api_visibility: controls the visibility and accessibility of this endpoint. Can be "public" (shown in API docs and callable by clients), "private" (hidden from API docs and not callable by the Gradio client libraries), or "undocumented" (hidden from API docs but callable by clients and via gr.load). If fn is None, api_visibility will automatically be set to "private".
            is_cancel_function: whether this event cancels another running event.
            connection: The connection format, either "sse" or "stream".
            time_limit: The time limit for the function to run. Parameter only used for the `.stream()` event.
            on_time_limit: What happens when a stream reaches its `time_limit`. "rejoin" (default): if others are waiting, for its slot (`concurrency_limit`) or for a worker (`max_threads`) that streams keep busy, the page joins the queue again, keeping the microphone or camera on, so that they get their turn; if nobody waits, the stream goes on and its time limit counts again. "stop": the stream ends and the microphone or camera turns off, which keeps every stream within the limit (e.g. when streams cost money or GPU quota). Parameter only used for the `.stream()` event.
            stream_every: The latency (in seconds) at which stream chunks are sent to the backend. Defaults to 0.5 seconds. Parameter only used for the `.stream()` event.
            validator: a function that takes in the inputs and can optionally return a gr.validate() object for each input. The validator receives the same keyword arguments as the main function when `inputs_kwargs` is used, so its signature must accept those keyword names.
            eta: a number of seconds, or a regular (non-async) function of the raw input values returning one, used to estimate the function's run time for queue ETAs instead of the average of past runs. The function gets one positional argument per input (gr.State inputs as None), and is not called if a file input was not uploaded by a user.
        Returns: dependency information, dependency index
        """
        utils.validate_eta(eta)
        # Support for singular parameter
        _targets = [
            (
                target.block._id if not no_target and target.block else None,
                target.event_name,
            )
            for target in targets
        ]
        inputs, positional_inputs, inputs_kwargs, inputs_as_dict = (
            _normalize_event_inputs(inputs, inputs_kwargs)
        )

        if isinstance(outputs, Set):
            outputs = sorted(outputs, key=lambda x: x._id)
        elif outputs is None:
            outputs = []
        elif not isinstance(outputs, Sequence):
            outputs = [outputs]
        if show_progress_on and not isinstance(show_progress_on, Sequence):
            show_progress_on = [show_progress_on]

        # A stream's generator is sent the inputs' values instead (not the
        # generator that runs a WebRTC stream)
        sends_to_generator = (
            connection == "stream"
            and utils.is_generator_function(fn)
            and not getattr(fn, "runs_a_stream", False)
        )
        if sends_to_generator:
            utils.check_stream_generator(cast(Callable, fn))
            if not queue:
                # Each chunk would be a call of its own, with a new generator
                raise ValueError(
                    "A generator function given to .stream() keeps its state "
                    "between chunks in the queue, so it cannot have queue=False."
                )
        elif fn is not None and not cancels:
            check_function_inputs_match(
                fn, positional_inputs, inputs_as_dict, inputs_kwargs
            )
            if validator is not None and inputs_kwargs:
                # The validator is called with the same positional and keyword mapping as
                # `fn`, so a name it doesn't accept would only surface as a 400 on the
                # first click. Only checked when `inputs_kwargs` is used, so that the
                # looser signatures that Interface and ChatInterface validators are
                # allowed today keep working.
                check_function_inputs_match(
                    validator, positional_inputs, inputs_as_dict, inputs_kwargs
                )

        if _targets and trigger_mode is None:
            if _targets[0][1] in ["change", "key_up"]:
                trigger_mode = "always_last"
            elif _targets[0][1] in ["stream"]:
                trigger_mode = "multiple"
        if trigger_mode is None:
            trigger_mode = "once"
        elif trigger_mode not in ["once", "multiple", "always_last"]:
            raise ValueError(
                f"Invalid value for parameter `trigger_mode`: {trigger_mode}. Please choose from: {['once', 'multiple', 'always_last']}"
            )

        fn_to_analyze = renderable.fn if renderable else fn
        _, progress_index, event_data_index, component_prop_indices = (
            special_args(fn_to_analyze) if fn_to_analyze else (None, None, None, [])
        )
        input_parameter_names = _get_input_parameter_names(
            fn, len(positional_inputs), list(inputs_kwargs)
        )
        if component_prop_inputs is None:
            component_prop_inputs = _get_component_prop_inputs(
                fn_to_analyze,
                component_prop_indices or [],
                _get_input_parameter_positions(
                    fn_to_analyze, len(positional_inputs), list(inputs_kwargs)
                ),
            )

        # If api_name is None or empty string, use the function name
        if api_name is None or isinstance(api_name, str) and api_name.strip() == "":
            if fn is not None:
                if not hasattr(fn, "__name__"):
                    if hasattr(fn, "__class__") and hasattr(fn.__class__, "__name__"):
                        name = fn.__class__.__name__
                    else:
                        name = "unnamed"
                else:
                    name = fn.__name__
                api_name = "".join(
                    [
                        s
                        for s in str(name)
                        if s not in set(string.punctuation) - {"-", "_"}
                    ]
                )
            elif js is not None:
                api_name = "js_fn"
                api_visibility = "private"
            else:
                api_name = "unnamed"
                api_visibility = "private"
        elif api_name is False:
            api_name = "false"
            api_visibility = "private"

        api_name = utils.append_unique_suffix(
            api_name,
            [fn.api_name for fn in self.fns.values() if isinstance(fn.api_name, str)],
        )

        # The `api_visibility` parameter is "private" if: (1) the user explicitly sets it (2) fn is None (there's no backend function)
        # or (3) the function is a js function

        if collects_event_data is None:
            collects_event_data = event_data_index is not None

        rendered_in = LocalContext.renderable.get(None)

        if js is True:
            warnings.warn(
                "`js=True` is no longer supported: Gradio 7 does not convert "
                "Python functions to JavaScript, so this function will run on "
                "the server. Remove `js=True`, or pass the JavaScript to run "
                "in the browser as a string.",
                stacklevel=3,
            )
            js = None

        reuse_id = False
        fn_id = self.fn_id
        render_iteration = rendered_in.render_iteration if rendered_in else None

        if rendered_in and key is not None:
            for existing_fn in self.fns.values():
                if existing_fn.key == key:
                    reuse_id = True
                    fn_id = existing_fn._id
                    break

        block_fn = BlockFunction(
            fn,
            inputs,
            outputs,
            preprocess,
            postprocess,
            _id=fn_id,
            inputs_as_dict=inputs_as_dict,
            input_keyword_names=list(inputs_kwargs),
            input_parameter_names=input_parameter_names,
            targets=_targets,
            batch=batch,
            max_batch_size=max_batch_size,
            concurrency_limit=concurrency_limit,
            concurrency_id=concurrency_id,
            tracks_progress=progress_index is not None,
            api_name=api_name,
            api_description=api_description,
            js=js,
            show_progress=show_progress,
            show_progress_on=show_progress_on  # type: ignore
            if isinstance(show_progress_on, (list, tuple)) or show_progress_on is None
            else [show_progress_on],
            cancels=cancels,
            collects_event_data=collects_event_data,
            trigger_after=trigger_after,
            trigger_only_on_success=trigger_only_on_success,
            trigger_only_on_failure=trigger_only_on_failure,
            trigger_mode=trigger_mode,
            queue=queue,
            scroll_to_output=scroll_to_output,
            api_visibility=api_visibility,
            renderable=renderable,
            rendered_in=rendered_in,
            render_iteration=render_iteration,
            is_cancel_function=is_cancel_function,
            connection=connection,
            time_limit=time_limit,
            on_time_limit=on_time_limit,
            stream_every=stream_every,
            event_specific_args=event_specific_args,
            component_prop_inputs=component_prop_inputs,
            page=self.root_block.current_page,
            key=key,
            validator=validator,
            eta=eta,
        )

        block_fn.sends_to_generator = sends_to_generator
        self.fns[fn_id] = block_fn
        if not reuse_id:
            self.fn_id += 1
        return block_fn, block_fn._id

    @staticmethod
    def config_for_block(
        _id: int,
        rendered_ids: list[int],
        block: Block | Component,
        renderable: Renderable | None = None,
    ) -> dict:
        if renderable and _id not in rendered_ids:
            return {}
        if (app_config := getattr(block, "app_config", None)) is not None:
            return app_config
        props = block.get_config() if hasattr(block, "get_config") else {}

        skip_none_deletion = []
        if (
            renderable and block.key
        ):  # Nones are important for replacing a value in a keyed component
            skip_none_deletion = [
                prop for prop, val in block.constructor_args.items() if val is None
            ]
        utils.delete_none(props, skip_props=skip_none_deletion)

        block_config = {
            "id": _id,
            "type": block.get_block_name(),
            "props": props,
            "skip_api": block.skip_api,
            "component_class_id": getattr(block, "component_class_id", None),
            "key": block.unique_key(),
        }
        if renderable:
            block_config["renderable"] = renderable._id
        if block.rendered_in is not None:
            block_config["rendered_in"] = block.rendered_in._id
        if not block.skip_api:
            block_config["api_info"] = block.api_info()  # type: ignore
            if hasattr(block, "api_info_as_input"):
                block_config["api_info_as_input"] = block.api_info_as_input()  # type: ignore
            else:
                block_config["api_info_as_input"] = block.api_info()  # type: ignore
            if hasattr(block, "api_info_as_output"):
                block_config["api_info_as_output"] = block.api_info_as_output()  # type: ignore
            else:
                block_config["api_info_as_output"] = block.api_info()  # type: ignore
            block_config["example_inputs"] = block.example_inputs()  # type: ignore

        return block_config

    def get_config(self, renderable: Renderable | None = None):
        config = {
            "page": {},
            "components": [],
            "dependencies": [],
        }

        for page_tuple in self.root_block.pages:
            page = page_tuple[0]
            if page not in config["page"]:
                config["page"][page] = {
                    "layout": {"id": self.root_block._id, "children": []},
                    "components": [],
                    "dependencies": [],
                }

        rendered_ids = []

        def get_layout(block: Block) -> Layout:
            rendered_ids.append(block._id)
            if not isinstance(block, BlockContext):
                return {"id": block._id}
            children_layout = []
            for child in block.children:
                layout = get_layout(child)
                children_layout.append(layout)
            return {"id": block._id, "children": children_layout}

        if renderable:
            root_block = self.blocks[renderable.container_id]
        else:
            root_block = self.root_block
        layout = get_layout(root_block)
        config["layout"] = layout

        for root_child in layout.get("children", []):
            if isinstance(root_child, dict) and root_child["id"] in self.blocks:
                block = self.blocks[root_child["id"]]
                config["page"][block.page]["layout"]["children"].append(root_child)

        blocks_items = list(
            self.blocks.items()
        )  # freeze as list to prevent concurrent re-renders from changing the dict during loop, see https://github.com/gradio-app/gradio/issues/9991
        for _id, block in blocks_items:
            block_config = self.config_for_block(_id, rendered_ids, block, renderable)
            if not block_config:
                continue
            config["components"].append(block_config)
            config["page"][block.page]["components"].append(block._id)

        dependencies = []
        for fn in self.fns.values():
            if renderable is None or fn.rendered_in == renderable:
                dependency_config = fn.get_config()
                if fn.launcher_hidden:
                    dependency_config["launcher_hidden"] = True
                if fn.launcher_api is not None:
                    dependency_config["launcher_api"] = fn.launcher_api._id
                if fn.launcher_message_output is not None:
                    dependency_config["launcher_message_output"] = (
                        fn.launcher_message_output
                    )
                dependencies.append(dependency_config)
                config["page"][fn.page]["dependencies"].append(dependency_config["id"])

        config["dependencies"] = dependencies
        return config

    def __copy__(self):
        new = BlocksConfig(self.root_block)
        new.blocks = copy.copy(self.blocks)
        new.fns = copy.copy(self.fns)
        new.fn_id = self.fn_id
        new.renderables = copy.copy(self.renderables)
        return new

    def attach_load_events(self, rendered_in: Renderable | None = None):
        """Add a load event for every component whose initial value requires a function call to set."""
        for component in self.blocks.values():
            if rendered_in is not None and component.rendered_in != rendered_in:
                continue
            if (
                isinstance(component, components.Component)
                and component.load_event_to_attach
            ):
                load_fn, triggers, inputs = component.load_event_to_attach
                has_target = len(triggers) > 0
                triggers += [(self.root_block, "load")]
                # Use set_event_trigger to avoid ambiguity between load class/instance method

                dep = self.set_event_trigger(
                    [EventListenerMethod(*trigger) for trigger in triggers],
                    load_fn,
                    inputs,
                    component,
                    no_target=False,
                    show_progress="hidden" if has_target else "full",
                )[0]
                component.load_event = dep.get_config()


@document("launch", "queue", "integrate", "load", "unload")
class Blocks(BlockContext, BlocksEvents, metaclass=BlocksMeta):
    """
    Blocks is Gradio's low-level API that allows you to create more custom web
    applications and demos than Interfaces (yet still entirely in Python).


    Compared to the Interface class, Blocks offers more flexibility and control over:
    (1) the layout of components (2) the events that
    trigger the execution of functions (3) data flows (e.g. inputs can trigger outputs,
    which can trigger the next level of outputs). Blocks also offers ways to group
    together related demos such as with tabs.


    The basic usage of Blocks is as follows: create a Blocks object, then use it as a
    context (with the "with" statement), and then define layouts, components, or events
    within the Blocks context. Finally, call the launch() method to launch the demo.

    Example:
        import gradio as gr
        def update(name):
            return f"Welcome to Gradio, {name}!"

        with gr.Blocks() as demo:
            gr.Markdown("Start typing below and then click **Run** to see the output.")
            with gr.Row():
                inp = gr.Textbox(placeholder="What is your name?")
                out = gr.Textbox()
            btn = gr.Button("Run")
            btn.click(fn=update, inputs=inp, outputs=out)

        demo.launch()
    Demos: blocks_hello, blocks_flipper, blocks_kinematics
    Guides: blocks-and-event-listeners, controlling-layout, state-in-blocks, more-blocks-features, using-blocks-like-functions
    """

    # stores references to all currently existing Blocks instances
    instances: weakref.WeakSet = weakref.WeakSet()

    @classmethod
    def get_instances(cls) -> list[Blocks]:
        """
        :return: list of all current instances.
        """
        return list(Blocks.instances)

    def __init__(
        self,
        analytics_enabled: bool | None = None,
        mode: str = "blocks",
        title: str | I18nData = "Gradio",
        fill_height: bool = False,
        fill_width: bool = False,
        delete_cache: tuple[int, int] | None = None,
        **kwargs,
    ):
        """
        Parameters:
            analytics_enabled: Whether to allow basic telemetry. If None, will use GRADIO_ANALYTICS_ENABLED environment variable or default to True.
            mode: A human-friendly name for the kind of Blocks or Interface being created. Used internally for analytics.
            title: The tab title to display when this is opened in a browser window.
            fill_height: Whether to vertically expand top-level child components to the height of the window. If True, expansion occurs when the scale value of the child components >= 1.
            fill_width: Whether to horizontally expand to fill container fully. If False, centers and constrains app to a maximum width. Only applies if this is the outermost `Blocks` in your Gradio app.
            delete_cache: A tuple corresponding [frequency, age] both expressed in number of seconds. Every `frequency` seconds, the temporary files created by this Blocks instance will be deleted if more than `age` seconds have passed since the file was created. For example, setting this to (86400, 86400) will delete temporary files every day. The cache will be deleted entirely when the server restarts. If None, no cache deletion will occur.
        """

        self._process_worker: Worker | None = None
        self.limiter = None
        self.encrypt = False
        self.mcp_server_obj: None | GradioMCPServer = None
        self.mcp_error: None | str = None
        self.share = False
        self.enable_queue = True
        self.max_threads = 40
        self.pending_streams = defaultdict(dict)
        self.pending_diff_streams = defaultdict(dict)
        # Per-run keys for streaming outputs, held weakly against the iterator
        # so that a finished run's key goes away with it. The iterators are
        # what call_function hands back, a generator, an async generator or a
        # SyncToAsyncIterator, all weak-referenceable and hashed by identity.
        self._stream_run_ids: weakref.WeakKeyDictionary[Any, str] = (
            weakref.WeakKeyDictionary()
        )
        self.show_error = True
        self.fill_height = fill_height
        self.fill_width = fill_width
        self.delete_cache = delete_cache
        self.extra_startup_events: list[Callable[..., Coroutine[Any, Any, Any]]] = []
        self.renderables: list[Renderable] = []
        self.state_holder: StateHolder
        self.custom_mount_path: str | None = None
        self.pwa = False
        self.resume_sessions = True
        self.mcp_server = False
        self.run_history = True

        # For analytics_enabled and allow_flagging: (1) first check for
        # parameter, (2) check for env variable, (3) default to True/"manual"
        self.analytics_enabled = (
            analytics_enabled
            if analytics_enabled is not None
            else analytics.analytics_enabled()
        )
        if self.analytics_enabled:
            t = threading.Thread(target=analytics.version_check)
            t.start()
        else:
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "True"
        self.enable_monitoring: bool | None = None

        deprecated_params = ["theme", "css", "css_paths", "js", "head", "head_paths"]
        deprecated_kwargs = {k: kwargs.pop(k) for k in deprecated_params if k in kwargs}
        if deprecated_kwargs:
            param_list = ", ".join(deprecated_kwargs.keys())
            warnings.warn(
                f"The parameters have been moved from the Blocks constructor to the launch() method in Gradio 6.0: {param_list}. "
                f"Please pass these parameters to launch() instead.",
                UserWarning,
                stacklevel=2,
            )
        self._deprecated_theme = deprecated_kwargs.get("theme")
        self._deprecated_css = deprecated_kwargs.get("css")
        self._deprecated_css_paths = deprecated_kwargs.get("css_paths")
        self._deprecated_js = deprecated_kwargs.get("js")
        self._deprecated_head = deprecated_kwargs.get("head")
        self._deprecated_head_paths = deprecated_kwargs.get("head_paths")

        if mode != "server":
            # Only `gr.Server` works without components: it has no user interface.
            _components_package.require("`gr.Blocks`")

        self.default_config = BlocksConfig(self)
        super().__init__(render=False, **kwargs)

        self.mode = mode
        self.is_running = False
        self.local_url = None
        self.share_url = None
        self.width = None
        self.height = None
        self.api_open = utils.get_space() is None

        self.space_id = utils.get_space()
        self.favicon_path = None
        self.auth = None
        self.dev_mode = bool(os.getenv("GRADIO_WATCH_DIRS", ""))
        self.app_id = random.getrandbits(64)
        self.upload_file_set = set()
        self.temp_file_sets = [self.upload_file_set]
        self.title = title

        # Only used when an Interface is loaded from a config
        self.predict = None
        self.input_components = None
        self.output_components = None
        self.__name__ = None
        self.api_mode = None

        self.progress_tracking = None
        self.ssl_verify = True
        self.allowed_paths = []
        self.blocked_paths = []
        self.root_path = os.environ.get("GRADIO_ROOT_PATH", "")
        self.proxy_urls = set()

        self.pages: list[tuple[str, str, bool]] = [("", "Home", True)]
        self.current_page = ""

        self.css = None
        self.js = None
        self.head = None
        self.theme = None  # type: ignore
        self.head_paths = None

        if self.analytics_enabled:
            data = {
                "mode": self.mode,
                "version": get_package_version(),
            }
            analytics.initiated_analytics(data)

        Blocks.instances.add(self)

        self.queue()

    @property
    def blocks(self) -> dict[int, Component | Block]:
        return self.default_config.blocks

    @blocks.setter
    def blocks(self, value: dict[int, Component | Block]):
        self.default_config.blocks = value

    @property
    def fns(self) -> dict[int, BlockFunction]:
        return self.default_config.fns

    def get_component(self, id: int) -> Component | BlockContext:
        comp = self.blocks[id]
        if not isinstance(comp, (components.Component, BlockContext)):
            raise TypeError(f"Block with id {id} is not a Component or BlockContext")
        return comp

    @property
    def _is_running_in_reload_thread(self):
        from gradio.cli.commands.reload import reload_thread

        return getattr(reload_thread, "running_reload", False)

    @classmethod
    def from_config(
        cls,
        config: BlocksConfigDict,
        fns: list[Callable],
        proxy_url: str,
    ) -> Blocks:
        """
        Factory method that creates a Blocks from a config and list of functions. Used
        internally by the gradio.external.load() method.

        Parameters:
        config: a dictionary containing the configuration of the Blocks.
        fns: a list of functions that are used in the Blocks. Must be in the same order as the dependencies in the config.
        proxy_url: an external url to use as a root URL when serving files for components in the Blocks.
        """
        config = copy.deepcopy(config)
        components_config = config["components"]
        original_mapping: dict[int, Block] = {}
        proxy_urls: set[str] = set()
        if httpx2.URL(proxy_url).host.endswith(".hf.space"):
            proxy_urls.add(proxy_url)

        def get_block_instance(id: int) -> Block:
            for block_config in components_config:
                if block_config["id"] == id:
                    break
            else:
                raise ValueError(f"Cannot find block with id {id}")
            cls = component_or_layout_class(block_config["props"]["name"])

            # If a Gradio app B is loaded into a Gradio app A, and B itself loads a
            # Gradio app C, then the proxy_urls of the components in A need to be the
            # URL of C, not B. The else clause below handles this case.
            if block_config["props"].get("proxy_url") is None:
                block_config["props"]["proxy_url"] = f"{proxy_url}/"
            postprocessed_value = block_config["props"].pop("value", None)

            constructor_args = cls.recover_kwargs(block_config["props"])
            block = cls(**constructor_args)
            block_proxy_url = block_config["props"]["proxy_url"]
            block.proxy_url = block_proxy_url
            if postprocessed_value is not None:
                block.value = processing_utils.move_files_to_cache(  # type: ignore
                    postprocessed_value, block, postprocess=True
                )
            # Only add proxy URLs that point to known Hugging Face Space
            # hosts to prevent SSRF via malicious configs.
            if httpx2.URL(block_proxy_url).host.endswith(".hf.space"):
                proxy_urls.add(block_proxy_url)
            if (
                _selectable := block_config["props"].pop("_selectable", None)
            ) is not None:
                block._selectable = _selectable  # type: ignore

            return block

        def iterate_over_children(children_list):
            for child_config in children_list:
                id = child_config["id"]
                block = get_block_instance(id)

                original_mapping[id] = block

                children = child_config.get("children")
                if children is not None:
                    if not isinstance(block, BlockContext):
                        raise ValueError(
                            f"Invalid config, Block with id {id} has children but is not a BlockContext."
                        )
                    with block:
                        iterate_over_children(children)

        derived_fields = [
            "types",
            "launcher_api",
            "launcher_message_output",
            "launcher_hidden",
        ]

        with Blocks(theme=config.get("theme", None)) as blocks:
            # ID 0 should be the root Blocks component
            original_mapping[0] = root_block = Context.root_block or blocks

            if "layout" in config:
                iterate_over_children(config["layout"].get("children", []))

            first_dependency = None

            # add the event triggers
            if "dependencies" not in config:
                raise ValueError(
                    "This config is missing the 'dependencies' field and cannot be loaded."
                )
            for dependency, fn in zip(config["dependencies"], fns, strict=False):
                # We used to add a "fake_event" to the config to cache examples
                # without removing it. This was causing bugs in calling gr.load
                # We fixed the issue by removing "fake_event" from the config in examples.py
                # but we still need to skip these events when loading the config to support
                # older demos
                if "trigger" in dependency and dependency["trigger"] == "fake_event":
                    continue
                for field in derived_fields:
                    dependency.pop(field, None)

                # older versions had a separate trigger field, but now it is part of the
                # targets field
                _targets = dependency.pop("targets")
                trigger = dependency.pop("trigger", None)
                is_then_event = False

                # This assumes that you cannot combine multiple .then() events in a single
                # gr.on() event, which is true for now. If this changes, we will need to
                # update this code.
                if not isinstance(_targets[0], int) and _targets[0][1] in [
                    "then",
                    "success",
                ]:
                    if len(_targets) != 1:
                        raise ValueError(
                            "This logic assumes that .then() events are not combined with other events in a single gr.on() event"
                        )
                    is_then_event = True

                dependency.pop("backend_fn")
                dependency.pop("documentation", None)
                dependency["inputs"] = [
                    original_mapping[i] for i in dependency["inputs"]
                ]
                dependency["outputs"] = [
                    original_mapping[o] for o in dependency["outputs"]
                ]
                dependency.pop("status_tracker", None)
                dependency.pop("zerogpu", None)
                # A stream with transport= needs its handler, which a loaded
                # config does not have
                dependency.pop("transport", None)
                dependency.pop("id", None)
                dependency.pop("rendered_in", None)
                dependency.pop("render_id", None)
                dependency.pop("every", None)

                # Older versions of Gradio had a show_api field, which has been replaced
                # by api_visibility.
                api_visibility = dependency.pop("api_visibility", None)
                if api_visibility is None:
                    show_api = dependency.pop("show_api", None)
                    if dependency["api_name"] is False:
                        api_visibility = "private"
                    elif show_api is True:
                        api_visibility = "public"
                    else:
                        api_visibility = "undocumented"
                    dependency["api_visibility"] = api_visibility

                dependency["preprocess"] = False
                dependency["postprocess"] = False
                if is_then_event:
                    targets = [EventListenerMethod(None, "then")]
                    dependency["trigger_after"] = dependency.pop("trigger_after")
                    dependency["trigger_only_on_success"] = dependency.pop(
                        "trigger_only_on_success"
                    )
                    dependency["trigger_only_on_failure"] = dependency.pop(
                        "trigger_only_on_failure", False
                    )
                    dependency["no_target"] = True
                else:
                    targets = [
                        EventListenerMethod(
                            t.__self__ if t.has_trigger else None,
                            t.event_name,
                        )
                        for t in Blocks.get_event_targets(
                            original_mapping, _targets, trigger
                        )
                    ]
                dependency = root_block.default_config.set_event_trigger(
                    targets=targets, fn=fn, **dependency
                )[0]
                if first_dependency is None:
                    first_dependency = dependency

            # Allows some use of Interface-specific methods with loaded Spaces
            if first_dependency and get_blocks_context():
                blocks.predict = [fns[0]]
                blocks.input_components = first_dependency.inputs
                blocks.output_components = first_dependency.outputs
                blocks.__name__ = "Interface"
                blocks.api_mode = True
        blocks.proxy_urls = proxy_urls
        return blocks

    def __str__(self):
        return self.__repr__()

    def __repr__(self):
        num_backend_fns = len([d for d in self.fns.values() if d.fn])
        repr = f"Gradio Blocks instance: {num_backend_fns} backend functions"
        repr += f"\n{'-' * len(repr)}"
        for d, dependency in self.fns.items():
            if dependency.fn:
                repr += f"\nfn_index={d}"
                repr += "\n inputs:"
                for block in dependency.inputs:
                    block = self.blocks[block._id]
                    repr += f"\n |-{block}"
                repr += "\n outputs:"
                for block in dependency.outputs:
                    block = self.blocks[block._id]
                    repr += f"\n |-{block}"
        return repr

    @property
    def expects_oauth(self):
        """Return whether the app expects user to authenticate via OAuth."""
        login_button = _components_package.loaded_class("login_button", "LoginButton")
        return getattr(self, "_expects_oauth", False) or (
            login_button is not None
            and any(isinstance(block, login_button) for block in self.blocks.values())
        )

    def unload(self, fn: Callable[..., Any]) -> None:
        """This listener is triggered when the user closes the tab, ending the user session. A refreshed tab keeps its session, so this only runs if the page does not reconnect within a few seconds. A page that loses its connection for longer than that and then comes back resumes its session, and this runs again when it closes, so `fn` should be safe to run more than once.
        It is useful for cleaning up resources when the app is closed.
        Parameters:
            fn: Callable function to run to clear resources. The function should not take any arguments and the output is not used.
        Example:
            import gradio as gr
            with gr.Blocks() as demo:
                gr.Markdown("# When you close the tab, hello will be printed to the console")
                demo.unload(lambda: print("hello"))
            demo.launch()
        """
        self.default_config.set_event_trigger(
            targets=[EventListenerMethod(None, "unload")],
            fn=fn,
            inputs=None,
            outputs=None,
            preprocess=False,
            postprocess=False,
            show_progress="hidden",
            api_name=None,
            js=None,
            no_target=True,
            batch=False,
            max_batch_size=4,
            cancels=None,
            collects_event_data=None,
            trigger_after=None,
            trigger_only_on_success=False,
            trigger_only_on_failure=False,
            trigger_mode="once",
            concurrency_limit="default",
            concurrency_id=None,
            api_visibility="private",
        )

    def render(self):
        root_context = get_blocks_context()
        if root_context is not None:
            root_block = root_context.root_block
            if self._id in root_context.blocks:
                raise DuplicateBlockError(
                    f"A block with id: {self._id} has already been rendered in the current Blocks."
                )
            overlapping_ids = set(root_context.blocks).intersection(self.blocks)
            for id in overlapping_ids:
                # State components are allowed to be reused between Blocks
                if not isinstance(self.blocks[id], components.State):
                    raise DuplicateBlockError(
                        "At least one block in this Blocks has already been rendered."
                    )

            for block in self.blocks.values():
                block.page = root_block.current_page
            root_context.blocks.update(self.blocks)
            dependency_offset = max(root_context.fns.keys(), default=-1) + 1
            existing_api_names = [
                dep.api_name
                for dep in root_context.fns.values()
                if isinstance(dep.api_name, str)
            ]
            for dependency in self.fns.values():
                dependency.page = root_block.current_page
                dependency._id += dependency_offset
                # Any event -- e.g. Blocks.load() -- that is triggered by this Blocks
                # should now be triggered by the root Blocks instead.
                dependency.targets = [
                    (root_block._id, event_name)
                    if target_id == self._id
                    else (target_id, event_name)
                    for target_id, event_name in dependency.targets
                ]
                api_name = dependency.api_name
                if isinstance(api_name, str):
                    api_name_ = utils.append_unique_suffix(
                        api_name,
                        existing_api_names,
                    )
                    if api_name != api_name_:
                        dependency.api_name = api_name_
                dependency.cancels = [c + dependency_offset for c in dependency.cancels]
                if dependency.trigger_after is not None:
                    dependency.trigger_after += dependency_offset
                # Recreate the cancel function so that it has the latest
                # dependency fn indices. This is necessary to properly cancel
                # events in the backend
                if dependency.cancels:
                    updated_cancels = [
                        root_context.fns[i].get_config() for i in dependency.cancels
                    ]
                    dependency.cancels = get_cancelled_fn_indices(updated_cancels)
                root_context.fns[dependency._id] = dependency
            root_context.fn_id = max(root_context.fns.keys(), default=-1) + 1
            root_block.temp_file_sets.extend(self.temp_file_sets)
            root_block.proxy_urls.update(self.proxy_urls)
            root_block.extra_startup_events.extend(self.extra_startup_events)

        render_context = get_render_context()
        if render_context is not None:
            render_context.children.extend(self.children)
        return self

    def is_callable(self, fn_index: int = 0) -> bool:
        """Checks if a particular Blocks function is callable (i.e. not stateful or a generator)."""
        block_fn = self.fns[fn_index]
        dependency = self.fns[fn_index]

        if inspect.isasyncgenfunction(block_fn.fn):
            return False
        if inspect.isgeneratorfunction(block_fn.fn):
            return False
        if any(block.stateful for block in dependency.inputs):
            return False
        return not any(block.stateful for block in dependency.outputs)

    def __call__(self, *inputs, fn_index: int = 0, api_name: str | None = None):
        """
        Allows Blocks objects to be called as functions. Supply the parameters to the
        function as positional arguments. To choose which function to call, use the
        fn_index parameter, which must be a keyword argument.

        Parameters:
        *inputs: the parameters to pass to the function
        fn_index: the index of the function to call (defaults to 0, which for Interfaces, is the default prediction function)
        api_name: The api_name of the dependency to call. Will take precedence over fn_index.
        """
        if api_name is not None:
            inferred_fn_index = next(
                (i for i, d in self.fns.items() if d.api_name == api_name),
                None,
            )
            if inferred_fn_index is None:
                raise InvalidApiNameError(
                    f"Cannot find a function with api_name {api_name}"
                )
            fn_index = inferred_fn_index
        if not (self.is_callable(fn_index)):
            raise ValueError(
                "This function is not callable because it is either stateful or is a generator. Please use the .launch() method instead to create an interactive user interface."
            )

        inputs = list(inputs)
        processed_inputs = self.serialize_data(fn_index, inputs)
        fn = self.fns[fn_index]
        if fn.batch:
            processed_inputs = [[inp] for inp in processed_inputs]

        outputs = client_utils.synchronize_async(
            self.process_api,
            block_fn=fn,
            inputs=processed_inputs,
            request=None,
            state={},
            explicit_call=True,
        )
        outputs = outputs["data"]

        if fn.batch:
            outputs = [out[0] for out in outputs]

        outputs = self.deserialize_data(fn_index, outputs)
        processed_outputs = utils.resolve_singleton(outputs)

        return processed_outputs

    async def call_function(
        self,
        block_fn: BlockFunction | int,
        processed_input: list[Any],
        iterator: AsyncIterator[Any] | None = None,
        requests: Request | list[Request] | None = None,
        event_id: str | None = None,
        event_data: EventData | None = None,
        in_event_listener: bool = False,
        state: SessionState | None = None,
        oauth_token: oauth.OAuthToken | None = None,
    ):
        """
        Calls function with given index and preprocessed input, and measures process time.
        Parameters:
            fn_index: index of function to call
            processed_input: preprocessed input to pass to function
            iterator: iterator to use if function is a generator
            requests: requests to pass to function
            event_id: id of event in queue
            event_data: data associated with event trigger
        """
        if isinstance(block_fn, int):
            block_fn = self.fns[block_fn]
        if not block_fn.fn:
            raise IndexError("function has no backend method.")
        is_generating = False
        request = requests[0] if isinstance(requests, list) else requests
        start = time.time()

        fn = utils.get_function_with_locals(
            fn=block_fn.fn,
            blocks=self,
            event_id=event_id,
            in_event_listener=in_event_listener,
            request=request,
            state=state,
        )

        if block_fn.sends_to_generator:
            return await self._send_to_stream_generator(
                block_fn,
                fn,
                processed_input,
                cast(utils.StreamGenerator | None, iterator),
                request,
                event_data,
                oauth_token,
                start,
            )

        if iterator is None:  # If not a generator function that has already run
            if block_fn.inputs_as_dict:
                processed_input = [
                    dict(zip(block_fn.inputs, processed_input, strict=False))
                ]

            processed_input, input_kwargs = _split_call_inputs(
                block_fn, processed_input
            )

            fn_to_analyze = cast(
                Callable,
                block_fn.renderable.fn if block_fn.renderable else block_fn.fn,
            )
            processed_input, input_kwargs = _merge_positional_keyword_inputs(
                fn_to_analyze, processed_input, input_kwargs
            )
            component_props = _get_component_props(
                block_fn, fn_to_analyze, processed_input
            )

            processed_input, progress_index, _, _ = special_args(
                fn_to_analyze,
                processed_input,
                request,
                event_data,
                component_props=component_props,
                token=oauth_token,
            )
            progress_tracker = (
                processed_input[progress_index] if progress_index is not None else None
            )

            if progress_tracker is not None and progress_index is not None:
                progress_tracker, fn = create_tracker(fn, progress_tracker.track_tqdm)
                processed_input[progress_index] = progress_tracker

            if input_kwargs:
                fn = partial(fn, **input_kwargs)

            if inspect.iscoroutinefunction(fn):
                prediction = await fn(*processed_input)
            else:
                prediction = await anyio.to_thread.run_sync(
                    fn, *processed_input, limiter=self.limiter
                )
        else:
            prediction = None

        if inspect.isgeneratorfunction(fn) or inspect.isasyncgenfunction(fn):
            try:
                if iterator is None:
                    iterator = cast(AsyncIterator[Any], prediction)
                if inspect.isgenerator(iterator):
                    iterator = utils.SyncToAsyncIterator(iterator, self.limiter)
                prediction = await utils.async_iteration(iterator)
                is_generating = True
            except StopAsyncIteration:
                n_outputs = len(block_fn.outputs)
                prediction = (
                    components._Keywords.FINISHED_ITERATING
                    if n_outputs == 1
                    else (components._Keywords.FINISHED_ITERATING,) * n_outputs
                )
                iterator = None

        duration = time.time() - start

        return {
            "prediction": prediction,
            "duration": duration,
            "is_generating": is_generating,
            "iterator": iterator,
        }

    async def _send_to_stream_generator(
        self,
        block_fn: BlockFunction,
        fn: Callable,
        processed_input: list[Any],
        generator: utils.StreamGenerator | None,
        request: Request | None,
        event_data: EventData | None,
        oauth_token: oauth.OAuthToken | None,
        start: float,
    ) -> dict[str, Any]:
        """
        `call_function` for a .stream() generator: the event's first chunk
        creates its generator, called with the special parameters only, and
        each chunk sends it the inputs' values (the value itself for one
        input, a tuple for several), getting its outputs back. The generator
        goes back as the call's iterator, which the queue keeps for the next
        chunk and closes when the event ends.
        """
        if generator is None:
            specials, progress_index, *_ = special_args(
                cast(Callable, block_fn.fn),
                [],
                request,
                event_data,
                token=oauth_token,
            )
            created = fn
            if progress_index is not None:
                # A gr.Progress of its own, as call_function gives an event
                specials[progress_index], created = create_tracker(
                    fn, specials[progress_index].track_tqdm
                )
            generator = utils.StreamGenerator(
                lambda: created(*specials),
                is_async=inspect.isasyncgenfunction(fn),
                run_in_thread=lambda f, *a: anyio.to_thread.run_sync(
                    f, *a, limiter=self.limiter
                ),
            )
        if block_fn.inputs_as_dict:
            value: Any = dict(zip(block_fn.inputs, processed_input, strict=False))
        else:
            value = (
                processed_input[0]
                if len(processed_input) == 1
                else tuple(processed_input)
            )
        prediction = await generator.step(value)
        ended = prediction is utils.StreamGenerator.ENDED
        if ended:
            # The completion carries what the last chunk showed, as a plain
            # function's stream and a generator event do (for the page, API
            # clients and run history); before any, the outputs stay as they are
            n_outputs = len(block_fn.outputs)
            if generator.last is not None:
                prediction = generator.last
            else:
                prediction = skip() if n_outputs == 1 else (skip(),) * n_outputs
        else:
            generator.last = prediction
        return {
            "prediction": prediction,
            "duration": time.time() - start,
            # The outputs are whole values each chunk, as a function's are
            "is_generating": False,
            "iterator": None if ended else generator,
        }

    def serialize_data(self, fn_index: int, inputs: list[Any]) -> list[Any]:
        dependency = self.fns[fn_index]
        processed_input = []

        def format_file(s):
            return FileData(path=s).model_dump()

        for i, block in enumerate(dependency.inputs):
            if not isinstance(block, components.Component):
                raise InvalidComponentError(
                    f"{block.__class__} Component not a valid input component."
                )
            api_info = block.api_info()
            if client_utils.value_is_file(api_info):
                serialized_input = client_utils.traverse(
                    inputs[i],
                    format_file,
                    lambda s: (
                        client_utils.is_filepath(s) or client_utils.is_http_url_like(s)
                    ),
                )
            else:
                serialized_input = inputs[i]
            processed_input.append(serialized_input)

        return processed_input

    def deserialize_data(self, fn_index: int, outputs: list[Any]) -> list[Any]:
        dependency = self.fns[fn_index]
        predictions = []

        for o, block in enumerate(dependency.outputs):
            if not isinstance(block, components.Component):
                raise InvalidComponentError(
                    f"{block.__class__} Component not a valid output component."
                )

            deserialized = client_utils.traverse(
                outputs[o], lambda s: s["path"], client_utils.is_file_obj
            )
            predictions.append(deserialized)

        return predictions

    def validate_inputs(self, block_fn: BlockFunction, inputs: list[Any]):
        dep_inputs = block_fn.inputs

        # This handles incorrect inputs when args are changed by a JS function
        # Only check not enough args case, ignore extra arguments (for now)
        # TODO: make this stricter?
        if len(inputs) < len(dep_inputs):
            name = (
                f" ({block_fn.name})"
                if block_fn.name and block_fn.name != "<lambda>"
                else ""
            )

            wanted_args = []
            received_args = []
            for block in dep_inputs:
                wanted_args.append(str(block))
            for inp in inputs:
                v = f'"{inp}"' if isinstance(inp, str) else str(inp)
                received_args.append(v)

            wanted = ", ".join(wanted_args)
            received = ", ".join(received_args)

            # JS func didn't pass enough arguments
            raise ValueError(
                f"""An event handler{name} didn't receive enough input values (needed: {len(dep_inputs)}, got: {len(inputs)}).
Check if the event handler calls a Javascript function, and make sure its return value is correct.
Wanted inputs:
    [{wanted}]
Received inputs:
    [{received}]"""
            )

    @staticmethod
    def _format_processing_error(
        block_fn: BlockFunction,
        index: int,
        block: Block,
        value: Any,
        is_input: bool,
        original_error: Exception,
    ) -> str:
        name = (
            f' (named "{block_fn.name}")'
            if block_fn.name and block_fn.name != "<lambda>"
            else ""
        )
        blocks = block_fn.inputs if is_input else block_fn.outputs
        components_list = ", ".join(b.get_block_name() for b in blocks)

        value_repr = repr(value)
        if len(value_repr) > 200:
            value_repr = value_repr[:200] + "..."

        kind = "input" if is_input else "output"
        stage = "preprocess" if is_input else "postprocess"
        verb = "passed to" if is_input else "returned from"

        method = getattr(block, "preprocess" if is_input else "postprocess", None)
        expected_type = None
        if method is not None:
            try:
                params = list(inspect.signature(method).parameters.values())
                if params and params[0].annotation is not inspect.Parameter.empty:
                    annotation = params[0].annotation
                    expected_type = (
                        annotation
                        if isinstance(annotation, str)
                        else getattr(annotation, "__name__", str(annotation))
                    )
            except (ValueError, TypeError):
                expected_type = None

        expected_clause = (
            f"Expected a `{expected_type}`, but the" if expected_type else "The"
        )
        return (
            f"Could not {stage} {kind} component at index {index} "
            f"(a `{block.get_block_name()}` component) of the event handler{name} "
            f"with {kind} components: [{components_list}].\n\n"
            f"{expected_clause} value {verb} the event handler was: {value_repr} "
            f"(of type `{type(value).__name__}`).\n\n"
            f"Original error: {type(original_error).__name__}: {original_error}"
        )

    async def preprocess_data(
        self,
        block_fn: BlockFunction,
        inputs: list[Any],
        state: SessionState | None,
        explicit_call: bool = False,
    ):
        state = state or SessionState(self)

        self.validate_inputs(block_fn, inputs)

        processed_input = []
        for i, block in enumerate(block_fn.inputs):
            if not isinstance(block, components.Component):
                raise InvalidComponentError(
                    f"{block.__class__} Component not a valid input component."
                )
            if block.stateful:
                processed_input.append(state[block._id])
            else:
                # An update replaces the session's block with one that has its
                # own `_id`, so keep the id of the input itself.
                input_id = block._id
                if input_id in state:
                    block = state[input_id]

                is_prop_input = i in block_fn.component_prop_inputs
                if is_prop_input:
                    processing_utils.check_all_files_in_cache(inputs[i])
                value_to_process = (
                    inputs[i].get("value", None) if is_prop_input else inputs[i]
                )

                from gradio.profiling import trace_phase

                async with trace_phase("preprocess_move_to_cache"):
                    inputs_cached = await processing_utils.async_move_files_to_cache(
                        value_to_process,
                        block,
                        check_in_upload_folder=not explicit_call,
                    )
                if getattr(block, "data_model", None) and inputs_cached is not None:
                    data_model = cast(
                        Union[GradioModel, GradioRootModel], block.data_model
                    )
                    inputs_cached = data_model.model_validate(
                        inputs_cached, context={"validate_meta": True}
                    )
                if isinstance(inputs_cached, (GradioModel, GradioRootModel)):
                    inputs_serialized = inputs_cached.model_dump()
                else:
                    inputs_serialized = inputs_cached

                if input_id not in state:
                    state[input_id] = block
                state._update_value_in_config(input_id, inputs_serialized)

                if block_fn.preprocess:
                    try:
                        processed_value = await anyio.to_thread.run_sync(
                            block.preprocess, inputs_cached, limiter=self.limiter
                        )
                    except Error:
                        raise
                    except Exception as err:
                        raise ComponentProcessingError(
                            self._format_processing_error(
                                block_fn,
                                i,
                                block,
                                value_to_process,
                                is_input=True,
                                original_error=err,
                            )
                        ) from err
                else:
                    processed_value = inputs_serialized

                if is_prop_input:
                    inputs[i]["value"] = processed_value
                    processed_input.append(inputs[i])
                else:
                    processed_input.append(processed_value)
        return processed_input

    def validate_outputs(self, block_fn: BlockFunction, predictions: Any | list[Any]):
        dep_outputs = block_fn.outputs

        if not isinstance(predictions, (list, tuple)):
            predictions = [predictions]

        if len(predictions) != len(dep_outputs):
            name = (
                f" ({block_fn.name})"
                if block_fn.name and block_fn.name != "<lambda>"
                else ""
            )

            wanted_args = []
            received_args = []
            for block in dep_outputs:
                wanted_args.append(str(block.get_block_class()))
            for pred in predictions:
                v = f'"{pred}"' if isinstance(pred, str) else str(pred)
                received_args.append(v)

            wanted = ", ".join(wanted_args)
            received = ", ".join(received_args)

            if len(predictions) < len(dep_outputs):
                raise ValueError(
                    f"""A  function{name} didn't return enough output values (needed: {len(dep_outputs)}, returned: {len(predictions)}).
    Output components:
        [{wanted}]
    Output values returned:
        [{received}]"""
                )
            else:
                if len(predictions) == 1 and predictions[0] is None:
                    # do not throw error if the function did not return anything
                    # https://github.com/gradio-app/gradio/issues/9742
                    return
                warnings.warn(
                    f"""A function{name} returned too many output values (needed: {len(dep_outputs)}, returned: {len(predictions)}). Ignoring extra values.
    Output components:
        [{wanted}]
    Output values returned:
        [{received}]"""
                )

    async def postprocess_data(
        self,
        block_fn: BlockFunction,
        predictions: list | dict,
        state: SessionState | None,
    ) -> list[Any]:
        from gradio.components.api_component import Api
        from gradio.profiling import trace_phase

        state = state or SessionState(self)
        if (
            isinstance(predictions, dict)
            and predictions == skip()
            and len(block_fn.outputs) > 1
        ):
            # For developer convenience, if a function returns a single skip() with multiple outputs,
            # we will skip updating all outputs.
            predictions = [skip()] * len(block_fn.outputs)
        if isinstance(predictions, dict) and len(predictions) > 0:
            predictions = convert_component_dict_to_list(
                list(block_fn.outputs), predictions
            )

        if len(block_fn.outputs) == 1 and not block_fn.batch:
            predictions = [
                predictions,
            ]

        self.validate_outputs(block_fn, predictions)

        if block_fn.is_validator_function:
            return list(predictions[: len(block_fn.outputs)])

        output = []
        for i, block in enumerate(block_fn.outputs):
            try:
                if predictions[i] is components._Keywords.FINISHED_ITERATING:
                    output.append(None)
                    continue
            except (IndexError, KeyError) as err:
                raise ValueError(
                    "Number of output components does not match number "
                    f"of values returned from from function {block_fn.name}"
                ) from err

            if block.stateful:
                prediction_value = predictions[i]
                if utils.is_prop_update(prediction_value):
                    # Support gr.update(value=...) for State components
                    if "value" in prediction_value:
                        state[block._id] = prediction_value["value"]
                else:
                    state[block._id] = prediction_value
                output.append(None)
            else:
                prediction_value = predictions[i]
                if utils.is_prop_update(
                    prediction_value
                ):  # if update is passed directly (deprecated), remove Nones
                    prediction_value = utils.delete_none(
                        prediction_value, skip_value=True
                    )

                if isinstance(prediction_value, Block):
                    prediction_value = prediction_value.constructor_args.copy()
                    prediction_value["__type__"] = "update"
                elif isinstance(prediction_value, SimpleNamespace) and getattr(
                    prediction_value, "_is_component_update", False
                ):
                    prediction_value = vars(prediction_value).copy()
                    keys = inspect.signature(block.__class__.__init__).parameters.keys()
                    prediction_value = {
                        k: v for k, v in prediction_value.items() if k in keys
                    }
                    prediction_value["__type__"] = "update"
                if (
                    isinstance(block, Api)
                    and isinstance(prediction_value, dict)
                    and prediction_value == skip()
                ):
                    # gr.api() output has no props, so gr.skip() leaves it as is
                    pass
                elif utils.is_prop_update(prediction_value):
                    # The output block may be absent from the session config if
                    # the app was hot-reloaded mid-run and this component was
                    # added by the reload; fall back to the block's own args.
                    base_block = state.get(block._id, block)
                    kwargs = base_block.constructor_args.copy()
                    kwargs.update(prediction_value)
                    kwargs.pop("value", None)
                    kwargs.pop("__type__")
                    kwargs["render"] = False

                    state[block._id] = block.__class__(**kwargs)
                    state._update_config(block._id)
                    prediction_value = postprocess_update_dict(
                        block=state[block._id],
                        update_dict=prediction_value,
                        postprocess=block_fn.postprocess,
                    )
                    if "value" in prediction_value:
                        state._update_value_in_config(
                            block._id, prediction_value.get("value")
                        )
                elif block_fn.postprocess:
                    if not isinstance(block, components.Component):
                        raise InvalidComponentError(
                            f"{block.__class__} Component not a valid output component."
                        )
                    # An update replaces the session's block with one that has
                    # its own `_id`, so keep the id of the output itself.
                    output_id = block._id
                    if output_id in state:
                        block = state[output_id]
                    try:
                        prediction_value = await anyio.to_thread.run_sync(
                            block.postprocess, prediction_value, limiter=self.limiter
                        )
                    except Error:
                        raise
                    except Exception as err:
                        raise ComponentProcessingError(
                            self._format_processing_error(
                                block_fn,
                                i,
                                block,
                                predictions[i],
                                is_input=False,
                                original_error=err,
                            )
                        ) from err
                    if isinstance(prediction_value, (GradioModel, GradioRootModel)):
                        prediction_value_serialized = prediction_value.model_dump()
                    else:
                        prediction_value_serialized = prediction_value
                    async with trace_phase("postprocess_update_state_in_config"):
                        prediction_value_serialized = (
                            await processing_utils.async_move_files_to_cache(
                                prediction_value_serialized,
                                block,
                                postprocess=True,
                            )
                        )
                        if output_id not in state:
                            state[output_id] = block
                        state._update_value_in_config(
                            output_id, prediction_value_serialized
                        )
                elif not block_fn.postprocess:
                    if block._id not in state:
                        state[block._id] = block
                    state._update_value_in_config(block._id, prediction_value)
                async with trace_phase("postprocess_move_to_cache"):
                    outputs_cached = await processing_utils.async_move_files_to_cache(
                        prediction_value,
                        block,
                        postprocess=True,
                    )
                output.append(outputs_cached)

        return output

    def _stream_run_key(self, iterator: Any) -> str:
        """Return the key of the streaming run that `iterator` is driving.

        The key goes into the playlist URL, so it has to hold for every chunk of
        a run and never repeat. `id()` only holds while the object is alive, so
        the key is held weakly against the iterator and dies with it instead.
        """
        run = self._stream_run_ids.get(iterator)
        if run is None:
            run = uuid.uuid4().hex
            self._stream_run_ids[iterator] = run
        return run

    def _drop_run_streams(self, session_hash: str | None, iterator: Any) -> None:
        """Close out the streaming state of the run `iterator` was driving.

        For a run that reaches no final chunk: it raised, was cancelled, or its
        client went away. Its streams are ended but stay, since the playlist is
        fetched after the run ends; its diff state goes, nothing reads it again.
        """
        if session_hash is None or iterator is None:
            return
        run = self._stream_run_ids.get(iterator)
        if run is None:
            return
        self._drop_run(session_hash, run)

    def _drop_run(self, session_hash: str, run: str) -> None:
        for stream in self.pending_streams.get(session_hash, {}).get(run, {}).values():
            stream.end_stream()
        self._pop_run_diffs(session_hash, run)

    async def _finish_run_streams(
        self, session_hash: str | None, iterator: Any
    ) -> None:
        """Complete the streams of a run nobody will continue: a generator called
        through the run route yields once and is dropped, so what it produced is
        all there is, and it has to come out whole rather than be cut off."""
        if session_hash is None or iterator is None:
            return
        run = self._stream_run_ids.get(iterator)
        if run is None:
            return
        streams = self.pending_streams.get(session_hash, {}).get(run, {})
        try:
            for output_id, stream in streams.items():
                block = self.blocks[output_id]
                if isinstance(block, components.StreamingOutput):
                    await self._finish_stream(
                        block, stream, self._stream_id(session_hash, run, output_id)
                    )
                else:
                    stream.end_stream()
        finally:
            # A flush that raises must not strand the streams after it: without
            # an event id the caller's handler cannot resolve this run either.
            self._drop_run(session_hash, run)

    @staticmethod
    def _stream_id(session_hash: str, run: str, output_id: int) -> str:
        return f"{session_hash}/{run}/{output_id}/playlist.m3u8"

    @staticmethod
    async def _finish_stream(
        block: components.StreamingOutput, stream: MediaStream, stream_id: str
    ) -> None:
        try:
            await stream.add_segment(await block.flush_stream_output(stream_id))
        finally:
            # A flush that fails still has to end the stream, or the playlist
            # never gets its #EXT-X-ENDLIST and the client polls something that
            # will not grow again.
            stream.end_stream()

    def _pop_run_diffs(self, session_hash: str, run: str) -> None:
        """Drop a run's diff state, and its session's dict if that leaves it empty."""
        runs = self.pending_diff_streams.get(session_hash)
        if runs is None:
            return
        runs.pop(run, None)
        if not runs:
            del self.pending_diff_streams[session_hash]

    async def handle_streaming_outputs(
        self,
        block_fn: BlockFunction,
        data: list,
        session_hash: str | None,
        run: str | None,
        root_path: str | None = None,
        final: bool = False,
    ) -> list:
        if session_hash is None or run is None:
            return data
        # Filed only once an output opens a stream, so a run with no streaming
        # output never touches this dict
        stream_run: dict[int, MediaStream] = self.pending_streams.get(
            session_hash, {}
        ).get(run, {})

        # A WebRTC stream's media goes over its peer connection; a value here
        # comes from a client's call with a file, which gets a file back
        media_output = (block_fn.transport or {}).get("media_output")
        for i, block in enumerate(block_fn.outputs):
            output_id = block._id
            if (
                isinstance(block, components.StreamingOutput)
                and block.streaming
                and not utils.is_prop_update(data[i])
                and i != media_output
            ):
                # Nothing to finalize if this output never opened a stream:
                # the session may have been dropped on disconnect, or every
                # chunk before this one may have been a prop update. Falling
                # through would leave `first_chunk` true and build a fresh
                # stream that nothing ever ends.
                if final and stream_run.get(output_id) is None:
                    continue
                stream_id = self._stream_id(session_hash, run, output_id)
                first_chunk = output_id not in stream_run
                binary_data, output_data = await block.stream_output(
                    data[i],
                    stream_id,
                    first_chunk,
                )
                if first_chunk:
                    desired_output_format = None
                    if orig_name := output_data.get("orig_name"):
                        desired_output_format = Path(orig_name).suffix[1:]
                    stream_run = self.pending_streams[session_hash].setdefault(run, {})
                    stream = MediaStream(desired_output_format=desired_output_format)
                    stream_run[output_id] = stream
                    # A finalize handle runs once and disarms, so ending the
                    # stream releases the encoder and leaves nothing armed; the
                    # unarmed case is interpreter exit, since a discarded
                    # stream is ended by the session cleanup first.
                    stream.on_end.append(
                        weakref.finalize(stream, block.end_stream_output, stream_id)
                    )

                await stream_run[output_id].add_segment(binary_data)
                if final:
                    await self._finish_stream(block, stream_run[output_id], stream_id)
                output_data = await processing_utils.async_move_files_to_cache(
                    output_data,
                    block,
                    postprocess=True,
                )
                if root_path is not None:
                    output_data = processing_utils.add_root_url(
                        output_data, root_path, None
                    )
                data[i] = output_data

        return data

    def handle_streaming_diffs(
        self,
        block_fn: BlockFunction,
        data: list,
        session_hash: str | None,
        run: str | None,
        final: bool,
        simple_format: bool = False,
    ) -> list:
        if session_hash is None or run is None:
            return data
        first_run = run not in self.pending_diff_streams[session_hash]
        if first_run:
            self.pending_diff_streams[session_hash][run] = [None] * len(data)
        last_diffs = self.pending_diff_streams[session_hash][run]
        if len(last_diffs) < len(block_fn.outputs):
            # The number of outputs can grow mid-run if the app was
            # hot-reloaded while this function was generating
            last_diffs.extend([None] * (len(block_fn.outputs) - len(last_diffs)))

        for i in range(len(block_fn.outputs)):
            if final:
                data[i] = last_diffs[i]
                continue

            if first_run:
                last_diffs[i] = data[i]
            else:
                prev_chunk = last_diffs[i]
                last_diffs[i] = data[i]
                if not simple_format:
                    data[i] = utils.diff(prev_chunk, data[i])

        if final:
            self._pop_run_diffs(session_hash, run)

        return data

    async def process_api(
        self,
        block_fn: BlockFunction | int,
        inputs: list[Any],
        state: SessionState | None = None,
        request: Request | list[Request] | None = None,
        iterator: AsyncIterator | None = None,
        session_hash: str | None = None,
        event_id: str | None = None,
        event_data: EventData | None = None,
        in_event_listener: bool = True,
        simple_format: bool = False,
        explicit_call: bool = False,
        root_path: str | None = None,
        oauth_token: oauth.OAuthToken | None = None,
        keeps_run: bool | None = None,
    ) -> dict[str, Any]:
        """
        Processes API calls from the frontend. First preprocesses the data,
        then runs the relevant function, then postprocesses the output.

        Parameters:
            fn_index: Index of function to run.
            inputs: input data received from the frontend
            state: data stored from stateful components for session (key is input block id)
            request: the gr.Request object containing information about the network request (e.g. IP address, headers, query parameters, username)
            iterators: the in-progress iterators for each generator function (key is function index)
            event_id: id of event that triggered this API call
            event_data: data associated with the event trigger itself
            in_event_listener: whether this API call is being made in response to an event listener
            explicit_call: whether this call is being made directly by calling the Blocks function, instead of through an event listener or API route
            root_path: if provided, the root path of the server. All file URLs will be prefixed with this path.
            keeps_run: whether a later call continues this run (see `route_utils.RunStep`), so that the diffs of its streamed outputs are kept for it. If None, a call with an `event_id` keeps its run.

        Returns a dictionary with the following keys:
            - "data": the output data from the function
            - "is_generating": whether the function is generating output
            - "iterator": the iterator for the function
            - "duration": the duration of the function call
            - "average_duration": the average duration of the function call
            - "render_config": the render config for the function
        """
        if isinstance(block_fn, int):
            block_fn = self.fns[block_fn]
        batch = block_fn.batch
        state_ids_to_track, hashed_values = self.get_state_ids_to_track(block_fn, state)
        changed_state_ids = []
        LocalContext.blocks.set(self)

        if batch:
            max_batch_size = block_fn.max_batch_size
            batch_sizes = [len(inp) for inp in inputs]
            batch_size = batch_sizes[0]
            manual_cache_used = False
            if inspect.isasyncgenfunction(block_fn.fn) or inspect.isgeneratorfunction(
                block_fn.fn
            ):
                raise ValueError("Gradio does not support generators in batch mode.")
            if not all(x == batch_size for x in batch_sizes):
                raise ValueError(
                    f"All inputs to a batch function must have the same length but instead have sizes: {batch_sizes}."
                )
            if batch_size > max_batch_size:
                raise ValueError(
                    f"Batch size ({batch_size}) exceeds the max_batch_size for this function ({max_batch_size})"
                )
            inputs = [
                await self.preprocess_data(block_fn, list(i), state, explicit_call)
                for i in zip(*inputs, strict=False)
            ]
            with TrackManualCacheUsage():
                async with self._queue.flush_event_forwarder():
                    result = await self.call_function(
                        block_fn,
                        list(zip(*inputs, strict=False)),
                        None,
                        request,
                        event_id,
                        event_data,
                        in_event_listener,
                        state,
                        oauth_token,
                    )
                manual_cache_used = used_manual_cache()
            preds = result["prediction"]
            data = [
                await self.postprocess_data(block_fn, list(o), state)
                for o in zip(*preds, strict=False)
            ]
            if root_path is not None:
                data = processing_utils.add_root_url(data, root_path, None)
            data = list(zip(*data, strict=False))
            is_generating, iterator = None, None
        else:
            from gradio.profiling import trace_phase

            old_iterator = iterator
            manual_cache_used = False
            if old_iterator and not block_fn.sends_to_generator:
                inputs = []
            else:
                async with trace_phase("preprocess"):
                    inputs = await self.preprocess_data(
                        block_fn, inputs, state, explicit_call
                    )
            was_generating = (
                old_iterator is not None and not block_fn.sends_to_generator
            )
            with TrackManualCacheUsage():
                async with (
                    trace_phase("fn_call"),
                    self._queue.flush_event_forwarder(),
                ):
                    result = await self.call_function(
                        block_fn,
                        inputs,
                        old_iterator,
                        request,
                        event_id,
                        event_data,
                        in_event_listener,
                        state,
                        oauth_token,
                    )
                manual_cache_used = used_manual_cache()

            async with trace_phase("postprocess"):
                data = await self.postprocess_data(
                    block_fn, result["prediction"], state
                )
            if state:
                changed_state_ids = [
                    state_id
                    for hash_value, state_id in zip(
                        hashed_values, state_ids_to_track, strict=False
                    )
                    if hash_value != utils.deep_hash(state[state_id])
                ]

            if root_path is not None:
                data = processing_utils.add_root_url(data, root_path, None)
            is_generating, iterator = result["is_generating"], result["iterator"]
            if is_generating or was_generating:
                run = (
                    self._stream_run_key(old_iterator if was_generating else iterator)
                    if session_hash is not None
                    else None
                )
                try:
                    async with trace_phase("streaming_diff"):
                        data = await self.handle_streaming_outputs(
                            block_fn,
                            data,
                            session_hash=session_hash,
                            run=run,
                            root_path=root_path,
                            final=not is_generating,
                        )
                        # Diff state serves the later calls of a run, which can
                        # only be fetched under an event id. A call without one,
                        # or one that is a run of its own (a stream's chunk),
                        # gets full values, which is what its clients expect.
                        keeps = event_id is not None and (
                            keeps_run if keeps_run is not None else True
                        )
                        data = self.handle_streaming_diffs(
                            block_fn,
                            data,
                            session_hash=session_hash,
                            run=run if keeps else None,
                            final=not is_generating,
                            simple_format=simple_format,
                        )
                except BaseException:
                    # The callers' handlers find a run through
                    # `app.iterators`, which is assigned only once this has
                    # returned, so on a first call they cannot.
                    if session_hash is not None and run is not None:
                        self._drop_run(session_hash, run)
                    raise

        if not manual_cache_used:
            block_fn.total_runtime += result["duration"]
            block_fn.total_runs += 1
        output = {
            "data": data,
            "is_generating": is_generating,
            "iterator": iterator,
            "duration": result["duration"],
            "average_duration": (
                block_fn.total_runtime / block_fn.total_runs
                if block_fn.total_runs > 0
                else None
            ),
            "render_config": None,
            "changed_state_ids": changed_state_ids,
            "used_cache": "partial" if manual_cache_used else None,
        }
        if block_fn.renderable and state:
            output["render_config"] = state.blocks_config.get_config(
                block_fn.renderable
            )
            output["render_config"]["render_id"] = block_fn.renderable._id
            if root_path is not None:
                output["render_config"] = processing_utils.add_root_url(
                    output["render_config"], root_path, None
                )

        return output

    def get_state_ids_to_track(
        self, block_fn: BlockFunction, state: SessionState | None
    ) -> tuple[list[int], list]:
        if state is None:
            return [], []
        state_ids_to_track = []
        hashed_values = []
        for block in block_fn.outputs:
            if block.stateful and any(
                (block._id, "change") in fn.targets
                for fn in state.blocks_config.fns.values()
            ):
                value = state[block._id]
                state_ids_to_track.append(block._id)
                hashed_values.append(utils.deep_hash(value))
        return state_ids_to_track, hashed_values

    def create_limiter(self):
        self.limiter = (
            None
            if self.max_threads == 40
            else CapacityLimiter(total_tokens=self.max_threads)
        )

    def get_config(self):  # ty: ignore[incompatible-method-override]
        return {"type": "column"}

    def get_config_file(self) -> BlocksConfigDict:
        footer_links = getattr(self, "footer_links", [])
        if self.mode == "server" and (
            not getattr(self, "run_history", True)
            or not _components_package.is_installed()
        ):
            # The Runs page ships with gradio_components.
            footer_links = [link for link in footer_links if link != "runs"]
        config: BlocksConfigDict = {
            "version": VERSION,
            "api_prefix": API_PREFIX,
            "mode": self.mode,
            "app_id": self.app_id,
            "app_key": app_fingerprint(self, refresh=True),
            "dev_mode": self.dev_mode,
            "analytics_enabled": self.analytics_enabled,
            "components": [],
            "css": self.css,
            "connect_heartbeat": False,
            "js": self.js,
            "head": self.head,
            "title": self.title or "Gradio",
            "space_id": self.space_id,
            # Off Spaces, the login routes are mocked and give no real token.
            "oauth_available": self.space_id is not None and self.expects_oauth,
            "enable_queue": True,  # launch attributes
            "show_error": getattr(self, "show_error", False),
            "footer_links": footer_links,
            "run_history": getattr(self, "run_history", True),
            "is_colab": utils.colab_check(),
            "max_file_size": getattr(self, "max_file_size", None),
            "stylesheets": getattr(self, "stylesheets", []),
            "theme": self.theme.name if self.theme is not None else None,
            "protocol": "sse_v3",
            "supported_protocols": ["sse_v3", "sse_v4"],
            "browser_streams": utils.get_browser_streams(),
            "body_css": {  # type: ignore
                "body_background_fill": self.theme._get_computed_value(
                    "body_background_fill"
                ),
                "body_text_color": self.theme._get_computed_value("body_text_color"),
                "body_background_fill_dark": self.theme._get_computed_value(
                    "body_background_fill_dark"
                ),
                "body_text_color_dark": self.theme._get_computed_value(
                    "body_text_color_dark"
                ),
            }
            if getattr(self, "theme", None) is not None
            else None,
            "fill_height": self.fill_height,
            "fill_width": self.fill_width,
            "theme_hash": getattr(self, "theme_hash", None),  # type: ignore
            "pwa": self.pwa,
            "resume_sessions": self.resume_sessions,
            "pages": self.pages,  # type: ignore
            "page": {},
            "mcp_server": self.mcp_server,
            "i18n_translations": (
                getattr(self.i18n_instance, "translations_dict", None)
                if getattr(self, "i18n_instance", None) is not None
                else None
            ),
        }
        config.update(self.default_config.get_config())
        config["connect_heartbeat"] = utils.connect_heartbeat(
            config, self.blocks.values(), self.fns.values()
        )
        return config

    def __enter__(self):
        render_context = get_render_context()
        if render_context is None:
            Context.root_block = self
        self.parent = render_context
        set_render_context(self)
        self.exited = False
        return self

    def __exit__(self, exc_type: type[BaseException] | None = None, *args):
        if exc_type is not None:
            set_render_context(None)
            Context.root_block = None
            return
        super().fill_expected_parents()
        set_render_context(self.parent)
        # Configure the load events before root_block is reset
        self.default_config.attach_load_events()
        if self.parent is None:
            Context.root_block = None
        else:
            self.parent.children.extend(self.children)
        self.config = self.get_config_file()
        self.app = App.create_app(self, mcp_server=False)
        self.progress_tracking = any(
            block_fn.tracks_progress for block_fn in self.fns.values()
        )
        self.page = ""
        self.validate_navbar_settings()
        self.exited = True

    def clear(self):
        """Resets the layout of the Blocks object."""
        self.default_config.blocks = {}
        self.default_config.fns = {}
        self.children = []
        return self

    @document()
    def queue(
        self,
        status_update_rate: float | Literal["auto"] = "auto",
        api_open: bool | None = None,
        max_size: int | None = None,
        *,
        default_concurrency_limit: int | None | Literal["not_set"] = "not_set",
    ):
        """
        By enabling the queue you can control when users know their position in the queue, and set a limit on maximum number of events allowed.
        Parameters:
            status_update_rate: If "auto", Queue will send status estimations to all clients whenever a job is finished. Otherwise Queue will send status at regular intervals set by this parameter as the number of seconds.
            api_open: If True, the REST routes of the backend will be open, allowing requests made directly to those endpoints to skip the queue.
            max_size: The maximum number of events the queue will store at any given moment. If the queue is full, new events will not be added and a user will receive a message saying that the queue is full. If None, the queue size will be unlimited.
            default_concurrency_limit: The default value of `concurrency_limit` to use for event listeners that don't specify a value. Can be set by environment variable GRADIO_DEFAULT_CONCURRENCY_LIMIT. Defaults to 1 if not set otherwise.
        Example: (Blocks)
            with gr.Blocks() as demo:
                button = gr.Button(label="Generate Image")
                button.click(fn=image_generator, inputs=gr.Textbox(), outputs=gr.Image())
            demo.queue(max_size=10)
            demo.launch()
        Example: (Interface)
            demo = gr.Interface(image_generator, gr.Textbox(), gr.Image())
            demo.queue(max_size=20)
            demo.launch()
        """
        if api_open is not None:
            self.api_open = api_open
        self._queue = queueing.Queue(
            live_updates=status_update_rate == "auto",
            concurrency_count=self.max_threads,
            update_intervals=status_update_rate if status_update_rate != "auto" else 1,
            max_size=max_size,
            blocks=self,
            default_concurrency_limit=default_concurrency_limit,
        )
        self.app = App.create_app(self, mcp_server=False)
        return self

    def validate_queue_settings(self):
        for dep in self.fns.values():
            for i in dep.cancels:
                if not self.fns[i].queue:
                    raise ValueError(
                        "Queue needs to be enabled! "
                        "You may get this error by either 1) passing a function that uses the yield keyword "
                        "into an interface without enabling the queue or 2) defining an event that cancels "
                        "another event without enabling the queue. Both can be solved by calling .queue() "
                        "before .launch()"
                    )

    def validate_navbar_settings(self):
        """Validates that only one Navbar component exists per page."""
        Navbar = _components_package.loaded_class("navbar", "Navbar")  # noqa: N806
        if Navbar is None:
            return

        navbar_pages = set()
        for block in self.blocks.values():
            if isinstance(block, Navbar):
                if block.page in navbar_pages:
                    raise ValueError(
                        f"Only one gr.Navbar component can exist per page. "
                        f"Found multiple Navbar components on page '{block.page or 'Home'}'. "
                        "Please remove the extra Navbar components."
                    )
                navbar_pages.add(block.page)

    def _set_html_css_theme_variables(self):
        self.theme_css = self.theme._get_theme_css()
        self.stylesheets = self.theme._stylesheets
        theme_hasher = hashlib.sha256()
        theme_hasher.update(self.theme_css.encode("utf-8"))
        self.theme_hash = theme_hasher.hexdigest()
        css_paths = utils.none_or_singleton_to_list(self.css_paths)
        for css_path in css_paths or []:
            self.css = self.css or ""
            with open(css_path, encoding="utf-8") as css_file:
                self.css += "\n" + css_file.read()

        head_paths = utils.none_or_singleton_to_list(self.head_paths)
        for head_path in head_paths or []:
            self.head = self.head or ""
            with open(head_path, encoding="utf-8") as head_file:
                self.head += "\n" + head_file.read()

    def _resolve_ssr_mode(
        self,
        ssr_mode: bool | None,
        disable_when_multi_page: bool = True,
        default: bool = True,
    ) -> bool:
        """
        Resolves whether to render with SSR. An explicit `ssr_mode` wins, then the
        GRADIO_SSR_MODE environment variable, then `default`. By default, SSR is only
        used when a Node release with the latest security fixes is found; otherwise the
        app silently falls back to client-side rendering. If SSR was explicitly
        requested, an older Node release is still used (with a warning), and only a
        missing Node install or SSR build falls back.
        """
        if ssr_mode is None and (
            env_ssr_mode := os.getenv("GRADIO_SSR_MODE", "").strip()
        ):
            ssr_mode = env_ssr_mode.lower() == "true"
        requested = ssr_mode is True
        if ssr_mode is False or (ssr_mode is None and not default):
            return False
        if disable_when_multi_page and len(self.config.get("pages", [])) > 1:
            if requested:
                warnings.warn(
                    "SSR mode is not supported with multi-page apps when mounting on a FastAPI app. Disabling SSR mode.",
                    UserWarning,
                )
            return False
        if os.getenv("GRADIO_LOCAL_DEV_MODE") is not None:
            # Dev mode renders through the vite dev server, so there's no Node build
            # to check, and SSR stays opt-in.
            return requested
        self.node_path = os.environ.get("GRADIO_NODE_PATH", get_node_path())
        reason = get_ssr_unavailable_reason(self.node_path)
        if reason is None:
            return True
        if not requested:
            return False
        if get_ssr_unavailable_reason(self.node_path, check_version=False) is None:
            warnings.warn(
                f"{reason} Using SSR mode anyway, since it was explicitly requested. "
                "Upgrade Node to get the latest security fixes.",
                UserWarning,
            )
            return True
        warnings.warn(f"{reason} Disabling SSR mode.", UserWarning)
        return False

    def launch(
        self,
        inline: bool | None = None,
        inbrowser: bool = False,
        share: bool | None = None,
        debug: bool = False,
        max_threads: int = 40,
        auth: (
            Callable[[str, str], bool] | tuple[str, str] | list[tuple[str, str]] | None
        ) = None,
        auth_message: str | None = None,
        prevent_thread_lock: bool = False,
        show_error: bool = False,
        server_name: str | None = None,
        server_port: int | None = None,
        *,
        height: int = 500,
        width: int | str = "100%",
        favicon_path: str | Path | None = None,
        ssl_keyfile: str | None = None,
        ssl_certfile: str | None = None,
        ssl_keyfile_password: str | None = None,
        ssl_verify: bool = True,
        quiet: bool = False,
        footer_links: list[
            Literal["api", "gradio", "settings", "runs"] | dict[str, str]
        ]
        | None = None,
        run_history: bool | None = None,
        allowed_paths: list[str] | None = None,
        blocked_paths: list[str] | None = None,
        root_path: str | None = None,
        app_kwargs: dict[str, Any] | None = None,
        state_session_capacity: int = 10000,
        share_server_address: str | None = None,
        share_server_protocol: Literal["http", "https"] | None = None,
        share_server_tls_certificate: str | None = None,
        auth_dependency: Callable[[fastapi.Request], str | None | Awaitable[str | None]]
        | None = None,
        max_file_size: str | int | None = None,
        enable_monitoring: bool | None = None,
        strict_cors: bool = True,
        node_server_name: str | None = None,
        node_port: int | None = None,
        ssr_mode: bool | None = None,
        pwa: bool | None = None,
        mcp_server: bool | None = None,
        num_workers: int | None = None,
        resume_sessions: bool | None = None,
        _app: App | None = None,
        _frontend: bool = True,
        i18n: I18n | None = None,
        theme: Theme | str | None = None,
        css: str | None = None,
        css_paths: str | Path | Sequence[str | Path] | None = None,
        js: str | None = None,
        head: str | None = None,
        head_paths: str | Path | Sequence[str | Path] | None = None,
        executor: Literal["thread", "process"] | None = None,
        replicas: int | Literal["auto"] | None = None,
        autoscale_group: str | None = None,
    ) -> tuple[App, str, str]:
        """
        Launches a simple web server that serves the demo. Can also be used to create a
        public link used by anyone to access the demo from their browser by setting share=True.
        Parameters:
            inline: whether to display in the gradio app inline in an iframe. Defaults to True in python notebooks; False otherwise.
            inbrowser: whether to automatically launch the gradio app in a new tab on the default browser.
            share: whether to create a publicly shareable link for the gradio app. Creates an SSH tunnel to make your UI accessible from anywhere. If not provided, it is set to False by default every time, except when running in Google Colab. When localhost is not accessible (e.g. Google Colab), setting share=False is not supported. Can be set by environment variable GRADIO_SHARE=True.
            debug: if True, blocks the main thread from running. If running in Google Colab, this is needed to print the errors in the cell output.
            auth: If provided, username and password (or list of username-password tuples) required to access app. Can also provide function that takes username and password and returns True if valid login.
            auth_message: If provided, HTML message provided on login page.
            prevent_thread_lock: By default, the gradio app blocks the main thread while the server is running. If set to True, the gradio app will not block and the gradio server will terminate as soon as the script finishes.
            show_error: If True, any errors in the gradio app will be displayed in an alert modal and printed in the browser console log. They will also be displayed in the alert modal of downstream apps that gr.load() this app.
            server_port: will start gradio app on this port (if available). Can be set by environment variable GRADIO_SERVER_PORT. If None, will search for an available port starting at 7860.
            server_name: to make app accessible on local network, set this to "0.0.0.0". Can be set by environment variable GRADIO_SERVER_NAME. If None, will use "127.0.0.1".
            max_threads: the maximum number of total threads that the Gradio app can generate in parallel. The default is inherited from the starlette library (currently 40).
            width: The width in pixels of the iframe element containing the gradio app (used if inline=True)
            height: The height in pixels of the iframe element containing the gradio app (used if inline=True)
            favicon_path: If a path to a file (.png, .gif, or .ico) is provided, it will be used as the favicon for the web page.
            ssl_keyfile: If a path to a file is provided, will use this as the private key file to create a local server running on https.
            ssl_certfile: If a path to a file is provided, will use this as the signed certificate for https. Needs to be provided if ssl_keyfile is provided.
            ssl_keyfile_password: If a password is provided, will use this with the ssl certificate for https.
            ssl_verify: If False, skips certificate validation which allows self-signed certificates to be used.
            quiet: If True, suppresses most print statements.
            footer_links: The links to display in the footer of the app. Accepts a list, where each element of the list must be one of "api", "gradio", "settings", or "runs" corresponding to API examples, "built with Gradio", language and session controls, and run history respectively. The footer is a launcher docked in the bottom-right corner of the page, which also shows the session's running events and the code for the last run. If None, all four links will be shown. An empty list means that no footer or launcher is shown.
            run_history: If True, users can review and reload calls from the run history page at /gradio_api/runs. Runs are saved privately in the browser by default; from that page, a user can instead connect a Hugging Face bucket and save future runs there. Browser history is scoped to the logged-in user if the app uses `auth`. If False, nothing is recorded, the run history page is disabled, and any runs previously saved by this app are deleted from the browser. If None, will use the GRADIO_RUN_HISTORY environment variable or default to True.
            allowed_paths: List of complete filepaths or parent directories that gradio is allowed to serve. Must be absolute paths. Warning: if you provide directories, any files in these directories or their subdirectories are accessible to all users of your app. Can be set by comma separated environment variable GRADIO_ALLOWED_PATHS. These files are generally assumed to be secure and will be displayed in the browser when possible.
            blocked_paths: List of complete filepaths or parent directories that gradio is not allowed to serve (i.e. users of your app are not allowed to access). Must be absolute paths. Warning: takes precedence over `allowed_paths` and all other directories exposed by Gradio by default. Can be set by comma separated environment variable GRADIO_BLOCKED_PATHS.
            root_path: The root path (or "mount point") of the application, if it's not served from the root ("/") of the domain. Often used when the application is behind a reverse proxy that forwards requests to the application. For example, if the application is served at "https://example.com/myapp", the `root_path` should be set to "/myapp". A full URL beginning with http:// or https:// can be provided, which will be used as the root path in its entirety. Can be set by environment variable GRADIO_ROOT_PATH. Defaults to "".
            app_kwargs: Additional keyword arguments to pass to the underlying FastAPI app as a dictionary of parameter keys and argument values. For example, `{"docs_url": "/docs"}`
            state_session_capacity: The maximum number of sessions whose information to store in memory. If the number of sessions exceeds this number, the oldest sessions will be removed. Reduce capacity to reduce memory usage when using gradio.State or returning updated components from functions. Defaults to 10000.
            share_server_address: Use this to specify a custom FRP server and port for sharing Gradio apps (only applies if share=True). If not provided, will use the default FRP server at https://gradio.live. See https://github.com/huggingface/frp for more information.
            share_server_protocol: Use this to specify the protocol to use for the share links. Defaults to "https", unless a custom share_server_address is provided, in which case it defaults to "http". If you are using a custom share_server_address and want to use https, you must set this to "https".
            share_server_tls_certificate: The path to a TLS certificate file to use when connecting to a custom share server. This parameter is not used with the default FRP server at https://gradio.live. Otherwise, you must provide a valid TLS certificate file (e.g. a "cert.pem") relative to the current working directory, or the connection will not use TLS encryption, which is insecure.
            auth_dependency: A function that takes a FastAPI request and returns a string user ID or None. If the function returns None for a specific request, that user is not authorized to access the app (they will see a 401 Unauthorized response). To be used with external authentication systems like OAuth. Cannot be used with `auth`.
            max_file_size: The maximum file size in bytes that can be uploaded. Can be a string of the form "<value><unit>", where value is any positive integer and unit is one of "b", "kb", "mb", "gb", "tb". If None, no limit is set.
            enable_monitoring: Enables traffic monitoring of the app through the /monitoring endpoint. By default is None, which enables this endpoint. If explicitly True, will also print the monitoring URL to the console. If False, will disable monitoring altogether.
            strict_cors: If True, prevents external domains from making requests to a Gradio server running on localhost. If False, allows requests to localhost that originate from localhost but also, crucially, from "null". This parameter should normally be True to prevent CSRF attacks but may need to be False when embedding a *locally-running Gradio app* using web components.
            ssr_mode: If True, the Gradio app will be rendered using server-side rendering mode, which is typically more performant and provides better SEO, but this requires Node to be installed on the system (an older release than the supported Node versions is used with a warning). If False, the app will be rendered using client-side rendering mode. If None, will use the GRADIO_SSR_MODE environment variable if it is set, and otherwise use SSR mode whenever a supported Node release is installed, falling back to client-side rendering if it is not.
            pwa: If True, the Gradio app will be set up as an installable PWA (Progressive Web App). If set to None (default behavior), then the PWA feature will be enabled if this Gradio app is launched on Spaces, but not otherwise.
            i18n: An I18n instance containing custom translations, which are used to translate strings in our components (e.g. the labels of components or Markdown strings). This feature can only be used to translate static text in the frontend, not values in the backend.
            mcp_server: If True, the Gradio app will be set up as an MCP server and documented functions will be added as MCP tools. If None (default behavior), then the GRADIO_MCP_SERVER environment variable will be used to determine if the MCP server should be enabled.
            resume_sessions: If True (the default), a page that is refreshed, or that the browser reloads, picks up where it left off: it keeps its outputs and `gr.State` values (saved in the browser), and reattaches to jobs that were still running. If False, a refresh starts a new session from the app's initial values, as it did before Gradio 7. If None, the GRADIO_RESUME_SESSIONS environment variable is used, and defaults to True if it is not set.
            num_workers: Number of background workers to launch in the background to serve file I/O and static assets. This offloads traffic from the main server and reduces latency. Only has an effect if ssr mode is set.
            theme: A Theme object or a string representing a theme. If a string, will look for a built-in theme with that name (e.g. "soft" or "default"), or will attempt to load a theme from the Hugging Face Hub (e.g. "gradio/monochrome"). If None, will use the Default theme.
            css: Custom css as a code string. This css will be included in the demo webpage.
            css_paths: Custom css as a pathlib.Path to a css file or a list of such paths. This css files will be read, concatenated, and included in the demo webpage. If the `css` parameter is also set, the css from `css` will be included first.
            js: Custom JavaScript provided as either a function or a raw code string. A function is automatically invoked; otherwise the code is executed directly when the page loads. To run JavaScript as a document-level `<script>` tag, use the `head` parameter.
            head: Custom html code to insert into the head of the demo webpage. This can be used to add custom meta tags, multiple scripts, stylesheets, etc. to the page.
            head_paths: Custom html code as a pathlib.Path to a html file or a list of such paths. This html files will be read, concatenated, and included in the head of the demo webpage. If the `head` parameter is also set, the html from `head` will be included first.
            executor: Where the server runs relative to the app's functions. "process" (the default, except in Jupyter notebooks and IPython) runs the server in a separate gateway process, so that this process only runs the app's functions: they keep their models, globals and closures, and the server stays responsive while they hold the GIL. GRADIO_PROCESS_REPLICAS=N then runs the app's script in N processes, each serving its own sessions. "thread" (the default in notebooks, where launching quickly matters most) runs the server in this process, with functions in its threads. Can be set with the GRADIO_EXECUTOR environment variable.
            replicas: With executor="process", how many processes run the app's functions: the script runs again in each, which loads its own copy of any model, and each user's session stays on one process. "auto" (experimental) starts with one and adds more, up to 4, while events keep waiting and memory allows it, keeping each only if throughput improves, and retires them when idle. With "auto" and GRADIO_AUTOSCALE_MIN_REPLICAS=0 (not on Windows) the last process is stopped too once no event has run for GRADIO_AUTOSCALE_ZERO_IDLE_SECONDS (300 by default), which frees its memory: the page is still served and the next event starts a process and waits for it. The launching process is replaced by a small placeholder the first time, so code after `launch()` in the script does not run. Can be set with the GRADIO_PROCESS_REPLICAS environment variable. Defaults to 1.
            autoscale_group: A name shared by the apps on this machine that should make room for each other, for example the apps that load their models on the same GPU. Each app is launched on its own, with its own port, and implies replicas="auto" with scale to zero (see `replicas`). When an app of the group that has scaled to zero gets an event and finds less free memory than its process needed before, the idle apps of the group are scaled to zero first, the longest idle first; if the others are all in use, the event waits for one to become idle (GRADIO_AUTOSCALE_GROUP_WAIT_SECONDS, 120 by default) before the process is started regardless. An app is left alone for GRADIO_AUTOSCALE_GROUP_PROTECT_SECONDS (30 by default) after it starts a process. Not on Windows. Can be set with the GRADIO_AUTOSCALE_GROUP environment variable.
        Returns:
            app: FastAPI app object that is running the demo
            local_url: Locally accessible link to the demo
            share_url: Publicly accessible link to the demo (if share=True, otherwise None)
        Example: (Blocks)
            import gradio as gr
            def reverse(text):
                return text[::-1]
            with gr.Blocks() as demo:
                button = gr.Button(value="Reverse")
                button.click(reverse, gr.Textbox(), gr.Textbox())
            demo.launch(share=True, auth=("username", "password"))
        Example:  (Interface)
            import gradio as gr
            def reverse(text):
                return text[::-1]
            demo = gr.Interface(reverse, "text", "text")
            demo.launch(share=True, auth=("username", "password"))
        """
        from gradio.routes import App

        theme = theme if theme is not None else self._deprecated_theme
        css = css if css is not None else self._deprecated_css
        css_paths = css_paths if css_paths is not None else self._deprecated_css_paths
        js = js if js is not None else self._deprecated_js
        head = head if head is not None else self._deprecated_head
        head_paths = (
            head_paths if head_paths is not None else self._deprecated_head_paths
        )
        launch_kwargs = {
            k: v for k, v in locals().items() if k not in ("self", "App", "executor")
        }

        self.theme: Theme = utils.get_theme(theme)
        self.css = css
        self.css_paths = css_paths or []
        self.js = js
        self.head = head
        self.head_paths = head_paths
        self._set_html_css_theme_variables()

        if self._is_running_in_reload_thread:
            # We have already launched the demo
            return None, None, None  # type: ignore

        if not quiet and not self.is_running:
            self._print_starting()

        if not self.exited:
            self.__exit__()

        if auth is not None and auth_dependency is not None:
            raise ValueError(
                "You cannot provide both `auth` and `auth_dependency` in launch(). Please choose one."
            )
        if (
            auth
            and not callable(auth)
            and not isinstance(auth[0], tuple)
            and not isinstance(auth[0], list)
        ):
            self.auth = [auth]
        else:
            self.auth = auth

        if self.auth and not callable(self.auth):
            if any(not authenticable[0] for authenticable in self.auth):
                warnings.warn(
                    "You have provided an empty username in `auth`. Please provide a valid username."
                )
            if any(not authenticable[1] for authenticable in self.auth):
                warnings.warn(
                    "You have provided an empty password in `auth`. Please provide a valid password."
                )

        self.auth_message = auth_message
        self.show_error = show_error
        self.height = height
        self.width = width
        self.favicon_path = favicon_path
        self.ssl_verify = ssl_verify
        self.state_session_capacity = state_session_capacity
        if root_path is None:
            self.root_path = os.environ.get("GRADIO_ROOT_PATH", "")
        else:
            self.root_path = root_path
        self.run_history = (
            os.environ.get("GRADIO_RUN_HISTORY", "True").lower() == "true"
            if run_history is None
            else run_history
        )
        self.footer_links = (
            footer_links
            if footer_links is not None
            else ["api", "gradio", "settings", "runs"]
        )
        if not self.run_history:
            self.footer_links = [link for link in self.footer_links if link != "runs"]

        if allowed_paths:
            self.allowed_paths = allowed_paths
        else:
            allowed_paths_env = os.environ.get("GRADIO_ALLOWED_PATHS", "")
            if len(allowed_paths_env) > 0:
                self.allowed_paths = [
                    item.strip() for item in allowed_paths_env.split(",")
                ]
            else:
                self.allowed_paths = []

        if blocked_paths:
            self.blocked_paths = blocked_paths
        else:
            blocked_paths_env = os.environ.get("GRADIO_BLOCKED_PATHS", "")
            if len(blocked_paths_env) > 0:
                self.blocked_paths = [
                    item.strip() for item in blocked_paths_env.split(",")
                ]
            else:
                self.blocked_paths = []

        if not isinstance(self.allowed_paths, list):
            raise ValueError("`allowed_paths` must be a list of directories.")
        if not isinstance(self.blocked_paths, list):
            raise ValueError("`blocked_paths` must be a list of directories.")

        self.validate_queue_settings()
        self.max_file_size = utils._parse_file_size(max_file_size)

        if self.dev_mode:
            for block in self.blocks.values():
                if block.key is None:
                    block.key = f"__{block._id}__"

        self.pwa = utils.get_space() is not None if pwa is None else pwa
        self.resume_sessions = utils.resolve_resume_sessions(resume_sessions)
        self.max_threads = max_threads
        self._queue.max_thread_count = max_threads
        self.i18n_instance = i18n
        self.config = self.get_config_file()

        if self._resolve_executor(executor) != "process":
            from gradio.processing import spare

            spare.discard()
        else:
            from gradio.processing.worker import serve, serve_replica

            if os.environ.get("GRADIO_PROCESS_REPLICA_FD"):
                serve_replica(self, _app, launch_kwargs)
            self.is_colab = utils.colab_check()
            self.is_hosted_notebook = utils.is_hosted_notebook()
            self._node_is_proxy = False
            if share is None and (self.is_colab or self.is_hosted_notebook):
                if not quiet:
                    print(
                        "It looks like you are running Gradio on a hosted Jupyter notebook, which requires `share=True`. Automatically setting `share=True` (you can turn this off by setting `share=False` in `launch()` explicitly).\n"
                    )
                launch_kwargs["share"] = True
            if self._process_worker is not None and self.is_running:
                if not quiet:
                    print(
                        "Rerunning server... use `close()` to stop if you need to change `launch()` parameters.\n----"
                    )
            else:
                serve(
                    self,
                    {
                        **self._gateway_launch_kwargs(launch_kwargs),
                        "inline": False,
                        "inbrowser": False,
                        "quiet": True,
                    },
                    app=_app,
                    launch_kwargs=launch_kwargs,
                )
                if not quiet:
                    worker = self._process_worker
                    assert worker is not None and worker.gateway is not None  # noqa: S101
                    self._print_running(
                        str(self.local_url).rstrip("/"),
                        self.share_url,
                        app_processes=worker.replicas,
                        gateway_pid=worker.gateway.pid,
                    )
                if self.mcp_server_obj:
                    self.mcp_server_obj._local_url = self.local_url
                if self.mcp_server:
                    self._print_mcp_server()
            if inbrowser:
                webbrowser.open(
                    str(
                        self.share_url
                        if self.share and self.share_url
                        else self.local_url
                    )
                )
            self._after_launch(
                inline, inbrowser, debug, prevent_thread_lock, head_paths
            )
            return TupleNoPrint((self.server_app, self.local_url, self.share_url))

        # gr.Server apps have no UI for Node to render: the proxy would only forward
        # requests to Python (and break WebSocket routes), so SSR stays opt-in there.
        self.ssr_mode = self._resolve_ssr_mode(
            ssr_mode,
            disable_when_multi_page=False,
            default=self.mode != "server",
        )

        # Resolve num_workers early so we can pre-compute worker ports
        # and pass them to the Node proxy at startup.
        resolved_num_workers = num_workers
        if resolved_num_workers is None:
            env_val = os.environ.get("GRADIO_NUM_WORKERS")
            if env_val is not None:
                resolved_num_workers = int(env_val)
        static_worker_count = (
            resolved_num_workers
            if resolved_num_workers is not None
            and resolved_num_workers >= 1
            and self.auth is None
            and auth_dependency is None
            else 0
        )

        self._node_is_proxy = False
        # Set when SSR was requested but Node couldn't serve, and we fell back to
        # serving the app from Python without SSR.
        self._ssr_degraded = False
        static_worker_ports: list[int] = []
        # Stashed kwargs for the deferred production Node proxy start.
        # When set, the user-facing Node front proxy is started after
        # Python (and any static workers) are listening — see the
        # `if _pending_node_proxy_kwargs is not None:` block further
        # down for the rationale.
        _pending_node_proxy_kwargs: dict | None = None
        python_forwarded_allow_ips: list[str] | None = None

        if self.ssr_mode:
            self.node_path = os.environ.get("GRADIO_NODE_PATH", get_node_path())
            is_dev_mode = os.getenv("GRADIO_LOCAL_DEV_MODE") is not None

            if is_dev_mode:
                # Dev mode: vite dev server on 9876, Python is the front.
                # Keep the old architecture (Python proxies to vite).
                self.node_server_name, self.node_process, self.node_port = (
                    start_node_server(
                        server_name=node_server_name,
                        server_port=node_port,
                        node_path=self.node_path,
                        debug=debug,
                    )
                )
            elif self.node_path:
                # Production: Node will be the front proxy on the user-facing
                # port and Python will be on an internal port behind it.
                # We DEFER actually starting Node until after Python (and any
                # static workers) are listening — otherwise the user-facing
                # port opens before the proxy's targets exist, and any
                # traffic that arrives during the startup window receives a
                # 502 from the proxy (observed on HF Spaces after #13366).
                python_host = server_name or os.getenv(
                    "GRADIO_SERVER_NAME", "127.0.0.1"
                )

                user_port = node_port
                if user_port is None:
                    env_node_port = os.getenv("GRADIO_NODE_SERVER_PORT")
                    if env_node_port is not None:
                        user_port = int(env_node_port)
                if user_port is None and server_port is not None:
                    user_port = server_port

                # Let the OS atomically assign Python an ephemeral port when
                # uvicorn binds. Scanning from user_port + 1 allowed one app's
                # hidden backend to claim a second app's explicit public port
                # during simultaneous launches.
                python_internal_port = 0

                # Commit Python to the internal port now (so it can bind
                # without contending with the user-facing port) and stash
                # the Node start kwargs for later. We also commit to proxy
                # mode here; if Node ultimately fails to start, Python is
                # left listening on the internal port — a degraded but
                # working state we surface via a warning below.
                server_port = python_internal_port
                python_forwarded_allow_ips = node_proxy_forwarded_allow_ips(python_host)
                _pending_node_proxy_kwargs = {
                    "server_name": node_server_name or python_host,
                    "server_port": user_port,
                    "node_path": self.node_path,
                    "python_port": python_internal_port,
                    "python_host": python_host,
                    "static_worker_ports": static_worker_ports,
                    "debug": debug,
                }
                self.node_server_name = self.node_port = self.node_process = None
            else:
                # SSR was requested but Node isn't available; fall through to
                # the Python-only path (matches the original behaviour when
                # start_node_server returned None).
                static_worker_ports = []
                self.node_server_name = self.node_port = self.node_process = None
        else:
            self.node_server_name = self.node_port = self.node_process = None

        self.i18n_instance = i18n

        if app_kwargs is None:
            app_kwargs = {}

        self.server_app = self.app = App.create_app(
            self,
            app=_app,
            auth_dependency=auth_dependency,
            app_kwargs=app_kwargs,
            strict_cors=strict_cors,
            mcp_server=mcp_server,
            debug=debug,
        )

        maybe_setup_zerogpu_middleware(self.app)

        if self.mcp_error and not quiet:
            print(self.mcp_error)

        if self.is_running:
            if not isinstance(self.local_url, str):
                raise ValueError(f"Invalid local_url: {self.local_url}")
            if not (quiet):
                print(
                    "Rerunning server... use `close()` to stop if you need to change `launch()` parameters.\n----"
                )
        else:
            from gradio import http_server

            (
                server_name,
                server_port,
                local_url,
                server,
            ) = http_server.start_server(
                app=self.app,
                server_name=server_name,
                server_port=server_port,
                ssl_keyfile=ssl_keyfile,
                ssl_certfile=ssl_certfile,
                ssl_keyfile_password=ssl_keyfile_password,
                forwarded_allow_ips=python_forwarded_allow_ips,
            )
            self.server_name = server_name
            self.local_url = local_url
            self.local_api_url = f"{self.local_url.rstrip('/')}{API_PREFIX}/"
            self.server_port = server_port
            self.server = server
            self.is_running = True
            self.is_colab = utils.colab_check()
            self.is_hosted_notebook = utils.is_hosted_notebook()
            self.share_server_address = share_server_address
            self.share_server_protocol = share_server_protocol or (
                "http" if share_server_address is not None else "https"
            )
            self.share_server_tls_certificate = share_server_tls_certificate
            self.has_launched = True
            if self.mcp_server_obj:
                self.mcp_server_obj._local_url = self.local_url

            self.protocol = (
                "https"
                if self.local_url.startswith("https") or self.is_colab
                else "http"
            )

            self._queue.set_server_app(self.server_app)

            # Static worker pool for offloading file serving / uploads
            if static_worker_count:
                from gradio.routes import (
                    BUILD_PATH_LIB,
                    STATIC_PATH_LIB,
                )
                from gradio.static_server import StaticServerConfig, StaticWorkerPool

                static_config = StaticServerConfig(
                    build_path=str(BUILD_PATH_LIB),
                    static_path=str(STATIC_PATH_LIB),
                    uploaded_file_dir=self.server_app.uploaded_file_dir,
                    allowed_paths=self.allowed_paths,
                    blocked_paths=self.blocked_paths,
                    max_file_size=self.max_file_size,
                    favicon_path=str(self.favicon_path) if self.favicon_path else None,
                )
                # When Node is the front proxy, worker ports were pre-computed above.
                # Otherwise, compute them here.
                if self._node_is_proxy and static_worker_ports:
                    worker_ports = static_worker_ports
                else:
                    worker_start = self.server_port + 1
                    if self.node_port is not None:
                        worker_start = max(worker_start, self.node_port + 1)
                    worker_ports = [
                        worker_start + i for i in range(static_worker_count)
                    ]
                self._static_worker_pool = StaticWorkerPool(
                    num_workers=static_worker_count,
                    config=static_config,
                    ports=worker_ports,
                )
                self._static_worker_pool.start()
                static_worker_ports = self._static_worker_pool.ports

                if not quiet:
                    print(
                        f"* Static file workers: {static_worker_count} processes on ports {self._static_worker_pool.ports}"
                    )

            # Now that Python (and any static workers) are listening,
            # start the Node front proxy. Opening the user-facing port
            # here — rather than before Python is up — closes the race
            # window in which the proxy port was reachable but every
            # request resolved to a 502 from an unreachable upstream.
            if _pending_node_proxy_kwargs is not None:
                _pending_node_proxy_kwargs["python_port"] = self.server_port
                _pending_node_proxy_kwargs["static_worker_ports"] = static_worker_ports
                self.node_server_name, self.node_process, self.node_port = (
                    start_node_server(
                        **_pending_node_proxy_kwargs,
                        on_shutdown=self._end_streaming_responses,
                    )
                )
                if self.node_process is not None and self.node_port is not None:
                    self._node_is_proxy = True
                    url_host = (
                        "localhost"
                        if self.server_name == "0.0.0.0"
                        else self.server_name
                    )
                    self.local_url = f"http://{url_host}:{self.node_port}/"
                    self.local_api_url = f"{self.local_url.rstrip('/')}{API_PREFIX}/"
                    if self.mcp_server_obj:
                        self.mcp_server_obj._local_url = self.local_url
                else:
                    # Python is listening on an internal port that only Node was
                    # ever going to route to, so with Node gone the app is
                    # unreachable at the address the user (or the Space's health
                    # check) is watching. Move Python onto the user-facing port and
                    # serve without SSR: worse than SSR, far better than dead.
                    self._ssr_degraded = self._serve_without_node_proxy(
                        user_port=_pending_node_proxy_kwargs["server_port"],
                        ssl_keyfile=ssl_keyfile,
                        ssl_certfile=ssl_certfile,
                        ssl_keyfile_password=ssl_keyfile_password,
                    )
                    if not quiet:
                        if self._ssr_degraded:
                            warnings.warn(
                                "Failed to start Node front proxy for SSR; serving "
                                f"without SSR on {self.local_url} "
                                "(see the Node server output above)."
                            )
                        else:
                            warnings.warn(
                                "Failed to start Node front proxy for SSR, and the "
                                f"user-facing port could not be taken over; Gradio is "
                                f"reachable only on the internal Python port "
                                f":{self.server_port}. See the Node server output "
                                "above, or set ssr_mode=False."
                            )

            port = (
                self.node_port
                if self._node_is_proxy and self.node_port is not None
                else self.server_port
            )
            running_url = f"{self.protocol}://{self.server_name}:{port}"

            resp = httpx2.get(
                f"{self.local_api_url}startup-events",
                verify=ssl_verify,
                timeout=None,
            )
            if not resp.is_success:
                raise Exception(
                    f"Couldn't start the app because '{resp.url}' failed (code {resp.status_code}). Check your network or proxy settings to ensure localhost is accessible."
                )

        if share is None:
            if self.is_colab or self.is_hosted_notebook:
                if not quiet:
                    print(
                        "It looks like you are running Gradio on a hosted Jupyter notebook, which requires `share=True`. Automatically setting `share=True` (you can turn this off by setting `share=False` in `launch()` explicitly).\n"
                    )
                self.share = True
            else:
                self.share = False
                share_env = os.getenv("GRADIO_SHARE")
                if share_env is not None and share_env.lower() == "true":
                    self.share = True
        else:
            self.share = share

        if enable_monitoring:
            print(
                f"Monitoring URL: {self.local_url}monitoring/{self.app.analytics_key}"
            )
        self.enable_monitoring = enable_monitoring in [True, None]

        # If running in a colab or not able to access localhost,
        # a shareable link must be created.
        if _frontend and not networking.url_ok(self.local_url) and not self.share:
            raise ValueError(
                "When localhost is not accessible, a shareable link must be created. Please set share=True or check your proxy settings to allow access to localhost."
            )

        if self.is_colab and not quiet:
            if debug:
                print(
                    "Colab notebook detected. This cell will run indefinitely so that you can see errors and logs. To turn off, set debug=False in launch()."
                )
            else:
                print(
                    "Colab notebook detected. To show errors in colab notebook, set debug=True in launch()"
                )
            if not self.share:
                print(
                    "Note: opening Chrome Inspector may crash demo inside Colab notebooks."
                )

        if self.share and self.space_id:
            warnings.warn("Setting share=True is not supported on Hugging Face Spaces")
            self.share = False

        if self.share:
            try:
                if self.share_url is None:
                    share_url = networking.setup_tunnel(
                        local_host=self.server_name,
                        local_port=self.server_port,
                        share_token=self.share_token,
                        share_server_address=self.share_server_address,
                        share_server_tls_certificate=self.share_server_tls_certificate,
                    )
                    parsed_url = urlparse(share_url)
                    self.share_url = urlunparse(
                        (self.share_server_protocol,) + parsed_url[1:]
                    )
            except Exception as e:
                if self.analytics_enabled:
                    analytics.error_analytics("Not able to set up tunnel")
                self.share_url = None
                self.share = False
                if isinstance(e, ChecksumMismatchError):
                    print(
                        f"\nCould not create share link. Checksum mismatch for file: {BINARY_PATH}."
                    )
                elif isinstance(e, ShareCertificateWriteError):
                    print(f"\nCould not create share link. {e}")
                elif Path(BINARY_PATH).exists():
                    print(
                        "\nCould not create share link. Please check your internet connection or our status page: https://status.gradio.app."
                    )
                else:
                    print(
                        f"\nCould not create share link. Missing file: {BINARY_PATH}. \n\nPlease check your internet connection. This can happen if your antivirus software blocks the download of this file. You can install manually by following these steps: \n\n1. Download this file: {BINARY_URL}\n2. Rename the downloaded file to: {BINARY_FILENAME}\n3. Move the file to this location: {BINARY_FOLDER}"
                    )
        else:
            self.share_url = None

        if not quiet and not self.is_colab and not self._is_running_in_reload_thread:
            if "running_url" in locals():
                self._print_running(running_url, self.share_url)
        elif self.share_url and self.is_colab:
            print(f"* Running on public URL: {self.share_url}")

        if self.mcp_server:
            self._print_mcp_server()

        if inbrowser:
            link = self.share_url if self.share and self.share_url else self.local_url
            webbrowser.open(link)

        self._after_launch(inline, inbrowser, debug, prevent_thread_lock, head_paths)
        return TupleNoPrint((self.server_app, self.local_url, self.share_url))

    def _after_launch(
        self,
        inline: bool | None,
        inbrowser: bool,
        debug: bool,
        prevent_thread_lock: bool,
        head_paths,
    ) -> None:
        """What launch() does once the server runs: display inline in notebooks,
        report analytics, and block the main thread when running a script."""
        # Check if running in a Python notebook in which case, display inline
        if inline is None:
            inline = utils.ipython_check()
        if inline:
            try:
                from IPython.display import HTML, Javascript, display

                if self.share and self.share_url:
                    while not networking.url_ok(self.share_url):
                        time.sleep(0.25)
                    artifact = HTML(
                        f'<div><iframe src="{self.share_url}" width="{self.width}" height="{self.height}" allow="autoplay; camera; microphone; clipboard-read; clipboard-write;" frameborder="0" allowfullscreen></iframe></div>'
                    )

                elif self.is_colab:
                    # modified from /usr/local/lib/python3.7/dist-packages/google/colab/output/_util.py within Colab environment
                    # In production SSR mode, Node owns the user-facing port and
                    # proxies to Python on ``self.server_port``. Exposing the
                    # Python port here bypasses SSR and gives the browser a config
                    # rooted at Colab's internal runtime hostname.
                    colab_port = (
                        self.node_port
                        if self._node_is_proxy and self.node_port is not None
                        else self.server_port
                    )
                    code = """(async (port, path, width, height, cache, element) => {
                        if (!google.colab.kernel.accessAllowed && !cache) {
                            return;
                        }
                        element.appendChild(document.createTextNode(''));
                        const url = await google.colab.kernel.proxyPort(port, {cache});

                        const external_link = document.createElement('div');
                        external_link.innerHTML = `
                            <div style="font-family: monospace; margin-bottom: 0.5rem">
                                Running on <a href=${new URL(path, url).toString()} target="_blank">
                                    https://localhost:${port}${path}
                                </a>
                            </div>
                        `;
                        element.appendChild(external_link);

                        const iframe = document.createElement('iframe');
                        iframe.src = new URL(path, url).toString();
                        iframe.height = height;
                        iframe.allow = "autoplay; camera; microphone; clipboard-read; clipboard-write;"
                        iframe.width = width;
                        iframe.style.border = 0;
                        element.appendChild(iframe);
                    })""" + "({port}, {path}, {width}, {height}, {cache}, window.element)".format(
                        port=json.dumps(colab_port),
                        path=json.dumps("/"),
                        width=json.dumps(self.width),
                        height=json.dumps(self.height),
                        cache=json.dumps(False),
                    )

                    artifact = Javascript(code)
                else:
                    artifact = HTML(
                        f'<div><iframe src="{self.local_url}" width="{self.width}" height="{self.height}" allow="autoplay; camera; microphone; clipboard-read; clipboard-write;" frameborder="0" allowfullscreen></iframe></div>'
                    )
                self.artifact = artifact
                display(artifact)
            except ImportError:
                pass

        if getattr(self, "analytics_enabled", False):
            is_custom_theme = not any(
                self.theme.to_dict() == built_in_theme.to_dict()
                for built_in_theme in utils.BUILT_IN_THEMES.values()
            )
            data = {
                "launch_method": "browser" if inbrowser else "inline",
                "is_google_colab": self.is_colab,
                "is_sharing_on": self.share,
                "is_space": self.space_id is not None,
                "mode": self.mode,
                "custom_css": self.css is not None,
                "theme": self.theme.name,
                "is_custom_theme": is_custom_theme,
                "custom_js": self.js is not None,
                "custom_head": self.head is not None,
                "custom_css_paths": bool(self.css_paths),
                "custom_head_paths": bool(head_paths),
            }
            analytics.launched_analytics(self, data)

        is_in_interactive_mode = bool(getattr(sys, "ps1", sys.flags.interactive))

        # Block main thread if debug==True
        if (
            debug
            or int(os.getenv("GRADIO_DEBUG", "0")) == 1
            or (
                # Block main thread if running in a script to stop script from exiting
                not prevent_thread_lock and not is_in_interactive_mode
                # In the Wasm env, we don't have to block the main thread because the server won't be shut down after the execution finishes.
                # Moreover, we MUST NOT do it because there is only one thread in the Wasm env and blocking it will stop the subsequent code from running.
            )
        ):
            self.block_thread()

    def integrate(
        self,
        comet_ml=None,
        wandb: ModuleType | None = None,
        mlflow: ModuleType | None = None,
    ) -> None:
        """
        A catch-all method for integrating with other libraries. This method should be run after launch()
        Parameters:
            comet_ml: If a comet_ml Experiment object is provided, will integrate with the experiment and appear on Comet dashboard
            wandb: If the wandb module is provided, will integrate with it and appear on WandB dashboard
            mlflow: If the mlflow module  is provided, will integrate with the experiment and appear on ML Flow dashboard
        """
        analytics_integration = ""
        if comet_ml is not None:
            analytics_integration = "CometML"
            comet_ml.log_other("Created from", "Gradio")
            if self.share_url is not None:
                comet_ml.log_text(f"gradio: {self.share_url}")
                comet_ml.end()
            elif self.local_url:
                comet_ml.log_text(f"gradio: {self.local_url}")
                comet_ml.end()
            else:
                raise ValueError("Please run `launch()` first.")
        if wandb is not None:
            assert hasattr(wandb, "log") and hasattr(wandb, "Html"), (  # noqa: S101
                "wandb module missing required attributes"
            )
            analytics_integration = "WandB"
            if self.share_url is not None:
                wandb.log(
                    {
                        "Gradio panel": wandb.Html(
                            '<iframe src="'
                            + self.share_url
                            + '" width="'
                            + str(self.width)
                            + '" height="'
                            + str(self.height)
                            + '" frameBorder="0"></iframe>'
                        )
                    }
                )
            else:
                print(
                    "The WandB integration requires you to `launch(share=True)` first."
                )
        if mlflow is not None:
            assert hasattr(mlflow, "log_param"), (  # noqa: S101
                "mlflow module missing required attributes"
            )
            analytics_integration = "MLFlow"
            if self.share_url is not None:
                mlflow.log_param("Gradio Interface Share Link", self.share_url)
            else:
                mlflow.log_param("Gradio Interface Local Link", self.local_url)
        if self.analytics_enabled and analytics_integration:
            data = {"integration": analytics_integration}
            analytics.integration_analytics(data)

    def _serve_without_node_proxy(
        self,
        user_port: int | None,
        ssl_keyfile: str | None = None,
        ssl_certfile: str | None = None,
        ssl_keyfile_password: str | None = None,
    ) -> bool:
        """Moves the running Python server from its internal port onto the
        user-facing port, for when the Node front proxy failed to start.

        In proxy mode Python deliberately binds an internal port and lets Node own
        the user-facing one. If Node never comes up, that leaves the app answering
        on a port nobody is asking about — on Spaces the container is judged by the
        user-facing port, so the app is reported as crashed even though Python is
        healthy. Rebinding there serves the app client-side rendered instead.

        Returns whether the move happened; the existing server keeps running if the
        user-facing port could not be taken over.
        """
        from gradio import http_server
        from gradio.http_server import INITIAL_PORT_VALUE, TRY_NUM_PORTS

        internal_port = self.server_port
        old_server = self.server
        bind_host = "127.0.0.1" if self.server_name == "0.0.0.0" else self.server_name

        def serve_on(port: int | None):
            return http_server.start_server(
                app=self.app,
                server_name=self.server_name,
                server_port=port,
                ssl_keyfile=ssl_keyfile,
                ssl_certfile=ssl_certfile,
                ssl_keyfile_password=ssl_keyfile_password,
            )

        # Check the port before giving up the one we have. The two servers can't
        # overlap: they share an app, so the second would run its lifespan a second
        # time and the first's shutdown would delete the app's cache files from
        # under it.
        if user_port is not None:
            if not _port_is_free(bind_host, user_port):
                return False
            target_port: int | None = user_port
        else:
            try:
                target_port = _find_free_port(
                    bind_host, start=INITIAL_PORT_VALUE, try_count=TRY_NUM_PORTS
                )
            except OSError:
                return False

        if old_server is not None:
            old_server.close()

        try:
            server_name, server_port, local_url, server = serve_on(target_port)
        except (OSError, ServerFailedToStartError):
            # Lost the race for the user-facing port after releasing ours, so go
            # back to the internal one rather than leave nothing listening.
            server_name, server_port, local_url, server = serve_on(internal_port)
            self.server = server
            return False

        self.server_name = server_name
        self.server_port = server_port
        self.local_url = local_url
        self.local_api_url = f"{local_url.rstrip('/')}{API_PREFIX}/"
        self.server = server
        self.protocol = (
            "https" if local_url.startswith("https") or self.is_colab else "http"
        )
        if self.mcp_server_obj:
            self.mcp_server_obj._local_url = local_url
        return True

    def _end_streaming_responses(self) -> None:
        """
        Ends the session heartbeat streams. The Node front proxy waits for the
        connections it is serving before exiting, and these are those connections.

        This runs on the main thread while the event loop runs in uvicorn's, so
        the set() only lands on the loop's next wake; uvicorn's main loop ticks
        every 100ms, which is what keeps shutdown prompt. `server_app` rather
        than `app`, because `queue()` rebinds `app` but not the served instance.
        """
        self.server_app.stop_event.set()

    @staticmethod
    def _resolve_executor(executor: str | None) -> str:
        if os.environ.get("GRADIO_PROCESS_GATEWAY"):
            return "thread"
        explicit = executor or os.environ.get("GRADIO_EXECUTOR")
        resolved = explicit or ("thread" if utils.ipython_check() else "process")
        if resolved not in ("thread", "process"):
            raise ValueError(
                f"`executor` must be 'thread' or 'process', not {resolved!r}."
            )
        return resolved

    def _print_starting(self) -> None:
        from gradio import __version__

        if os.environ.get("GRADIO_PROCESS_REPLICA_FD") or os.environ.get(
            "GRADIO_PROCESS_GATEWAY"
        ):
            return
        mode = " in hot reload mode" if os.environ.get("GRADIO_WATCH_DIRS") else ""
        print(
            f"Gradio {__version__} · starting {self._script_name()}{mode}…", flush=True
        )

    @staticmethod
    def _script_name() -> str:
        script = sys.argv[0] if sys.argv else ""
        return os.path.basename(script) if script.endswith(".py") else "the app"

    def _print_running(
        self,
        url: str,
        share_url: str | None,
        app_processes: int = 1,
        gateway_pid: int | None = None,
    ) -> None:
        """What `launch()` prints once the app is up, under its "starting"
        line: where it runs, a public link or one tip picked from how it was
        launched, and its processes."""
        running = f"* Running on: {url}"
        if sys.stdout.isatty():
            running = f"\033[1m{running}\033[0m"
        lines = [running]
        tip = self._launch_tip(share_url, app_processes, gateway_pid is not None)
        if share_url:
            lines.append(f"* Public link: {share_url}")
        elif tip:
            lines.append(f"* Tip: {tip}")
        pid = os.getpid()
        if gateway_pid is None:
            lines.append(f"* 1 app & gateway process (PID {pid})")
        elif app_processes == 1:
            lines.append(f"* 1 app process (PID {pid})")
            lines.append(f"* 1 gateway process (PID {gateway_pid})")
        else:
            replicas = app_processes - 1
            lines.append(
                f"* {app_processes} app processes (PID {pid} + {replicas} "
                f"replica{'s' if replicas > 1 else ''})"
            )
            lines.append(f"* 1 gateway process (PID {gateway_pid})")
        print("\n".join(lines), flush=True)
        if share_url:
            print(
                "\nThis share link is temporary and will last for up to 1 week (best effort). For free permanent hosting and GPU upgrades, run `gradio deploy` from the terminal in the working directory to deploy to Hugging Face Spaces (https://huggingface.co/spaces)"
            )

    def _print_mcp_server(self) -> None:
        mcp_url = (
            f"{str(self.share_url or self.local_url).rstrip('/')}{API_PREFIX}/mcp/"
        )
        lines = ["\n🔨 Launching MCP server:", f"* Streamable HTTP URL: {mcp_url}"]
        if self.share_url:
            title = self.title
            if isinstance(title, I18nData):
                i18n = getattr(self, "i18n_instance", None)
                translations = i18n.translations.get("en", {}) if i18n else {}
                title = translations.get(title.key, title.key)
            query = urlencode({"mcp": mcp_url, "mcp_name": title}, quote_via=quote)
            lines.append(
                f"* Try it in HuggingChat: https://huggingface.co/chat/?{query}"
            )
        print("\n".join(lines))

    def _launch_tip(
        self, share_url: str | None, app_processes: int, process: bool
    ) -> str | None:
        if os.environ.get("GRADIO_WATCH_DIRS"):
            return None
        if not process and not utils.ipython_check():
            return (
                'use executor="process" (the default) to keep the UI responsive '
                "while your functions run."
            )
        if not share_url and not self.space_id:
            return "use launch(share=True) to get a public link."
        if app_processes == 1:
            return "use launch(replicas=2) to serve more users at once."
        script = self._script_name()
        if script != "the app":
            return f"run `gradio {script}` to reload on save."
        return None

    @staticmethod
    def _gateway_launch_kwargs(launch_kwargs: dict[str, Any]) -> dict[str, Any]:
        """The launch() arguments the gateway process starts the server with.
        They cross to another process, so callables (which would run there,
        without this process's state) are refused rather than dropped."""
        defaults = {
            name: parameter.default
            for name, parameter in inspect.signature(Blocks.launch).parameters.items()
        }
        from gradio.processing import protocol

        gateway_kwargs = {}
        for name, value in launch_kwargs.items():
            if name in (
                "prevent_thread_lock",
                "debug",
                "_app",
                "theme",
                "css",
                "css_paths",
                "js",
                "head",
                "head_paths",
                "i18n",
                "mcp_server",
                "replicas",
                "autoscale_group",
            ):
                continue
            if value is None or value is defaults.get(name):
                continue
            if name == "app_kwargs":
                value = {
                    k: v
                    for k, v in value.items()
                    if k not in ("lifespan", "dependencies")
                }
            if isinstance(value, (bool, int, float, str)) and value == defaults.get(
                name
            ):
                continue
            if name in ("auth", "auth_dependency") and callable(value):
                gateway_kwargs[name] = protocol.FORWARDED
                continue
            if callable(value):
                raise ValueError(
                    f"`{name}` is not supported with executor='process' yet. Use "
                    "executor='thread'."
                )
            try:
                protocol.dumps(value)
            except Exception as err:
                raise ValueError(
                    f"`{name}` cannot be sent to the gateway process of "
                    f"executor='process': {err}. Define it in a module the app "
                    "imports instead of in its script, or use executor='thread'."
                ) from None
            gateway_kwargs[name] = value
        return gateway_kwargs

    def close(self, verbose: bool = True) -> None:
        """
        Closes the Interface that was launched and frees the port.
        """
        worker = self._process_worker
        if worker is not None:
            worker.close()
            self._process_worker = None
            self.server = None
            self.is_running = False
            return
        if not self.is_running:
            return

        try:
            if (
                hasattr(self, "_static_worker_pool")
                and self._static_worker_pool is not None
            ):
                self._static_worker_pool.shutdown()
                self._static_worker_pool = None
            self._queue.close()
            # set this before closing server to shut down heartbeats
            self.is_running = False
            self.app.stop_event.set()
            if self.server:
                self.server.close()
            # So that the startup events (starting the queue)
            # happen the next time the app is launched
            self.app.startup_events_triggered = False
            if verbose:
                print(f"Closing server running on port: {self.server_port}")
        except (AttributeError, OSError):  # can't close if not running
            pass

    def block_thread(
        self,
    ) -> None:
        """Block main thread until interrupted by user."""
        try:
            while self.is_running:
                time.sleep(0.1)
        except (KeyboardInterrupt, OSError):
            print("Keyboard interruption in main thread... closing server.")
            if self._process_worker is not None:
                self.close()
            if self.server:
                self.server.close()
            for tunnel in CURRENT_TUNNELS:
                tunnel.kill()

    def run_startup_events(self):
        """Events that should be run when the app containing this block starts up."""
        self._queue.start()
        # So that processing can resume in case the queue was stopped
        self._queue.stopped = False
        self.is_running = True
        self.create_limiter()

    async def run_extra_startup_events(self):
        for startup_event in self.extra_startup_events:
            await startup_event()

    def get_api_info(
        self, all_endpoints: bool = False, page: str | None = None
    ) -> APIInfo:
        """
        Gets the information needed to generate the API docs from a Blocks.
        Parameters:
            all_endpoints: If True, returns information about all endpoints, including those with api_visibility="undocumented".
            page: If provided, returns information only for endpoints on this page.
        """
        config = self.config
        api_info: APIInfo = {"named_endpoints": {}, "unnamed_endpoints": {}}

        for fn in self.fns.values():
            if page is not None and fn.page != page:
                continue
            if not fn.fn or fn.api_visibility == "private":
                continue
            if not all_endpoints and fn.api_visibility != "public":
                continue

            dependency_info: APIEndpointInfo = {
                "parameters": [],
                "returns": [],
                "api_visibility": cast(
                    Literal["public", "private", "undocumented"], fn.api_visibility
                ),
            }
            oauth_token_kind = utils.oauth_token_requirement(fn.fn)
            if oauth_token_kind is not None:
                dependency_info["oauth_token"] = oauth_token_kind
            fn_info = (
                fn.api_params
                if fn.api_params is not None
                else utils.get_function_params(fn.fn)
            )
            if fn.api_description is False:
                dependency_info["description"] = ""
            elif fn.api_description is None:
                description, _, _ = utils.get_function_description(fn.fn)
                dependency_info["description"] = description
            else:
                description = fn.api_description
                assert isinstance(description, str)  # noqa: S101
                dependency_info["description"] = description
            skip_endpoint = False

            inputs = fn.inputs
            for index, input_block in enumerate(inputs):
                for component in config["components"]:
                    if component["id"] == input_block._id:
                        break
                else:
                    skip_endpoint = True  # if component not found, skip endpoint
                    break
                type = component["props"]["name"]
                if self.blocks[component["id"]].skip_api:
                    continue
                label = component["props"].get("label", f"parameter_{input_block._id}")
                comp = self.get_component(component["id"])
                if not isinstance(comp, components.Component):
                    raise TypeError(f"{comp!r} is not a Component")
                info = component.get("api_info_as_input", component.get("api_info"))
                example = comp.example_inputs()
                python_type = client_utils.json_schema_to_python_type(info)

                # Since the clients use "api_name" and "fn_index" to designate the endpoint and
                # "result_callbacks" to specify the callbacks, we need to make sure that no parameters
                # have those names. Hence the final checks.
                parameter_name = _get_api_parameter_name(fn, fn_info, index)

                # How default values are set for the client: if a component has an initial value, then that parameter
                # is optional in the client and the initial value from the config is used as default in the client.
                # If the component does not have an initial value, but if the corresponding argument in the predict function has
                # a default value of None, then that parameter is also optional in the client and the None is used as default in the client.
                if component["props"].get("value") is not None:
                    parameter_has_default = True
                    parameter_default = component["props"]["value"]
                elif fn.fn and any(
                    parameter_name == info[0] and info[1] and info[2] is None
                    for info in fn_info
                ):
                    parameter_has_default = True
                    parameter_default = None
                else:
                    parameter_has_default = False
                    parameter_default = None

                dependency_info["parameters"].append(
                    {
                        "label": label,
                        "parameter_name": parameter_name,
                        "parameter_has_default": parameter_has_default,
                        "parameter_default": parameter_default,
                        "type": info,
                        "python_type": {
                            "type": python_type,
                            "description": (info or {}).get(
                                "additional_description", ""
                            ),
                        },
                        "component": type.capitalize(),
                        "example_input": example,
                    }
                )

            outputs = fn.outputs
            for o in outputs:
                for component in config["components"]:
                    if component["id"] == o._id:
                        break
                else:
                    skip_endpoint = True  # if component not found, skip endpoint
                    break
                type = component["props"]["name"]
                if self.blocks[component["id"]].skip_api:
                    continue
                label = component["props"].get("label", f"value_{o._id}")
                comp = self.get_component(component["id"])
                if not isinstance(comp, components.Component):
                    raise TypeError(f"{comp!r} is not a Component")
                info = component.get("api_info_as_output", component["api_info"])
                example = comp.example_inputs()
                python_type = client_utils.json_schema_to_python_type(info)
                dependency_info["returns"].append(
                    {
                        "label": label,
                        "type": info,
                        "python_type": {
                            "type": python_type,
                            "description": info.get("description", ""),
                        },
                        "component": type.capitalize(),
                    }
                )

            if not skip_endpoint:
                api_info["named_endpoints"][f"/{fn.api_name}"] = dependency_info

        return api_info

    @staticmethod
    def get_event_targets(
        original_mapping: dict[int, Block], _targets: list, trigger: str
    ) -> list:
        target_events = []
        for target in _targets:
            # If target is just an integer (old format), use it directly with the trigger
            # Otherwise target is a tuple and we use its components
            target_id = target if isinstance(target, int) else target[0]
            event_name = trigger if isinstance(target, int) else target[1]
            block = original_mapping.get(target_id)
            # Blocks events are a special case because they are not stored in the blocks list in the config
            if block is None:
                if event_name in [
                    event.event_name if isinstance(event, EventListener) else event
                    for event in BLOCKS_EVENTS
                ]:
                    block = Context.root_block
                else:
                    raise ValueError(
                        f"Cannot find Block with id: {target_id} but is present as a target in the config"
                    )
            event = getattr(block, event_name)
            target_events.append(event)
        return target_events

    @document()
    def route(
        self, name: str, path: str | None = None, show_in_navbar: bool = True
    ) -> Blocks:
        """
        Adds a new page to the Blocks app.
        Parameters:
            name: The name of the page as it appears in the nav bar.
            path: The URL suffix appended after your Gradio app's root URL to access this page (e.g. if path="/test", the page may be accessible e.g. at http://localhost:7860/test). If not provided, the path is generated from the name by converting to lowercase and replacing spaces with hyphens. Any leading or trailing forward slashes are stripped.
            show_in_navbar: If True, the page will appear in the navbar. If False, the page will be accessible via URL but not shown in the navbar.
        Example:
            with gr.Blocks() as demo:
                name = gr.Textbox(label="Name")
                ...
            with demo.route("Test", "/test"):
                num = gr.Number()
                ...
        """
        if get_blocks_context():
            raise ValueError(
                "You cannot create a route while inside a Blocks() context. Call route() outside the Blocks() context (unindent this line)."
            )

        if path:
            path = path.strip("/")
            valid_path_regex = re.compile(r"^[a-zA-Z0-9-._~!$&'()*+,;=:@\[\]]+$")
            if not valid_path_regex.match(path):
                raise ValueError(
                    f"Path '{path}' contains invalid characters. Paths can only contain alphanumeric characters and the following special characters: -._~!$&'()*+,;=:@[]"
                )
        if path in INTERNAL_ROUTES:
            raise ValueError(f"Route with path '{path}' already exists")
        if path is None:
            path = slugify(name)
            if not path:
                raise ValueError(f"Route with path '{name}' is not valid")
        while path in INTERNAL_ROUTES or path in [page[0] for page in self.pages]:
            path = "_" + path
        self.pages.append((path, name, show_in_navbar))
        self.current_page = path
        return self


def close_all(verbose: bool = True) -> None:
    """Closes every running app in this process, including `gr.Server` apps."""
    for instance in Blocks.get_instances():
        if instance.is_running:
            instance.close(verbose)
