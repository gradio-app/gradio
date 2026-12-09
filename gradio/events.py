"""Contains all of the events that can be triggered in a gr.Blocks() app, with the exception
of the on-page-load event, which is defined in gr.Blocks().load()."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence, Set
from functools import partial, wraps
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Union,
    cast,
)

from gradio_client.documentation import document

from gradio.data_classes import FileData, FileDataDict

if TYPE_CHECKING:
    from gradio_components.timer import Timer

    from gradio.blocks import Block, BlockContext, Component
    from gradio.streaming.handlers import StreamHandlerBase
    from gradio.webrtc.options import WebRTCOptions

from gradio_client.utils import python_type_to_json_schema

from gradio.context import LocalContext, get_blocks_context
from gradio.utils import (
    check_transport,
    get_cancelled_fn_indices,
    get_function_params,
    get_return_types,
)


def set_cancel_events(
    triggers: Sequence[EventListenerMethod],
    cancels: None | dict[str, Any] | list[dict[str, Any]],
):
    if not cancels:
        return

    root_block = get_blocks_context()
    if root_block is None:
        raise AttributeError("Cannot cancel outside of a gradio.Blocks context.")

    if not isinstance(cancels, list):
        cancels = [cancels]

    regular_cancels: list[dict[str, Any]] = []
    timers_to_cancel: list[Component] = []
    for cancel in cancels:
        associated_timer = getattr(cancel, "associated_timer", None)
        if associated_timer:
            timers_to_cancel.append(associated_timer)
        else:
            regular_cancels.append(cancel)

    if timers_to_cancel:
        from gradio_components.timer import Timer

        root_block.set_event_trigger(
            triggers,
            fn=lambda: (
                [Timer(active=False) for _ in timers_to_cancel]
                if len(timers_to_cancel) > 1
                else Timer(active=False)
            ),
            inputs=None,
            outputs=timers_to_cancel,
            api_visibility="private",
        )

    if regular_cancels:
        fn_indices_to_cancel = get_cancelled_fn_indices(regular_cancels)
        root_block.set_event_trigger(
            triggers,
            fn=None,
            inputs=None,
            outputs=None,
            queue=False,
            preprocess=False,
            api_visibility="private",
            cancels=fn_indices_to_cancel,
            is_cancel_function=True,
        )


@document()
class Dependency(dict):
    """
    The Dependency object is usually not created directly but is returned when an event listener is set up. It contains the configuration
    data for the event listener, and can be used to set up additional event listeners that depend on the completion of the current event
    listener using .then(), .success(), and .failure().

    Example:
        import gradio as gr
        with gr.Blocks() as demo:
            first_textbox = gr.Textbox()
            second_textbox = gr.Textbox()
            button = gr.Button("Submit")
            dependency = button.click(lambda x: "Hello, " + x, first_textbox, second_textbox)
            dependency.success(lambda: gr.Info("Greeting successful"), None, None)
            dependency.failure(lambda: gr.Warning("Greeting failed"), None, None)
        demo.launch()
    Demos: chatbot_consecutive, blocks_chained_events
    """

    def __init__(
        self,
        trigger,
        key_vals,
        dep_index,
        fn,
        associated_timer: Timer | None = None,
    ):
        super().__init__(key_vals)
        self.fn = fn
        self.associated_timer = associated_timer
        self.then = partial(
            EventListener(
                "then",
                trigger_after=dep_index,
                trigger_only_on_success=False,
                trigger_only_on_failure=False,
                has_trigger=False,
            ).listener,
            trigger,
        )
        """
        Triggered after directly preceding event is completed, regardless of success or failure.
        """
        self.success = partial(
            EventListener(
                "success",
                trigger_after=dep_index,
                trigger_only_on_success=True,
                trigger_only_on_failure=False,
                has_trigger=False,
            ).listener,
            trigger,
        )
        """
        Triggered after directly preceding event is completed, if it was successful.
        """
        self.failure = partial(
            EventListener(
                "failure",
                trigger_after=dep_index,
                trigger_only_on_success=False,
                trigger_only_on_failure=True,
                has_trigger=False,
            ).listener,
            trigger,
        )
        """
        Triggered after directly preceding event is completed, if it failed.
        """

    def __call__(self, *args, **kwargs):
        return self.fn(*args, **kwargs)


@document()
class EventData:
    """
    When gr.EventData or one of its subclasses is added as a type hint to an argument of a prediction function, a gr.EventData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener. The gr.EventData object itself contains a `.target` attribute that refers to the component
    that triggered the event, while subclasses of gr.EventData contains additional attributes that are different for each class.

    Example:
        import gradio as gr
        with gr.Blocks() as demo:
            table = gr.Dataframe([[1, 2, 3], [4, 5, 6]])
            gallery = gr.Gallery([("cat.jpg", "Cat"), ("dog.jpg", "Dog")])
            textbox = gr.Textbox("Hello World!")
            statement = gr.Textbox()
            def on_select(value, evt: gr.EventData):
                return f"The {evt.target} component was selected, and its value was {value}."
            table.select(on_select, table, statement)
            gallery.select(on_select, gallery, statement)
            textbox.select(on_select, textbox, statement)
        demo.launch()
    Demos: gallery_selections, tictactoe
    Guides: blocks-and-event-listeners
    """

    def __init__(self, target: Block | None, _data: Any):
        """
        Parameters:
            target: The component object that triggered the event. Can be used to distinguish multiple components bound to the same listener.
        """
        self.target = target
        self._data = _data

    def __getattr__(self, name):
        if name in self._data:
            return self._data[name]
        raise AttributeError(f"'EventData' object has no attribute '{name}'")


@document()
class SelectData(EventData):
    """
    The gr.SelectData class is a subclass of gr.EventData that specifically carries information about the `.select()` event. When gr.SelectData
    is added as a type hint to an argument of an event listener method, a gr.SelectData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.

    Example:
        import gradio as gr
        with gr.Blocks() as demo:
            table = gr.Dataframe([[1, 2, 3], [4, 5, 6]])
            gallery = gr.Gallery([("cat.jpg", "Cat"), ("dog.jpg", "Dog")])
            textbox = gr.Textbox("Hello World!")
            statement = gr.Textbox()
            def on_select(evt: gr.SelectData):
                return f"You selected {evt.value} at {evt.index} from {evt.target}"
            table.select(on_select, table, statement)
            gallery.select(on_select, gallery, statement)
            textbox.select(on_select, textbox, statement)
        demo.launch()
    Demos: gallery_selections, tictactoe
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.index: Any = data["index"]
        """
        The index of the selected item. Is a tuple if the component is two dimensional or selection is a range.
        """
        self.value: Any = data["value"]
        """
        The value of the selected item.
        """
        self.row_value: Any = data.get("row_value")
        """
        The value of the entire row that the selected item belongs to, as a 1-D list. Only implemented for the `Dataframe` component, returns None for other components.
        """
        self.col_value: Any = data.get("col_value")
        """
        The value of the entire row that the selected item belongs to, as a 1-D list. Only implemented for the `Dataframe` component, returns None for other components.
        """
        self.selected: bool = data.get("selected", True)
        """
        True if the item was selected, False if deselected.
        """


@document()
class KeyUpData(EventData):
    """
    The gr.KeyUpData class is a subclass of gr.EventData that specifically carries information about the `.key_up()` event. When gr.KeyUpData
    is added as a type hint to an argument of an event listener method, a gr.KeyUpData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.

    Example:
        import gradio as gr
        def test(value, key_up_data: gr.KeyUpData):
            return {
                "component value": value,
                "input value": key_up_data.input_value,
                "key": key_up_data.key
            }
        with gr.Blocks() as demo:
            d = gr.Dropdown(["abc", "def"], allow_custom_value=True)
            t = gr.JSON()
            d.key_up(test, d, t)
        demo.launch()
    Demos: dropdown_key_up
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.key: str = data["key"]
        """
        The key that was pressed.
        """
        self.input_value: str = data["input_value"]
        """
        The displayed value in the input textbox after the key was pressed. This may be different than the `value`
        attribute of the component itself, as the `value` attribute of some components (e.g. Dropdown) are not updated
        until the user presses Enter.
        """


@document()
class DeletedFileData(EventData):
    """
    The gr.DeletedFileData class is a subclass of gr.EventData that specifically carries information about the `.delete()` event. When gr.DeletedFileData
    is added as a type hint to an argument of an event listener method, a gr.DeletedFileData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr
        def test(delete_data: gr.DeletedFileData):
            return delete_data.file.path
        with gr.Blocks() as demo:
            files = gr.File(file_count="multiple")
            deleted_file = gr.File()
            files.delete(test, None, deleted_file)
        demo.launch()
    Demos: file_component_events
    """

    def __init__(self, target: Block | None, data: FileDataDict):
        super().__init__(target, data)
        self.file: FileData = FileData(**data)
        """
        The file that was deleted, as a FileData object.
        """


@document()
class LikeData(EventData):
    """
    The gr.LikeData class is a subclass of gr.EventData that specifically carries information about the `.like()` event. When gr.LikeData
    is added as a type hint to an argument of an event listener method, a gr.LikeData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr
        def test(value, like_data: gr.LikeData):
            return {
                "chatbot_value": value,
                "liked_message": like_data.value,
                "liked_index": like_data.index,
                "liked_or_disliked": like_data.liked
            }
        with gr.Blocks() as demo:
            c = gr.Chatbot([("abc", "def")])
            t = gr.JSON()
            c.like(test, c, t)
        demo.launch()
    Demos: chatbot_core_components_simple
    Guides: chatbot-specific-events
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.index: int | tuple[int, int] = data["index"]
        """
        The index of the liked/disliked item. Is a tuple if the component is two dimensional.
        """
        self.value: Any = data["value"]
        """
        The value of the liked/disliked item.
        """
        self.liked: bool | str = data.get("liked", True)
        """
        True if the item was liked, False if disliked, or string value if any other feedback.
        """


@document()
class RetryData(EventData):
    """
    The gr.RetryData class is a subclass of gr.Event data that specifically carries information about the `.retry()` event. When gr.RetryData
    is added as a type hint to an argument of an event listener method, a gr.RetryData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr

        def retry(retry_data: gr.RetryData, history: list[gr.MessageDict]):
            history_up_to_retry = history[:retry_data.index]
            new_response = ""
            for token in api.chat_completion(history):
                new_response += token
                yield history + [new_response]

        with gr.Blocks() as demo:
            chatbot = gr.Chatbot()
            chatbot.retry(retry, chatbot, chatbot)
        demo.launch()
    Guides: chatbot-specific-events
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.index: int | tuple[int, int] = data["index"]
        """
        The index of the user message that should be retried.
        """
        self.value: Any = data["value"]
        """
        The value of the user message that should be retried.
        """


@document()
class UndoData(EventData):
    """
    The gr.UndoData class is a subclass of gr.Event data that specifically carries information about the `.undo()` event. When gr.UndoData
    is added as a type hint to an argument of an event listener method, a gr.UndoData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr

        def undo(retry_data: gr.UndoData, history: list[gr.MessageDict]):
            history_up_to_retry = history[:retry_data.index]
            return history_up_to_retry

        with gr.Blocks() as demo:
            chatbot = gr.Chatbot()
            chatbot.undo(undo, chatbot, chatbot)
        demo.launch()
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.index: int | tuple[int, int] = data["index"]
        """
        The index of the user message that should be undone.
        """
        self.value: Any = data["value"]
        """
        The value of the user message that should be undone.
        """


@document()
class EditData(EventData):
    """
    The gr.EditData class is a subclass of gr.Event data that specifically carries information about the `.edit()` event. When gr.EditData
    is added as a type hint to an argument of an event listener method, a gr.EditData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr

        def edit(edit_data: gr.EditData, history: list[gr.MessageDict]):
            history_up_to_edit = history[:edit_data.index]
            history_up_to_edit[-1] = edit_data.value
            return history_up_to_edit

        with gr.Blocks() as demo:
            chatbot = gr.Chatbot()
            chatbot.undo(edit, chatbot, chatbot)
        demo.launch()
    Guides: chatbot-specific-events
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.index: int | tuple[int, int] = data["index"]
        """
        The index of the message that was edited.
        """
        self.previous_value: Any = data["previous_value"]
        """
        The previous content of the message that was edited.
        """
        self.value: Any = data["value"]
        """
        The new content of the message that was edited.
        """


@document()
class DownloadData(EventData):
    """
    The gr.DownloadData class is a subclass of gr.EventData that specifically carries information about the `.download()` event. When gr.DownloadData
    is added as a type hint to an argument of an event listener method, a gr.DownloadData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr
        def on_download(download_data: gr.DownloadData):
            return f"Downloaded file: {download_data.file.path}"
        with gr.Blocks() as demo:
            files = gr.File()
            textbox = gr.Textbox()
            files.download(on_download, None, textbox)
        demo.launch()
    """

    def __init__(self, target: Block | None, data: FileDataDict):
        super().__init__(target, data)
        self.file: FileData = FileData(**data)
        """
        The file that was downloaded, as a FileData object.
        """


@document()
class CopyData(EventData):
    """
    The gr.CopyData class is a subclass of gr.EventData that specifically carries information about the `.copy()` event. When gr.CopyData
    is added as a type hint to an argument of an event listener method, a gr.CopyData object will automatically be passed as the value of that argument.
    The attributes of this object contains information about the event that triggered the listener.
    Example:
        import gradio as gr
        def on_copy(copy_data: gr.CopyData):
            return f"Copied text: {copy_data.value}"
        with gr.Blocks() as demo:
            textbox = gr.Textbox("Hello World!")
            copied = gr.Textbox()
            textbox.copy(on_copy, None, copied)
        demo.launch()
    """

    def __init__(self, target: Block | None, data: Any):
        super().__init__(target, data)
        self.value: Any = data["value"]
        """
        The value that was copied.
        """


@dataclasses.dataclass
class EventListenerMethod:
    block: Block | None
    event_name: str


def _is_video_stream(block: Any, event_name: str) -> bool:
    from gradio._components_package import loaded_class

    video = loaded_class("video", "Video")
    return event_name == "stream" and video is not None and isinstance(block, video)


def _check_video_stream(block: Any, event_name: str) -> None:
    """gr.Video's stream event runs only over WebRTC: its page never sends
    the chunks of a queue stream."""
    if _is_video_stream(block, event_name):
        raise ValueError(
            'gr.Video streams only over WebRTC: call its stream() with transport="webrtc".'
        )


if TYPE_CHECKING:
    EventListenerCallable = Callable[
        [
            Union[Callable[..., Any], None],
            Union[Component, Sequence[Component], None],
            Union[Block, Sequence[Block], Sequence[Component], Component, None],
            Union[str, None, Literal[False]],
            bool,
            Literal["full", "minimal", "hidden"],
            Union[Component, Sequence[Component], None],
            Union[bool, None],
            bool,
            int,
            bool,
            bool,
            Union[dict[str, Any], list[dict[str, Any]], None],
            Union[float, None],
            Union[Literal["once", "multiple", "always_last"], None],
            Union[str, None],
            Union[int, None, Literal["default"]],
            Union[str, None],
            bool,
            Union[dict[str, Component], None],
        ],
        Dependency,
    ]
    # Bound component event methods (e.g. button.click, tab.select) don't
    # expose the ``block`` first-parameter present in EventListenerCallable,
    # so we also accept any callable that returns a Dependency.
    Trigger = Union[EventListenerCallable, Callable[..., Dependency]]


class EventListener(str):
    def __new__(cls, event_name, *_args, **_kwargs):
        return super().__new__(cls, event_name)

    def __init__(
        self,
        event_name: str,
        has_trigger: bool = True,
        config_data: Callable[..., dict[str, Any]] = lambda: {},
        show_progress: Literal["full", "minimal", "hidden"] = "full",
        callback: Callable | None = None,
        trigger_after: int | None = None,
        trigger_only_on_success: bool = False,
        trigger_only_on_failure: bool = False,
        doc: str = "",
        connection: Literal["sse", "stream"] = "sse",
        event_specific_args: list[dict[str, str]] | None = None,
    ):
        super().__init__()
        self.has_trigger = has_trigger
        self.config_data = config_data
        self.event_name = event_name
        self.show_progress = show_progress
        self.trigger_after = trigger_after
        self.trigger_only_on_success = trigger_only_on_success
        self.trigger_only_on_failure = trigger_only_on_failure
        self.callback = callback
        self.doc = doc
        self.connection = connection
        self.event_specific_args = event_specific_args or []
        self.listener = self._setup(
            event_name,
            has_trigger,
            show_progress,
            callback,
            trigger_after,
            trigger_only_on_success,
            trigger_only_on_failure,
            self.event_specific_args,
            self.connection,
        )
        if doc and self.listener.__doc__:
            self.listener.__doc__ = doc + self.listener.__doc__

    def set_doc(self, component: str):
        if self.listener.__doc__:
            self.listener.__doc__ = self.listener.__doc__.replace(
                "{{ component }}", component
            )

    def copy(self):
        return EventListener(
            self.event_name,
            self.has_trigger,
            self.config_data,
            self.show_progress,
            self.callback,
            self.trigger_after,
            self.trigger_only_on_success,
            self.trigger_only_on_failure,
            self.doc,
            self.connection,
            self.event_specific_args,
        )

    @staticmethod
    def _setup(
        _event_name: str,
        _has_trigger: bool,
        _show_progress: Literal["full", "minimal", "hidden"],
        _callback: Callable | None,
        _trigger_after: int | None,
        _trigger_only_on_success: bool,
        _trigger_only_on_failure: bool,
        _event_specific_args: list[dict[str, str]],
        _connection: Literal["sse", "stream"] = "sse",
    ):
        def event_trigger(
            block: Block | None,
            fn: Callable
            | StreamHandlerBase
            | None
            | Literal["decorator"] = "decorator",
            inputs: Component
            | BlockContext
            | Sequence[Component | BlockContext]
            | Set[Component | BlockContext]
            | None = None,
            outputs: Component
            | BlockContext
            | Sequence[Component | BlockContext]
            | Set[Component | BlockContext]
            | None = None,
            api_name: str | None = None,
            api_description: str | None | Literal[False] = None,
            scroll_to_output: bool = False,
            show_progress: Literal["full", "minimal", "hidden"] = _show_progress,
            show_progress_on: Component | Sequence[Component] | None = None,
            queue: bool = True,
            batch: bool = False,
            max_batch_size: int = 4,
            preprocess: bool = True,
            postprocess: bool = True,
            cancels: dict[str, Any] | list[dict[str, Any]] | None = None,
            trigger_mode: Literal["once", "multiple", "always_last"] | None = None,
            js: str | None = None,
            concurrency_limit: int | None | Literal["default"] = "default",
            concurrency_id: str | None = None,
            api_visibility: Literal["public", "private", "undocumented"] = "public",
            time_limit: int | None = None,
            on_time_limit: Literal["rejoin", "stop"] = "rejoin",
            stream_every: float | None = None,
            key: int | str | tuple[int | str, ...] | None = None,
            validator: Callable | None = None,
            eta: float | Callable[..., float | None] | None = None,
            inputs_kwargs: dict[str, Component | BlockContext] | None = None,
            transport: Literal["webrtc"] | WebRTCOptions | None = None,
        ) -> Dependency:
            """
            Parameters:
                fn: the function to call when this event is triggered. Often a machine learning model's prediction function. Each parameter of the function corresponds to one input component, and the function should return a single value or a tuple of values, with each element in the tuple corresponding to one output component. For `.stream()`, it can also be a generator function: each stream then runs one generator, which is called with no inputs (only special parameters such as `gr.Request`), is sent the inputs' values for each chunk (`value = yield outputs`; the value itself for one input, a tuple for several), and ends the stream if it returns. What it yields before the first chunk is not shown. With `transport=`, it can also be a handler class from `gradio.streaming` or an instance of one, such as `ReplyOnPause(fn)`.
                inputs: List of gradio.components to use as inputs. If the function takes no inputs, this should be an empty list.
                inputs_kwargs: Dictionary mapping function parameter names to gradio.components. The component values are passed to the function as keyword arguments.
                outputs: List of gradio.components to use as outputs. If the function returns no outputs, this should be an empty list.
                api_name: defines how the endpoint appears in the API docs. Can be a string or None. If set to a string, the endpoint will be exposed in the API docs with the given name. If None (default), the name of the function will be used as the API endpoint.
                api_description: Description of the API endpoint. Can be a string, None, or False. If set to a string, the endpoint will be exposed in the API docs with the given description. If None, the function's docstring will be used as the API endpoint description. If False, then no description will be displayed in the API docs.
                scroll_to_output: If True, will scroll to output component on completion
                show_progress: how to show the progress animation while event is running: "full" shows a spinner which covers the output component area as well as a runtime display in the upper right corner, "minimal" only shows the runtime display, "hidden" shows no progress animation at all
                show_progress_on: Component or list of components to show the progress animation on. If None, will show the progress animation on all of the output components.
                queue: If True, will place the request on the queue, if the queue has been enabled. If False, will not put this event on the queue, even if the queue has been enabled. If None, will use the queue setting of the gradio app.
                batch: If True, then the function should process a batch of inputs, meaning that it should accept a list of input values for each parameter. The lists should be of equal length (and be up to length `max_batch_size`). The function is then *required* to return a tuple of lists (even if there is only 1 output component), with each list in the tuple corresponding to one output component.
                max_batch_size: Maximum number of inputs to batch together if this is called from the queue (only relevant if batch=True)
                preprocess: If False, will not run preprocessing of component data before running 'fn' (e.g. leaving it as a base64 string if this method is called with the `Image` component).
                postprocess: If False, will not run postprocessing of component data before returning 'fn' output to the browser.
                cancels: A list of other events to cancel when this listener is triggered. For example, setting cancels=[click_event] will cancel the click_event, where click_event is the return value of another components .click method. Functions that have not yet run (or generators that are iterating) will be cancelled, but functions that are currently running will be allowed to finish.
                trigger_mode: If "once" (default for all events except `.change()`) would not allow any submissions while an event is pending. If set to "multiple", unlimited submissions are allowed while pending, and "always_last" (default for `.change()` and `.key_up()` events) would allow a second submission after the pending event is complete.
                js: Optional frontend JavaScript to run before 'fn', provided as either a function or a raw code string. A function receives the values of 'inputs' and 'outputs' as arguments; raw code can access them through `arguments`. Return a list of values for the output components.
                concurrency_limit: If set, this is the maximum number of this event that can be running simultaneously. Can be set to None to mean no concurrency_limit (any number of this event can be running simultaneously). Set to "default" to use the default concurrency limit (defined by the `default_concurrency_limit` parameter in `Blocks.queue()`, which itself is 1 by default).
                concurrency_id: If set, this is the id of the concurrency group. Events with the same concurrency_id will be limited by the lowest set concurrency_limit.
                api_visibility: controls the visibility and accessibility of this endpoint. Can be "public" (shown in API docs and callable by clients), "private" (hidden from API docs and not callable by the Gradio client libraries), or "undocumented" (hidden from API docs but callable by clients and via gr.load). If fn is None, api_visibility will automatically be set to "private".
                key: A unique key for this event listener to be used in @gr.render(). If set, this value identifies an event as identical across re-renders when the key is identical.
                validator: Optional validation function to run before the main function. If provided, this function will be executed first with queue=False, and only if it completes successfully will the main function be called. The validator receives the same inputs as the main function, including the same keyword arguments when `inputs_kwargs` is used, so its signature must accept those keyword names. It should return a `gr.validate()` for each input value.
                eta: An estimate of how long, in seconds, the function takes to run, used for the ETA shown while the event waits in the queue instead of the average of past runs. Can be a number, or a regular (non-async) function that receives the raw input values sent by the client (before preprocessing) and returns a number, e.g. `lambda prompt, steps: steps * 0.2`. Unlike `validator`, it always gets one positional argument per input in order (even when `inputs` is a set or `inputs_kwargs` is used), and `gr.State` inputs arrive as None. File inputs arrive as dicts whose `path` has been checked to be a user upload; if one is not, the function is not called. If it returns None, raises, or takes longer than 1 second, the average of past runs is used.
                transport: how the media of a stream travels. None (default) sends it through the queue. "webrtc" (or a `gr.WebRTCOptions` with its settings) streams it over a WebRTC peer connection, for real-time audio and video: `.stream()` of a gr.Image, gr.Audio or gr.Video with the component among the inputs sends the camera or microphone to `fn` (and plays what `fn` returns when it is among the outputs too), and another event (or `gr.on`) that has one of them among its outputs, but not among its inputs, streams the media that the generator `fn` yields. Such a generator that takes none of the inputs as parameters is sent their values at each step instead (`value = yield outputs`, from a bare first `yield`), as they are then, so that it follows the inputs while the page changes them, such as the keys pressed in a game. The function still takes one value per input and returns one value per output (or, as a generator, is sent them and yields its outputs, see `fn`); the media comes and goes as numpy arrays (an RGB frame, or `(sample_rate, samples)` for audio), so a streamed gr.Image or gr.Audio needs `type="numpy"`. Clients without the page's media (the Python client, curl, MCP) can call the stream once with a file: an image as one frame, or a whole audio file as one chunk. A stream that only sends media runs its generator as a generator event does, within `time_limit` (checked between the items it yields; with "rejoin", it goes on while nobody waits), and a whole audio stream comes back at the end. A stream with a handler class, or a gr.Video stream, only the page can start. Requires the `webrtc` extra: `pip install "gradio[webrtc]"`.
            """

            if fn == "decorator":
                root_block = get_blocks_context()
                js_only_dep: Dependency | None = None
                created_fn_ids: set[int] = set()
                prior_fn_id = post_fn_id = 0
                if isinstance(js, str) and root_block is not None:
                    # A js string can run entirely in the frontend without a backend
                    # fn, so register the event immediately with fn=None in case this
                    # call is not being used as a decorator, e.g. `btn.click(js=...)`.
                    # If it is used as a decorator after all, `wrapper` removes this
                    # js-only event before registering the decorated function.
                    prior_fn_ids = set(root_block.fns)
                    prior_fn_id = root_block.fn_id
                    js_only_dep = event_trigger(
                        block=block,
                        fn=None,
                        inputs=inputs,
                        outputs=outputs,
                        inputs_kwargs=inputs_kwargs,
                        api_name=api_name,
                        api_description=api_description,
                        scroll_to_output=scroll_to_output,
                        show_progress=show_progress,
                        show_progress_on=show_progress_on,
                        queue=queue,
                        batch=batch,
                        max_batch_size=max_batch_size,
                        preprocess=preprocess,
                        postprocess=postprocess,
                        cancels=cancels,
                        trigger_mode=trigger_mode,
                        js=js,
                        concurrency_limit=concurrency_limit,
                        concurrency_id=concurrency_id,
                        api_visibility=api_visibility,
                        time_limit=time_limit,
                        on_time_limit=on_time_limit,
                        stream_every=stream_every,
                        key=key,
                        validator=validator,
                        eta=eta,
                        # Refused with js, rather than a plain stream
                        transport=transport,
                    )
                    created_fn_ids = set(root_block.fns) - prior_fn_ids
                    post_fn_id = root_block.fn_id

                def wrapper(func):
                    if js_only_dep is not None and root_block is not None:
                        for fn_id in created_fn_ids:
                            root_block.fns.pop(fn_id, None)
                        if root_block.fn_id == post_fn_id:
                            root_block.fn_id = prior_fn_id
                    event_trigger(
                        block=block,
                        fn=func,
                        inputs=inputs,
                        outputs=outputs,
                        inputs_kwargs=inputs_kwargs,
                        api_name=api_name,
                        api_description=api_description,
                        scroll_to_output=scroll_to_output,
                        show_progress=show_progress,
                        show_progress_on=show_progress_on,
                        queue=queue,
                        batch=batch,
                        max_batch_size=max_batch_size,
                        preprocess=preprocess,
                        postprocess=postprocess,
                        cancels=cancels,
                        trigger_mode=trigger_mode,
                        js=js,
                        concurrency_limit=concurrency_limit,
                        concurrency_id=concurrency_id,
                        api_visibility=api_visibility,
                        time_limit=time_limit,
                        on_time_limit=on_time_limit,
                        stream_every=stream_every,
                        key=key,
                        validator=validator,
                        eta=eta,
                        transport=transport,
                    )

                    @wraps(func)
                    def inner(*args, **kwargs):
                        return func(*args, **kwargs)

                    return inner

                if js_only_dep is not None:
                    js_only_dep.fn = wrapper
                    return js_only_dep
                return Dependency(None, {}, None, wrapper)

            from gradio.components.base import StreamingInput

            if isinstance(block, StreamingInput) and "stream" in block.events:
                block.check_streamable()
            if isinstance(show_progress, bool):
                show_progress = "full" if show_progress else "hidden"

            root_block = get_blocks_context()
            if root_block is None:
                raise AttributeError(
                    f"Cannot call {_event_name} outside of a gradio.Blocks context."
                )

            event_target = EventListenerMethod(
                block if _has_trigger else None, _event_name
            )

            if transport is None:
                _check_video_stream(block, _event_name)
            check_transport(fn, transport)
            if transport is not None:
                if _trigger_after is not None:
                    raise ValueError(
                        "A stream with transport= cannot be chained with "
                        f".{_event_name}(): start it from a component's event."
                    )
                _check_transport_settings(
                    queue=queue,
                    batch=batch,
                    preprocess=preprocess,
                    postprocess=postprocess,
                    js=js,
                    validator=validator,
                    eta=eta,
                    inputs_kwargs=inputs_kwargs,
                )
                from gradio.webrtc.transport import blocks_stream

                dep, dep_index = blocks_stream(
                    block,
                    cast(Callable, fn),
                    _ordered_blocks(inputs),
                    _ordered_blocks(outputs),
                    transport=transport,
                    triggers=[event_target],
                    time_limit=time_limit,
                    on_time_limit=on_time_limit,
                    stream_every=stream_every,
                    concurrency_limit=concurrency_limit,
                    concurrency_id=concurrency_id,
                    show_progress=show_progress,
                    trigger_mode=trigger_mode,
                    show_progress_on=show_progress_on,
                    scroll_to_output=scroll_to_output,
                    key=key,
                    api_name=api_name,
                    api_description=api_description,
                    api_visibility=api_visibility,
                )
                set_cancel_events([event_target], cancels)
                # e.g. .stream() puts its component in streaming mode, except
                # gr.Video, where that means HLS output for every event (its
                # live stream follows stream_transport instead)
                if _callback and not _is_video_stream(block, _event_name):
                    _callback(block)
                return Dependency(block, dep.get_config(), dep_index, fn)

            dep, dep_index = root_block.set_event_trigger(
                [event_target],
                # Not a handler: check_transport refused one without transport=
                cast(Callable | None, fn),
                inputs,
                outputs,
                inputs_kwargs=inputs_kwargs,
                preprocess=preprocess,
                postprocess=postprocess,
                scroll_to_output=scroll_to_output,
                show_progress=show_progress,
                show_progress_on=show_progress_on,
                api_name=api_name,
                api_description=api_description,
                js=js,
                concurrency_limit=concurrency_limit,
                concurrency_id=concurrency_id,
                queue=queue,
                batch=batch,
                max_batch_size=max_batch_size,
                trigger_after=_trigger_after,
                trigger_only_on_success=_trigger_only_on_success,
                trigger_only_on_failure=_trigger_only_on_failure,
                trigger_mode=trigger_mode,
                api_visibility=api_visibility,
                connection=_connection,
                time_limit=time_limit,
                on_time_limit=on_time_limit,
                stream_every=0.5 if stream_every is None else stream_every,
                event_specific_args=[
                    d["name"]
                    for d in _event_specific_args
                    if d.get("component_prop", "true") != "false"
                ]
                if _event_specific_args
                else None,
                key=key,
                validator=validator,
                eta=eta,
            )
            set_cancel_events(
                [event_target],
                cancels,
            )
            if _callback:
                _callback(block)
            return Dependency(block, dep.get_config(), dep_index, fn)

        event_trigger.event_name = _event_name  # type: ignore
        event_trigger.has_trigger = _has_trigger  # type: ignore
        event_trigger.callback = _callback  # type: ignore
        event_trigger.connection = _connection  # type: ignore
        event_specific_args = (
            [
                d["name"]
                for d in _event_specific_args
                if d.get("component_prop", "true") != "false"
            ]
            if _event_specific_args
            else None
        )
        event_trigger.event_specific_args = event_specific_args  # type: ignore
        return event_trigger


def _check_transport_settings(
    *,
    queue: bool,
    batch: bool,
    preprocess: bool,
    postprocess: bool,
    js: Any,
    validator: Any,
    eta: Any,
    inputs_kwargs: Any,
) -> None:
    """Raises for the settings of an event listener (or gr.on) that a stream
    with transport= does not take, and when the webrtc extra is missing."""
    unsupported = [
        name
        for name, given in (
            ("queue", not queue),
            ("batch", batch),
            ("preprocess", not preprocess),
            ("postprocess", not postprocess),
            ("js", js is not None),
            ("validator", validator is not None),
            ("eta", eta is not None),
            ("inputs_kwargs", bool(inputs_kwargs)),
        )
        if given
    ]
    if unsupported:
        raise ValueError(
            f"A stream with transport= does not support {', '.join(unsupported)}."
        )
    if LocalContext.renderable.get(None) is not None:
        # A re-render replaces its events, including a running stream
        raise ValueError(
            "A stream with transport= cannot be set up inside a @gr.render "
            "function. Set it up outside the render function; to switch "
            "between streams, use several components and change their "
            "visibility."
        )
    from gradio.webrtc import require_webrtc

    require_webrtc()


def _ordered_blocks(blocks: Any) -> list:
    """The inputs or outputs of a WebRTC stream as a list: their order matches
    the function's parameters and return values."""
    if blocks is None:
        return []
    if isinstance(blocks, set | frozenset):
        raise TypeError(
            "Pass the inputs and outputs of a stream with transport= as a list."
        )
    if isinstance(blocks, Sequence):
        return list(blocks)
    return [blocks]


@document()
def on(
    triggers: Sequence[Trigger] | Trigger | None = None,
    fn: Callable[..., Any] | None | Literal["decorator"] = "decorator",
    inputs: Component
    | BlockContext
    | Sequence[Component | BlockContext]
    | Set[Component | BlockContext]
    | None = None,
    outputs: Component
    | BlockContext
    | Sequence[Component | BlockContext]
    | Set[Component | BlockContext]
    | None = None,
    *,
    inputs_kwargs: dict[str, Component | BlockContext] | None = None,
    api_visibility: Literal["public", "private", "undocumented"] = "public",
    api_name: str | None = None,
    api_description: str | None | Literal[False] = None,
    scroll_to_output: bool = False,
    show_progress: Literal["full", "minimal", "hidden"] = "full",
    show_progress_on: Component | Sequence[Component] | None = None,
    queue: bool = True,
    batch: bool = False,
    max_batch_size: int = 4,
    preprocess: bool = True,
    postprocess: bool = True,
    cancels: dict[str, Any] | list[dict[str, Any]] | None = None,
    trigger_mode: Literal["once", "multiple", "always_last"] | None = None,
    js: str | None = None,
    concurrency_limit: int | None | Literal["default"] = "default",
    concurrency_id: str | None = None,
    time_limit: int | None = None,
    on_time_limit: Literal["rejoin", "stop"] = "rejoin",
    stream_every: float | None = None,
    key: int | str | tuple[int | str, ...] | None = None,
    validator: Callable | None = None,
    eta: float | Callable[..., float | None] | None = None,
    transport: Literal["webrtc"] | WebRTCOptions | None = None,
) -> Dependency:
    """
    Sets up an event listener that triggers a function when the specified event(s) occur. This is especially
    useful when the same function should be triggered by multiple events. Only a single API endpoint is generated
    for all events in the triggers list.

    Parameters:
        triggers: List of triggers to listen to, e.g. [btn.click, number.change]. If None, will run on app load and changes to any inputs.
        fn: the function to call when this event is triggered. Often a machine learning model's prediction function. Each parameter of the function corresponds to one input component, and the function should return a single value or a tuple of values, with each element in the tuple corresponding to one output component.
        inputs: List of gradio.components to use as inputs. If the function takes no inputs, this should be an empty list.
        inputs_kwargs: Dictionary mapping function parameter names to gradio.components. The component values are passed to the function as keyword arguments.
        outputs: List of gradio.components to use as outputs. If the function returns no outputs, this should be an empty list.
        api_name: defines how the endpoint appears in the API docs. Can be a string or None. If set to a string, the endpoint will be exposed in the API docs with the given name. If None (default), the name of the function will be used as the API endpoint.
        scroll_to_output: If True, will scroll to output component on completion
        show_progress: how to show the progress animation while event is running: "full" shows a spinner which covers the output component area as well as a runtime display in the upper right corner, "minimal" only shows the runtime display, "hidden" shows no progress animation at all,
        show_progress_on: Component or list of components to show the progress animation on. If None, will show the progress animation on all of the output components.
        queue: If True, will place the request on the queue, if the queue has been enabled. If False, will not put this event on the queue, even if the queue has been enabled. If None, will use the queue setting of the gradio app.
        batch: If True, then the function should process a batch of inputs, meaning that it should accept a list of input values for each parameter. The lists should be of equal length (and be up to length `max_batch_size`). The function is then *required* to return a tuple of lists (even if there is only 1 output component), with each list in the tuple corresponding to one output component.
        max_batch_size: Maximum number of inputs to batch together if this is called from the queue (only relevant if batch=True)
        preprocess: If False, will not run preprocessing of component data before running 'fn' (e.g. leaving it as a base64 string if this method is called with the `Image` component).
        postprocess: If False, will not run postprocessing of component data before returning 'fn' output to the browser.
        cancels: A list of other events to cancel when this listener is triggered. For example, setting cancels=[click_event] will cancel the click_event, where click_event is the return value of another components .click method. Functions that have not yet run (or generators that are iterating) will be cancelled, but functions that are currently running will be allowed to finish.
        trigger_mode: If "once" (default for all events except `.change()`) would not allow any submissions while an event is pending. If set to "multiple", unlimited submissions are allowed while pending, and "always_last" (default for `.change()` and `.key_up()` events) would allow a second submission after the pending event is complete.
        js: Optional frontend JavaScript to run before 'fn', provided as either a function or a raw code string. A function receives the values of 'inputs' as arguments; raw code can access them through `arguments`. Return a list of values for the output components.
        concurrency_limit: If set, this is the maximum number of this event that can be running simultaneously. Can be set to None to mean no concurrency_limit (any number of this event can be running simultaneously). Set to "default" to use the default concurrency limit (defined by the `default_concurrency_limit` parameter in `Blocks.queue()`, which itself is 1 by default).
        concurrency_id: If set, this is the id of the concurrency group. Events with the same concurrency_id will be limited by the lowest set concurrency_limit.
        api_visibility: controls the visibility and accessibility of this endpoint. Can be "public" (shown in API docs and callable by clients), "private" (hidden from API docs and not callable by the Gradio client libraries), or "undocumented" (hidden from API docs but callable by clients and via gr.load). If fn is None, api_visibility will automatically be set to "private".
        time_limit: The time limit for the function to run. Parameter only used for the `.stream()` event.
        on_time_limit: What happens when a stream reaches its `time_limit`. "rejoin" (default): if others are waiting, for its slot (`concurrency_limit`) or for a worker (`max_threads`) that streams keep busy, the page joins the queue again, keeping the microphone or camera on, so that they get their turn; if nobody waits, the stream goes on and its time limit counts again. "stop": the stream ends and the microphone or camera turns off, which keeps every stream within the limit (e.g. when streams cost money or GPU quota). Parameter only used for the `.stream()` event.
        stream_every: The latency (in seconds) at which stream chunks are sent to the backend. Defaults to 0.5 seconds. With `transport=`, the shortest interval between calls of a video function (unset: every frame, up to 30 a second), or how many seconds of audio an audio function gets per call (0.5 if unset). Parameter only used for the `.stream()` event, and for a stream with `transport=`.
        validator: Optional validation function to run before the main function. If provided, this function will be executed first with queue=False, and only if it completes successfully will the main function be called. The validator receives the same inputs as the main function, including the same keyword arguments when `inputs_kwargs` is used, so its signature must accept those keyword names. It should return a `gr.validate()` for each input value.
        eta: An estimate of how long, in seconds, the function takes to run, used for the ETA shown while the event waits in the queue instead of the average of past runs. Can be a number, or a regular (non-async) function that receives the raw input values sent by the client (before preprocessing) and returns a number, e.g. `lambda prompt, steps: steps * 0.2`. Unlike `validator`, it always gets one positional argument per input in order (even when `inputs` is a set or `inputs_kwargs` is used), and `gr.State` inputs arrive as None. File inputs arrive as dicts whose `path` has been checked to be a user upload; if one is not, the function is not called. If it returns None, raises, or takes longer than 1 second, the average of past runs is used.
        transport: streams media over WebRTC, as `transport=` of an event listener does: "webrtc", or a `gr.WebRTCOptions` with its settings. Typically with triggers such as `[button.click, textbox.submit]` that start a stream whose generator `fn` yields media to a gr.Image, gr.Audio or gr.Video among the outputs. A `.stream()` trigger is taken only on its own, as that component's Record button starts and stops the stream. Requires the `webrtc` extra: `pip install "gradio[webrtc]"`.
    Example:
        import gradio as gr
        with gr.Blocks() as demo:
            with gr.Row():
                input = gr.Textbox()
                button = gr.Button("Submit")
            output = gr.Textbox()
            gr.on(
                triggers=[button.click, input.submit],
                fn=lambda x: x,
                inputs=[input],
                outputs=[output]
            )
        demo.launch()
    """
    from gradio.blocks import Block

    if not isinstance(triggers, Sequence) and triggers is not None:
        triggers = [triggers]
    triggers_typed = cast(Sequence[EventListener], triggers)

    if isinstance(inputs, Block):
        inputs = [inputs]  # type: ignore

    if fn == "decorator":
        root_block = get_blocks_context()
        js_only_dep: Dependency | None = None
        created_fn_ids: set[int] = set()
        prior_fn_id = post_fn_id = 0
        if isinstance(js, str) and root_block is not None:
            # A js string can run entirely in the frontend without a backend fn, so
            # register the event immediately with fn=None in case this call is not
            # being used as a decorator, e.g. `gr.on(triggers, js=...)`. If it is
            # used as a decorator after all, `wrapper` removes this js-only event
            # before registering the decorated function.
            prior_fn_ids = set(root_block.fns)
            prior_fn_id = root_block.fn_id
            js_only_dep = on(
                triggers,
                fn=None,
                inputs=inputs,
                outputs=outputs,
                inputs_kwargs=inputs_kwargs,
                api_name=api_name,
                api_description=api_description,
                scroll_to_output=scroll_to_output,
                show_progress=show_progress,
                show_progress_on=show_progress_on,
                queue=queue,
                batch=batch,
                max_batch_size=max_batch_size,
                preprocess=preprocess,
                postprocess=postprocess,
                cancels=cancels,
                js=js,
                concurrency_limit=concurrency_limit,
                concurrency_id=concurrency_id,
                api_visibility=api_visibility,
                trigger_mode=trigger_mode,
                time_limit=time_limit,
                on_time_limit=on_time_limit,
                stream_every=stream_every,
                key=key,
                validator=validator,
                eta=eta,
                # Refused with js, rather than a plain event
                transport=transport,
            )
            created_fn_ids = set(root_block.fns) - prior_fn_ids
            post_fn_id = root_block.fn_id

        def wrapper(func):
            if js_only_dep is not None and root_block is not None:
                for fn_id in created_fn_ids:
                    root_block.fns.pop(fn_id, None)
                if root_block.fn_id == post_fn_id:
                    root_block.fn_id = prior_fn_id
            on(
                triggers,
                fn=func,
                inputs=inputs,
                outputs=outputs,
                inputs_kwargs=inputs_kwargs,
                api_name=api_name,
                api_description=api_description,
                scroll_to_output=scroll_to_output,
                show_progress=show_progress,
                show_progress_on=show_progress_on,
                queue=queue,
                batch=batch,
                max_batch_size=max_batch_size,
                preprocess=preprocess,
                postprocess=postprocess,
                cancels=cancels,
                js=js,
                concurrency_limit=concurrency_limit,
                concurrency_id=concurrency_id,
                api_visibility=api_visibility,
                trigger_mode=trigger_mode,
                time_limit=time_limit,
                on_time_limit=on_time_limit,
                stream_every=stream_every,
                key=key,
                validator=validator,
                eta=eta,
                transport=transport,
            )

            @wraps(func)
            def inner(*args, **kwargs):
                return func(*args, **kwargs)

            return inner

        if js_only_dep is not None:
            js_only_dep.fn = wrapper
            return js_only_dep
        return Dependency(None, {}, None, wrapper)

    root_block = get_blocks_context()
    if root_block is None:
        raise Exception("Cannot call on() outside of a gradio.Blocks context.")
    check_transport(fn, transport)
    # Checked here as well as in set_event_trigger, because trigger inference below
    # would otherwise iterate a dict's keys first.
    from gradio.blocks import reject_dict_inputs

    reject_dict_inputs(inputs)
    if triggers is None:
        trigger_inputs = list(inputs or [])  # ty: ignore[invalid-argument-type]
        trigger_inputs.extend((inputs_kwargs or {}).values())
        methods = (
            [EventListenerMethod(input, "change") for input in trigger_inputs]
            if trigger_inputs
            else []
        ) + [EventListenerMethod(root_block, "load")]  # type: ignore
    else:
        methods = [
            EventListenerMethod(t.__self__ if t.has_trigger else None, t.event_name)  # type: ignore
            for t in triggers_typed
        ]
        if transport is None:
            for method in methods:
                _check_video_stream(method.block, method.event_name)
    if transport is not None:
        return _on_with_transport(
            triggers_typed,
            methods,
            fn,
            inputs,
            outputs,
            transport=transport,
            queue=queue,
            batch=batch,
            preprocess=preprocess,
            postprocess=postprocess,
            js=js,
            validator=validator,
            eta=eta,
            inputs_kwargs=inputs_kwargs,
            cancels=cancels,
            time_limit=time_limit,
            on_time_limit=on_time_limit,
            stream_every=stream_every,
            concurrency_limit=concurrency_limit,
            concurrency_id=concurrency_id,
            show_progress=show_progress,
            show_progress_on=show_progress_on,
            trigger_mode=trigger_mode,
            scroll_to_output=scroll_to_output,
            key=key,
            api_name=api_name,
            api_description=api_description,
            api_visibility=api_visibility,
        )
    if triggers:
        for trigger in triggers:
            if trigger.callback:  # type: ignore
                trigger.callback(trigger.__self__)  # type: ignore
    dep, dep_index = root_block.set_event_trigger(
        methods,
        fn,
        inputs,
        outputs,
        inputs_kwargs=inputs_kwargs,
        preprocess=preprocess,
        postprocess=postprocess,
        scroll_to_output=scroll_to_output,
        show_progress=show_progress,
        show_progress_on=show_progress_on,
        api_name=api_name,
        api_description=api_description,
        js=js,
        concurrency_limit=concurrency_limit,
        concurrency_id=concurrency_id,
        queue=queue,
        batch=batch,
        max_batch_size=max_batch_size,
        api_visibility=api_visibility,
        trigger_mode=trigger_mode,
        connection="stream"
        if any(t.connection == "stream" for t in (triggers_typed or []))
        else "sse",
        event_specific_args=[
            a
            for t in (triggers_typed or [])
            for a in cast(list[str], t.event_specific_args or [])
        ],
        time_limit=time_limit,
        on_time_limit=on_time_limit,
        stream_every=0.5 if stream_every is None else stream_every,
        key=key,
        validator=validator,
        eta=eta,
    )
    set_cancel_events(methods, cancels)
    return Dependency(None, dep.get_config(), dep_index, fn)


def _on_with_transport(
    triggers: Sequence[EventListener] | None,
    methods: list[EventListenerMethod],
    fn: Any,
    inputs: Any,
    outputs: Any,
    *,
    transport: Any,
    queue: bool,
    batch: bool,
    preprocess: bool,
    postprocess: bool,
    js: Any,
    validator: Any,
    eta: Any,
    inputs_kwargs: Any,
    cancels: Any,
    **stream_settings: Any,
) -> Dependency:
    """`gr.on(..., transport=...)`: a stream over WebRTC that any of the
    triggers starts. Its media component is the one whose `.stream()` is the
    trigger (on its own), or else the media among the outputs."""
    if not triggers:
        raise ValueError(
            "gr.on() with transport= needs its triggers, e.g. "
            "[button.click, textbox.submit]: a stream does not start on load."
        )
    streams = [m for m in methods if m.event_name == "stream"]
    if streams and len(methods) > 1:
        raise ValueError(
            "gr.on() with transport= takes a .stream() trigger only on its own: "
            "that component's Record button starts and stops the stream."
        )
    _check_transport_settings(
        queue=queue,
        batch=batch,
        preprocess=preprocess,
        postprocess=postprocess,
        js=js,
        validator=validator,
        eta=eta,
        inputs_kwargs=inputs_kwargs,
    )
    from gradio.webrtc.transport import blocks_stream

    dep, dep_index = blocks_stream(
        streams[0].block if streams else None,
        cast(Callable, fn),
        _ordered_blocks(inputs),
        _ordered_blocks(outputs),
        transport=transport,
        triggers=methods,
        **stream_settings,
    )
    set_cancel_events(methods, cancels)
    # e.g. .stream() puts its component in streaming mode, except gr.Video
    # (as with an event listener's transport=)
    for trigger in triggers:
        block = trigger.__self__ if trigger.has_trigger else None  # ty: ignore[missing-attribute]
        if trigger.callback and not _is_video_stream(block, trigger.event_name):
            trigger.callback(block)
    return Dependency(None, dep.get_config(), dep_index, fn)


@document()
def api(
    fn: Callable | Literal["decorator"] = "decorator",
    *,
    api_name: str | None = None,
    api_description: str | None = None,
    queue: bool = True,
    batch: bool = False,
    max_batch_size: int = 4,
    concurrency_limit: int | None | Literal["default"] = "default",
    concurrency_id: str | None = None,
    api_visibility: Literal["public", "private", "undocumented"] = "public",
    time_limit: int | None = None,
    stream_every: float = 0.5,
) -> Dependency:
    """
    Sets up an API or MCP endpoint for a generic function without needing define events listeners or components. Derives its typing from type hints in the provided function's signature rather than the components.

    Parameters:
        fn: the function to call when this event is triggered. Often a machine learning model's prediction function. The function should be fully typed, and the type hints will be used to derive the typing information for the API/MCP endpoint.
        api_name: defines how the endpoint appears in the API docs. Can be a string or None. If set to a string, the endpoint will be exposed in the API docs with the given name. If None (default), the name of the function will be used as the API endpoint.
        api_description: Description of the API endpoint. Can be a string, None, or False. If set to a string, the endpoint will be exposed in the API docs with the given description. If None, the function's docstring will be used as the API endpoint description. If False, then no description will be displayed in the API docs.
        queue: If True, will place the request on the queue, if the queue has been enabled. If False, will not put this event on the queue, even if the queue has been enabled. If None, will use the queue setting of the gradio app.
        batch: If True, then the function should process a batch of inputs, meaning that it should accept a list of input values for each parameter. The lists should be of equal length (and be up to length `max_batch_size`). The function is then *required* to return a tuple of lists (even if there is only 1 output component), with each list in the tuple corresponding to one output component.
        max_batch_size: Maximum number of inputs to batch together if this is called from the queue (only relevant if batch=True)
        concurrency_limit: If set, this is the maximum number of this event that can be running simultaneously. Can be set to None to mean no concurrency_limit (any number of this event can be running simultaneously). Set to "default" to use the default concurrency limit (defined by the `default_concurrency_limit` parameter in `Blocks.queue()`, which itself is 1 by default).
        concurrency_id: If set, this is the id of the concurrency group. Events with the same concurrency_id will be limited by the lowest set concurrency_limit.
        api_visibility: controls the visibility and accessibility of this endpoint. Can be "public" (shown in API docs and callable by clients), "private" (hidden from API docs and not callable by the Gradio client libraries), or "undocumented" (hidden from API docs but callable by clients and via gr.load). If fn is None, api_visibility will automatically be set to "private".
        time_limit: The time limit for the function to run. Parameter only used for the `.stream()` event.
        stream_every: The latency (in seconds) at which stream chunks are sent to the backend. Defaults to 0.5 seconds. Parameter only used for the `.stream()` event.
    Example:
        import gradio as gr
        with gr.Blocks() as demo:
            with gr.Row():
                input = gr.Textbox()
                button = gr.Button("Submit")
            output = gr.Textbox()
            def fn(a: int, b: int, c: list[str]) -> tuple[int, str]:
                return a + b, c[a:b]
            gr.api(fn, api_name="add_and_slice")
        _, url, _ = demo.launch()

        from gradio_client import Client
        client = Client(url)
        result = client.predict(
                a=3,
                b=5,
                c=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                api_name="/add_and_slice"
        )
        print(result)
    """
    if fn == "decorator":

        def wrapper(func):
            api(
                fn=func,
                api_name=api_name,
                api_description=api_description,
                queue=queue,
                batch=batch,
                max_batch_size=max_batch_size,
                concurrency_limit=concurrency_limit,
                concurrency_id=concurrency_id,
                api_visibility=api_visibility,
                time_limit=time_limit,
                stream_every=stream_every,
            )

            @wraps(func)
            def inner(*args, **kwargs):
                return func(*args, **kwargs)

            return inner

        return Dependency(None, {}, None, wrapper)

    root_block = get_blocks_context()
    if root_block is None:
        raise Exception("Cannot call api() outside of a gradio.Blocks context.")
    check_transport(fn, None)

    from gradio.components.api_component import Api

    fn_params = get_function_params(fn)
    return_types = get_return_types(fn)

    def ordinal(n):
        return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"

    if any(param[3] is None for param in fn_params):
        raise ValueError(
            "API endpoints must have type hints. Please specify a type hint for all parameters."
        )
    inputs = [
        Api(
            default_value if has_default else None,
            python_type_to_json_schema(_type),
            ordinal(i + 1),
        )
        for i, (_, has_default, default_value, _type) in enumerate(fn_params)
    ]
    outputs = [
        Api(None, python_type_to_json_schema(type), ordinal(i + 1))
        for i, type in enumerate(return_types)
    ]

    dep, dep_index = root_block.set_event_trigger(
        [],
        fn,
        inputs,
        outputs,
        preprocess=False,
        postprocess=False,
        scroll_to_output=False,
        show_progress="hidden",
        api_name=api_name,
        api_description=api_description,
        js=None,
        concurrency_limit=concurrency_limit,
        concurrency_id=concurrency_id,
        queue=queue,
        batch=batch,
        max_batch_size=max_batch_size,
        api_visibility=api_visibility,
        trigger_mode=None,
        time_limit=time_limit,
        stream_every=stream_every,
    )
    return Dependency(None, dep.get_config(), dep_index, fn)


class Events:
    change = EventListener(
        "change",
        doc="Triggered when the value of the {{ component }} changes either because of user input (e.g. a user types in a textbox) OR because of a function update (e.g. an image receives a value from the output of an event trigger). See `.input()` for a listener that is only triggered by user input.",
    )
    input = EventListener(
        "input",
        doc="This listener is triggered when the user changes the value of the {{ component }}.",
    )
    click = EventListener("click", doc="Triggered when the {{ component }} is clicked.")
    double_click = EventListener(
        "double_click", doc="Triggered when the {{ component }} is double clicked."
    )
    submit = EventListener(
        "submit",
        doc="This listener is triggered when the user presses the Enter key while the {{ component }} is focused.",
    )
    stop = EventListener(
        "stop",
        doc="This listener is triggered when the user clicks on the stop button or icon.",
    )
    edit = EventListener(
        "edit",
        doc="This listener is triggered when the user edits the {{ component }} (e.g. image) using the built-in editor.",
        callback=lambda block: (
            setattr(block, "editable", "user")
            if getattr(block, "editable", None) is None
            else None
        ),
    )
    clear = EventListener(
        "clear",
        doc="This listener is triggered when the user clears the {{ component }} using the clear button for the component.",
    )
    play = EventListener(
        "play",
        doc="This listener is triggered when the user plays the media in the {{ component }}.",
    )
    pause = EventListener(
        "pause",
        doc="This listener is triggered when the media in the {{ component }} stops for any reason.",
    )
    stop = EventListener(
        "stop",
        doc="This listener is triggered when the user reaches the end of the media playing in the {{ component }}.",
    )
    end = EventListener(
        "end",
        doc="This listener is triggered when the user reaches the end of the media playing in the {{ component }}.",
    )
    start_recording = EventListener(
        "start_recording",
        doc="This listener is triggered when the user starts recording with the {{ component }}.",
    )
    pause_recording = EventListener(
        "pause_recording",
        doc="This listener is triggered when the user pauses recording with the {{ component }}.",
    )
    stop_recording = EventListener(
        "stop_recording",
        doc="This listener is triggered when the user stops recording with the {{ component }}.",
    )
    focus = EventListener(
        "focus", doc="This listener is triggered when the {{ component }} is focused."
    )
    blur = EventListener(
        "blur",
        doc="This listener is triggered when the {{ component }} is unfocused/blurred.",
    )
    upload = EventListener(
        "upload",
        doc="This listener is triggered when the user uploads a file into the {{ component }}.",
    )
    release = EventListener(
        "release",
        doc="This listener is triggered when the user releases the mouse on this {{ component }}.",
    )
    select = EventListener(
        "select",
        callback=lambda block: setattr(block, "_selectable", True),
        doc="Event listener for when the user selects or deselects the {{ component }}. Uses event data gradio.SelectData to carry `value` referring to the label of the {{ component }}, and `selected` to refer to state of the {{ component }}. See https://www.gradio.app/main/docs/gradio/eventdata for more details.",
    )
    stream = EventListener(
        "stream",
        config_data=lambda: {"streamable": False},
        callback=lambda block: setattr(block, "streaming", True),
        doc="This listener is triggered when the user streams the {{ component }}.",
        connection="stream",
        show_progress="minimal",
        event_specific_args=[
            {
                "name": "stream_every",
                "type": "float | None = None",
                "doc": 'The shortest interval (in seconds) between calls of the function. Without `transport=`, it is how often stream chunks are sent to the backend, 0.5 seconds if unset. With `transport="webrtc"`, a video function is called with every frame if unset (up to 30 a second), and an audio function gets this many seconds of audio per call (0.5 if unset); handler classes ignore it. Parameter only used for the `.stream()` event.',
            },
            {
                "name": "time_limit",
                "type": "float | None = None",
                "doc": "How long a stream keeps its turn while others wait (see `on_time_limit`). It counts from the end of the stream's first call (or a handler class's start_up()), so getting ready, such as a generator waiting for its GPU, is not counted. Parameter only used for the `.stream()` event.",
                "component_prop": "false",
            },
            {
                "name": "on_time_limit",
                "type": 'Literal["rejoin", "stop"] = "rejoin"',
                "doc": 'What happens when a stream reaches its `time_limit`. "rejoin" (default): if others are waiting, for its slot (`concurrency_limit`) or for a worker (`max_threads`) that streams keep busy, the page joins the queue again, keeping the microphone or camera on, so that they get their turn; if nobody waits, the stream goes on and its time limit counts again. "stop": the stream ends and the microphone or camera turns off, which keeps every stream within the limit (e.g. when streams cost money or GPU quota). Parameter only used for the `.stream()` event.',
                "component_prop": "false",
            },
        ],
    )
    like = EventListener(
        "like",
        config_data=lambda: {"likeable": False},
        callback=lambda block: setattr(block, "likeable", True),
        doc="This listener is triggered when the user likes/dislikes from within the {{ component }}. This event has EventData of type gradio.LikeData that carries information, accessible through LikeData.index and LikeData.value. See EventData documentation on how to use this event data.",
    )
    example_select = EventListener(
        "example_select",
        doc="This listener is triggered when the user clicks on an example from within the {{ component }}. This event has SelectData of type gradio.SelectData that carries information, accessible through SelectData.index and SelectData.value. See SelectData documentation on how to use this event data.",
    )
    option_select = EventListener(
        "option_select",
        doc="This listener is triggered when the user clicks on an option from within the {{ component }}. This event has SelectData of type gradio.SelectData that carries information, accessible through SelectData.index and SelectData.value. See SelectData documentation on how to use this event data.",
    )
    load = EventListener(
        "load",
        doc="This listener is triggered when the {{ component }} initially loads in the browser.",
    )
    key_up = EventListener(
        "key_up",
        doc="This listener is triggered when the user presses a key while the {{ component }} is focused.",
    )
    apply = EventListener(
        "apply",
        doc="This listener is triggered when the user applies changes to the {{ component }} through an integrated UI action.",
    )
    delete = EventListener(
        "delete",
        doc="This listener is triggered when the user deletes and item from the {{ component }}. Uses event data gradio.DeletedFileData to carry `value` referring to the file that was deleted as an instance of FileData. See EventData documentation on how to use this event data",
    )
    tick = EventListener(
        "tick",
        doc="This listener is triggered at regular intervals defined by the {{ component }}.",
        show_progress="hidden",
    )
    undo = EventListener(
        "undo",
        doc="This listener is triggered when the user clicks the undo button in the chatbot message.",
        callback=lambda block: setattr(block, "_undoable", True),
        config_data=lambda: {"_undoable": False},
    )
    retry = EventListener(
        "retry",
        doc="This listener is triggered when the user clicks the retry button in the chatbot message.",
        callback=lambda block: setattr(block, "_retryable", True),
        config_data=lambda: {"_retryable": False},
    )
    expand = EventListener(
        "expand",
        doc="This listener is triggered when the {{ component }} is expanded.",
    )
    collapse = EventListener(
        "collapse",
        doc="This listener is triggered when the {{ component }} is collapsed.",
    )
    download = EventListener(
        "download",
        doc="This listener is triggered when the user downloads a file from the {{ component }}. Uses event data gradio.DownloadData to carry information about the downloaded file as a FileData object. See EventData documentation on how to use this event data",
    )
    copy = EventListener(
        "copy",
        doc="This listener is triggered when the user copies content from the {{ component }}. Uses event data gradio.CopyData to carry information about the copied content. See EventData documentation on how to use this event data",
    )


all_events = [
    event_listener
    for _, event_listener in Events.__dict__.items()
    if isinstance(event_listener, EventListener)
]
