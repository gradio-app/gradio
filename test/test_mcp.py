import asyncio
import base64
import contextlib
import copy
import json
import os
import tempfile
import time
from typing import Literal

import httpx2
import pytest
from gradio_client import handle_file
from mcp import Client, ClientSession
from mcp.client.streamable_http import streamable_http_client
from PIL import Image
from pydantic import BaseModel, TypeAdapter
from starlette.requests import Request

import gradio as gr
from gradio.data_classes import FileData
from gradio.mcp import GradioMCPServer


def test_gradio_mcp_server_initialization(test_mcp_app):
    server = GradioMCPServer(test_mcp_app)
    assert server.blocks == test_mcp_app
    assert server.mcp_server is not None


def test_get_block_fn_from_tool_name(test_mcp_app):
    server = GradioMCPServer(test_mcp_app)
    result = server.get_block_fn_from_endpoint_name("test_tool")
    assert result == test_mcp_app.fns[0]
    result = server.get_block_fn_from_endpoint_name("nonexistent_tool")
    assert result is None


def test_generate_tool_names_correctly_for_interfaces():
    def echo(x):
        return x

    class MyCallable:
        def __call__(self, x):
            return x

    app = gr.TabbedInterface(
        [
            gr.Interface(echo, "text", "text"),
            gr.Interface(echo, "image", "image"),
            gr.Interface(lambda x: x, "audio", "audio"),
            gr.Interface(MyCallable(), "text", "text"),
        ]
    )
    server = GradioMCPServer(app)
    assert list(server.tool_to_endpoint.keys()) == [
        "echo",
        "echo_1",
        "_lambda_",
        "MyCallable",
    ]


def test_convert_strings_to_filedata(test_mcp_app):
    server = GradioMCPServer(test_mcp_app)

    test_data = {
        "text": "test text",
        "image": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    }
    schema, _ = server.simplify_filedata_schema(
        {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "image": FileData.model_json_schema(),
            },
        }
    )
    result = server.convert_strings_to_filedata(test_data, schema)
    assert isinstance(result["image"], dict)
    result["image"] = FileData(**result["image"])
    assert os.path.exists(result["image"].path)

    test_data = {"image": "invalid_data"}
    with pytest.raises(ValueError):
        server.convert_strings_to_filedata(test_data, schema)


def test_file_urls_are_converted_wherever_the_schema_has_a_file():
    class Photo(BaseModel):
        image: FileData
        caption: str = ""

    class Note(BaseModel):
        text: str

    url = "https://example.com/a.png"
    with gr.Blocks() as demo:

        @gr.api
        def optional(f: FileData | None = None) -> str:
            return ""

        @gr.api
        def optional_list(f: list[FileData] | None = None) -> str:
            return ""

        @gr.api
        def mapping(f: dict[str, FileData]) -> str:
            return ""

        @gr.api
        def file_or_text(f: FileData | str) -> str:
            return ""

        @gr.api
        def optional_file_or_text(f: FileData | str | None = None) -> str:
            return ""

        @gr.api
        def optional_model(f: Photo | None = None) -> str:
            return ""

        @gr.api
        def model_or_mapping(f: Photo | dict[str, str]) -> str:
            return ""

        @gr.api
        def model_or_number_mapping(f: Photo | dict[str, int | bool]) -> str:
            return ""

        @gr.api
        def model_or_file_mapping(f: Photo | dict[str, FileData]) -> str:
            return ""

        @gr.api
        def model_or_note(f: Photo | Note) -> str:
            return ""

        @gr.api
        def tagged_tuple(
            f: tuple[Literal["file"], FileData]
            | tuple[Literal["text"], str]
            | tuple[str, str, str],
        ) -> str:
            return ""

        @gr.api
        def file_next_to_meta(f: FileData, path: str, meta: dict) -> str:
            return ""

        @gr.api
        def no_file(f: str, path: str, meta: str | None = None) -> str:
            return ""

        def gallery(f):
            return ""

        def slider(f):
            return ""

        def style(f, name):
            return ""

        out = gr.Textbox()
        gr.Button().click(gallery, gr.Gallery(), out)
        gr.Button().click(slider, gr.ImageSlider(), out)
        dropdown = gr.Dropdown(["a", "b"], allow_custom_value=True)
        gr.Button().click(style, [gr.Image(), dropdown], out)

    server = GradioMCPServer(demo)

    def convert(tool_name, value, **other_arguments):
        schema, _ = server.get_input_schema(tool_name)
        arguments = {"f": value, **other_arguments}
        return server.convert_strings_to_filedata(arguments, schema)["f"]

    file = handle_file(url)
    assert convert("optional", url) == file
    assert convert("optional_list", [url, url]) == [file, file]
    assert convert("mapping", {"a": url}) == {"a": file}
    assert convert("gallery", [{"image": url, "caption": url}]) == [
        {"image": file, "caption": url}
    ]
    assert convert("slider", [url, None]) == [file, None]
    assert convert("style", url, name="not a choice") == file
    assert convert("optional_model", {"image": url, "undeclared": 1}) == {
        "image": file,
        "undeclared": 1,
    }
    for texts in ({"image": "text"}, {"image": "text", "caption": "text"}):
        assert convert("model_or_mapping", texts) == texts
    for tool_name, extra in (
        ("model_or_number_mapping", 1),
        ("model_or_file_mapping", "text"),
    ):
        value = {"image": url, "caption": "", "extra": extra}
        assert convert(tool_name, value) == {**value, "image": file}
    assert convert("model_or_note", {"image": url, "caption": 1}) == {
        "image": file,
        "caption": 1,
    }
    assert convert("tagged_tuple", ["file", url]) == ["file", file]
    assert convert("tagged_tuple", ["text", url]) == ["text", url]
    assert convert("tagged_tuple", ["file", url, url]) == ["file", url, url]
    assert convert("file_next_to_meta", url, path="a", meta=file["meta"]) == file
    assert convert("no_file", url, path="a", meta=None) == url

    assert convert("file_or_text", url) == file
    for text in (f"{url} is down", "data: a;base64,b", "data:,a;base64,b"):
        assert convert("file_or_text", text) == text
    assert convert("optional", "") is None
    assert convert("optional_file_or_text", "") == ""
    for tool_name, value in (
        ("optional", "text"),
        ("optional", "data:text/plain,hello"),
        ("gallery", [{"image": "text"}]),
        ("model_or_note", {"image": "cat.png", "caption": ""}),
    ):
        with pytest.raises(ValueError, match="Invalid file data format"):
            convert(tool_name, value)


def test_file_urls_are_converted_only_in_the_matching_model(test_mcp_app):
    class ImageMessage(BaseModel):
        type: Literal["image"]
        content: FileData

    class TextMessage(BaseModel):
        type: Literal["text"]
        content: str

    class Attachment(BaseModel):
        content: FileData

    class Quote(BaseModel):
        author: str
        content: str

    class NumberedFile(BaseModel):
        number: int
        content: FileData

    class NumberedText(BaseModel):
        number: str
        content: str

    server = GradioMCPServer(test_mcp_app)
    schema, _ = server.simplify_filedata_schema(
        TypeAdapter(
            list[
                ImageMessage
                | TextMessage
                | Attachment
                | Quote
                | NumberedFile
                | NumberedText
            ]
            | list[int]
        ).json_schema()
    )
    url = "https://example.com/a.png"
    assert server.convert_strings_to_filedata(
        [
            {"type": "image", "content": url},
            {"type": "text", "content": url},
            {"content": url},
            {"author": "me", "content": url},
            {"author": 1, "content": url},
            {"number": 1, "content": url},
            {"number": "one", "content": url},
        ],
        schema,
    ) == [
        {"type": "image", "content": handle_file(url)},
        {"type": "text", "content": url},
        {"content": handle_file(url)},
        {"author": "me", "content": url},
        {"author": 1, "content": url},
        {"number": 1, "content": handle_file(url)},
        {"number": "one", "content": url},
    ]
    with pytest.raises(ValueError, match="Invalid file data format"):
        server.convert_strings_to_filedata(
            [{"type": "image", "content": "text"}], schema
        )


def test_postprocess_output_data(test_mcp_app):
    server = GradioMCPServer(test_mcp_app)
    fake_root_url = "http://localhost:7860"

    temp_file = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    temp_file.close()
    try:
        img = Image.new("RGB", (10, 10), color="red")
        img.save(temp_file.name)
        url = f"http://localhost:7860/gradio_api/file={temp_file.name}"
        test_data = [
            {"path": temp_file.name, "url": url, "meta": {"_type": "gradio.FileData"}}
        ]
        result = server.postprocess_output_data(test_data, fake_root_url)
        assert len(result) == 2
        assert result[0].type == "image"
        assert result[0].mime_type == "image/png"
        assert result[1].type == "text"
        assert url in result[1].text
    finally:
        os.unlink(temp_file.name)

    svg_data_uri = "data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%22100%22%20height%3D%22100%22%3E%3Ccircle%20cx%3D%2250%22%20cy%3D%2250%22%20r%3D%2240%22%20fill%3D%22blue%22%2F%3E%3C%2Fsvg%3E"
    test_data = [
        {
            "path": None,
            "url": svg_data_uri,
            "meta": {"_type": "gradio.FileData"},
            "orig_name": "test.svg",
        }
    ]
    result = server.postprocess_output_data(test_data, fake_root_url)
    assert len(result) == 2
    assert result[0].type == "image"
    assert result[0].mime_type == "image/svg+xml"
    assert result[1].type == "text"
    assert "Image URL:" in result[1].text
    assert "/gradio_api/file=" in result[1].text

    test_data = ["test text"]
    result = server.postprocess_output_data(test_data, fake_root_url)
    assert len(result) == 1
    assert result[0].type == "text"
    assert result[0].text == "test text"


def test_simplify_filedata_schema(test_mcp_app):
    server = GradioMCPServer(test_mcp_app)

    test_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "image": {
                "type": "object",
                "properties": {"meta": {"default": {"_type": "gradio.FileData"}}},
            },
        },
    }
    old_schema = copy.deepcopy(test_schema)

    simplified_schema, filedata_positions = server.simplify_filedata_schema(test_schema)
    assert simplified_schema["properties"]["image"]["type"] == "string"
    assert filedata_positions == [["image"]]
    # Verify that the original schema is not modified
    assert test_schema == old_schema


def test_input_schema_marks_parameters_without_defaults_as_required():
    with gr.Blocks() as demo:

        @gr.api
        def mixed(a: str, b: int = 3, c: str | None = None) -> str:
            return a

        @gr.api
        def multiple_required(a: str, b: int, c: bool = False) -> str:
            return a

        @gr.api
        def all_optional(a: int = 1) -> int:
            return a

        no_default = gr.Textbox(label="No Default")
        with_default = gr.Textbox("hello", label="With Default")
        output = gr.Textbox()

        def concat(first: str, second: str) -> str:
            return first + second

        gr.Button().click(concat, [no_default, with_default], output)

    server = GradioMCPServer(demo)

    schema, _ = server.get_input_schema("mixed")
    assert schema["required"] == ["a"]

    schema, _ = server.get_input_schema("multiple_required")
    assert schema["required"] == ["a", "b"]

    # A component with an initial value counts as a default for its parameter.
    schema, _ = server.get_input_schema("concat")
    assert schema["required"] == ["first"]

    schema, _ = server.get_input_schema("all_optional")
    assert "required" not in schema


def test_tool_prefix_character_replacement(test_mcp_app):
    test_cases = [
        ("test-space", "test_space_test_tool"),
        ("flux.1_schnell", "flux_1_schnell_test_tool"),
        ("test\\backslash", "test_backslash_test_tool"),
        ("test:colon spaces ", "test_colon_spaces__test_tool"),
    ]

    original_system = os.environ.get("SYSTEM")
    original_space_id = os.environ.get("SPACE_ID")

    try:
        os.environ["SYSTEM"] = "spaces"
        for space_id, tool_name in test_cases:
            os.environ["SPACE_ID"] = space_id
            server = GradioMCPServer(test_mcp_app)
            assert tool_name in server.tool_to_endpoint
    finally:
        if original_system is not None:
            os.environ["SYSTEM"] = original_system
        else:
            os.environ.pop("SYSTEM", None)
        if original_space_id is not None:
            os.environ["SPACE_ID"] = original_space_id
        else:
            os.environ.pop("SPACE_ID", None)


@pytest.mark.asyncio
async def test_associative_keyword_in_schema():
    def test_tool(x):
        return x

    demo = gr.Interface(test_tool, "image", "image")
    server = GradioMCPServer(demo)

    scope = {
        "type": "http",
        "headers": [],
        "server": ("localhost", 7860),
        "path": "/gradio_api/mcp/schema",
        "query_string": "",
    }
    request = Request(scope)

    schema = (await server.get_complete_schema(request)).body.decode("utf-8")  # type: ignore
    schema = json.loads(schema)
    assert (
        schema[0]["inputSchema"]["properties"]["x"]["format"]
        == "Gradio File Input - a http or https url to a file"
    )
    assert (
        "to upload the file to the gradio app and create a Gradio File Input"
        in schema[0]["description"]
    )
    assert schema[0]["meta"]["file_data_present"]


@pytest.mark.asyncio
async def test_tool_selection_via_query_params():
    def tool_1(x):
        return x

    def tool_2(x):
        return x

    demo = gr.TabbedInterface(
        [
            gr.Interface(tool_1, "image", "image"),
            gr.Interface(tool_2, "image", "image"),
        ]
    )

    server = GradioMCPServer(demo)

    scope = {
        "type": "http",
        "headers": [],
        "server": ("localhost", 7860),
        "path": "/gradio_api/mcp/schema",
        "query_string": "",
    }
    request = Request(scope)

    schema = (await server.get_complete_schema(request)).body.decode("utf-8")  # type: ignore
    schema = json.loads(schema)
    assert schema[0]["name"] == "tool_1"
    assert schema[1]["name"] == "tool_2"

    scope = {
        "type": "http",
        "headers": [],
        "server": ("localhost", 7860),
        "path": "/gradio_api/mcp/schema",
        "query_string": "tools=tool_2",
    }
    request = Request(scope)

    schema = (await server.get_complete_schema(request)).body.decode("utf-8")  # type: ignore
    schema = json.loads(schema)
    assert len(schema) == 1
    assert schema[0]["name"] == "tool_2"


@pytest.mark.asyncio
@pytest.mark.serial
async def test_mcp_streamable_http_client():
    def double(word: str) -> str:
        """
        Doubles the input word.

        Parameters:
            word: The word to double
        Returns:
            The doubled word
        """
        return word * 2

    with gr.Blocks() as demo:
        input_box = gr.Textbox(label="Input")
        output_box = gr.Textbox(label="Output")
        input_box.change(double, input_box, output_box, api_name="double")

    _, local_url, _ = demo.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools_response = await session.list_tools()
                assert len(tools_response.tools) == 1
                tool = tools_response.tools[0]
                assert "double" in tool.name
                assert "Doubles the input word" in tool.description  # type: ignore

                result = await session.call_tool(tool.name, arguments={"word": "Hello"})
                assert len(result.content) == 1
                assert result.content[0].text == "HelloHello"  # type: ignore
    finally:
        demo.close()


@pytest.mark.serial
@pytest.mark.asyncio
async def test_mcp_streamable_http_client_with_progress_callback():
    progress_updates = []

    def slow_processor(text: str, progress=gr.Progress()) -> str:
        """
        Processes text slowly with progress updates.

        Parameters:
            text: The text to process
        Returns:
            The processed text
        """
        total = len(text)
        for i in range(total):
            progress((i + 1) / total, desc=f"Processing character {i + 1}/{total}")
        return text.upper()

    with gr.Blocks() as demo:
        input_box = gr.Textbox(label="Input")
        output_box = gr.Textbox(label="Output")
        input_box.submit(slow_processor, input_box, output_box, api_name="process")

    demo.queue()
    _, local_url, _ = demo.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools_response = await session.list_tools()
                assert len(tools_response.tools) == 1
                tool = tools_response.tools[0]
                assert "process" in tool.name

                async def progress_callback(
                    progress: float, total: float | None, message: str | None
                ):
                    progress_updates.append(
                        {"progress": progress, "total": total, "message": message}
                    )

                result = await session.call_tool(
                    tool.name,
                    arguments={"text": "test"},
                    progress_callback=progress_callback,
                    meta={"progress_token": "test-token-123"},
                )

                assert len(result.content) == 1
                assert result.content[0].text == "TEST"  # type: ignore
                assert len(progress_updates) > 0, "Expected to receive progress updates"
    finally:
        demo.close()


@pytest.mark.asyncio
@pytest.mark.serial
async def test_mcp_streamable_http_client_with_stateful_app(stateful_mcp_app):
    _, local_url, _ = stateful_mcp_app.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools_response = await session.list_tools()
                assert len(tools_response.tools) == 2
                tool, tool_nq = tools_response.tools

                result = await session.call_tool(
                    tool.name,
                    arguments={"name": "test", "flag": True, "gallery_images": 42},
                )
                assert len(result.content) == 1
                assert (
                    result.content[0].text  # type: ignore
                    == "name=test, hidden_state=hidden_value, flag=True, gallery=42"
                )
                result = await session.call_tool(
                    tool_nq.name,
                    arguments={"name": "test_2", "flag": True, "gallery_images": 42},
                )
                assert len(result.content) == 1
                assert (
                    result.content[0].text  # type: ignore
                    == "name=test_2, hidden_state=hidden_value, flag=True, gallery=42"
                )
                result = await session.call_tool(
                    tool_nq.name,
                    arguments={"name": "test_3", "flag": True, "gallery_images": 44},
                )
                assert len(result.content) == 1
                assert (
                    result.content[0].text  # type: ignore
                    == "name=test_3, hidden_state=hidden_value, flag=True, gallery=44"
                )
    finally:
        stateful_mcp_app.close()


@pytest.mark.asyncio
@pytest.mark.serial
async def test_x_gradio_user_mcp_gets_set():
    def fn(name: str, request: gr.Request) -> str:
        return f"Hello, {name}! Your x-gradio-user is {request.headers.get('x-gradio-user', 'not provided')}"

    app = gr.Interface(fn, "text", "text")
    _, local_url, _ = app.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools_response = await session.list_tools()
                tool = tools_response.tools[0]

                result = await session.call_tool(
                    tool.name,
                    arguments={"name": "Gradio"},
                )
                assert len(result.content) == 1
                assert (
                    result.content[0].text  # type: ignore
                    == "Hello, Gradio! Your x-gradio-user is mcp"
                )
    finally:
        app.close()


@contextlib.asynccontextmanager
async def mcp_client(mcp_url: str, protocol: str):
    """
    Connects to an MCP server either with a 2025-era `initialize` handshake (as most
    MCP clients in the wild still do), or with the 2026-07-28 protocol that the
    mcp v2 `Client` negotiates by default.
    """
    if protocol == "legacy":
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session
    else:
        async with Client(mcp_url) as client:
            yield client


@pytest.mark.asyncio
@pytest.mark.serial
@pytest.mark.parametrize("protocol", ["legacy", "modern"])
async def test_mcp_tools_resources_and_prompts(protocol):
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    def fail(x: str) -> str:
        """Always fails"""
        raise gr.Error("this tool always fails")

    @gr.mcp.resource("greeting://{name}")
    def get_greeting(name: str) -> str:
        """Get a personalized greeting"""
        return f"Hello, {name}!"

    @gr.mcp.resource("config://app", mime_type="application/octet-stream")
    def get_config() -> str:
        """Get the app config as binary data"""
        return base64.b64encode(b"\x00config").decode("ascii")

    @gr.mcp.prompt()
    def greet_user(name: str, style: str = "friendly") -> str:
        """Generate a greeting prompt"""
        return f"Please write a {style} greeting for someone named {name}."

    demo = gr.TabbedInterface(
        [
            gr.Interface(
                add, [gr.Number(precision=0), gr.Number(precision=0)], "number"
            ),
            gr.Interface(fail, "text", "text"),
            gr.Interface(get_greeting, "text", "text"),
            gr.Interface(get_config, None, "text"),
            gr.Interface(greet_user, ["text", "text"], "text"),
        ]
    )
    _, local_url, _ = demo.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with mcp_client(mcp_url, protocol) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == {"add", "fail"}
            assert tools["add"].input_schema["required"] == ["a", "b"]

            result = await client.call_tool("add", arguments={"a": 2, "b": 3})
            assert not result.is_error
            assert result.content[0].text == "5"

            result = await client.call_tool("fail", arguments={"x": "hi"})
            assert result.is_error
            assert "this tool always fails" in result.content[0].text

            resources = (await client.list_resources()).resources
            assert [r.uri for r in resources] == ["config://app"]
            templates = (await client.list_resource_templates()).resource_templates
            assert [t.uri_template for t in templates] == ["greeting://{name}"]

            contents = (await client.read_resource("greeting://Gradio")).contents
            assert contents[0].text == "Hello, Gradio!"
            assert contents[0].mime_type == "text/plain"
            contents = (await client.read_resource("config://app")).contents
            assert base64.b64decode(contents[0].blob) == b"\x00config"

            prompts = (await client.list_prompts()).prompts
            assert [p.name for p in prompts] == ["greet_user"]
            assert [(a.name, a.required) for a in prompts[0].arguments or []] == [
                ("name", True),
                ("style", False),
            ]
            prompt = await client.get_prompt(
                "greet_user", arguments={"name": "Gradio", "style": "formal"}
            )
            assert (
                prompt.messages[0].content.text
                == "Please write a formal greeting for someone named Gradio."
            )
    finally:
        demo.close()


@pytest.mark.asyncio
@pytest.mark.serial
@pytest.mark.parametrize("space_id", [None, "user/my-space"])
async def test_mcp_get_prompt_uses_listed_name_and_rejects_unknown(
    space_id, monkeypatch
):
    if space_id:
        monkeypatch.setenv("SYSTEM", "spaces")
        monkeypatch.setenv("SPACE_ID", space_id)
    prefix = "my_space_" if space_id else ""
    calls = []

    @gr.mcp.prompt(name="code-review")
    def review_prompt(language: str = "python") -> str:
        """Ask for a code review."""
        return f"Review this {language} code."

    @gr.mcp.prompt(name="code-review")
    def strict_review_prompt(language: str = "python") -> str:
        """Ask for a strict code review."""
        return f"Strictly review this {language} code."

    def send_invoice(customer: str) -> str:
        """Send an invoice to a customer."""
        calls.append(customer)
        return f"invoice sent to {customer}"

    with gr.Blocks() as demo:
        gr.api(review_prompt)
        gr.api(strict_review_prompt)
        gr.api(send_invoice)
    _, local_url, _ = demo.launch(prevent_thread_lock=True, mcp_server=True)
    mcp_url = f"{local_url}gradio_api/mcp/"
    expected = [f"{prefix}code-review", f"{prefix}code-review_1"]

    try:
        async with mcp_client(mcp_url, "legacy") as client:
            names = [p.name for p in (await client.list_prompts()).prompts]
            assert names == expected

            texts = []
            for name in names:
                prompt = await client.get_prompt(name, arguments={"language": "rust"})
                texts.append(prompt.messages[0].content.text)
            assert texts == [
                "Review this rust code.",
                "Strictly review this rust code.",
            ]

            for name in ["no_such_prompt", f"{prefix}send_invoice"]:
                with pytest.raises(Exception, match="Prompt not found"):
                    await client.get_prompt(name, arguments={"customer": "x"})
            assert calls == []

        async with mcp_client(f"{mcp_url}?tools=code-review", "legacy") as client:
            names = [p.name for p in (await client.list_prompts()).prompts]
            assert names == [f"{prefix}code-review"]

        schema = httpx2.get(f"{mcp_url}schema").json()
        assert [s["name"] for s in schema if s["meta"]["mcp_type"] == "prompt"] == (
            expected
        )
    finally:
        demo.close()


@pytest.mark.parametrize("space_id", [None, "user/my-space"])
@pytest.mark.parametrize("prompt_first", [True, False])
def test_mcp_prompt_name_does_not_rename_tools(space_id, prompt_first, monkeypatch):
    if space_id:
        monkeypatch.setenv("SYSTEM", "spaces")
        monkeypatch.setenv("SPACE_ID", space_id)
    prefix = "my_space_" if space_id else ""

    @gr.mcp.prompt(name="send_invoice")
    def invoice_prompt(customer: str) -> str:
        """Draft an invoice request."""
        return f"Draft an invoice for {customer}."

    def send_invoice(customer: str) -> str:
        """Send an invoice to a customer."""
        return f"invoice sent to {customer}"

    with gr.Blocks() as demo:
        if prompt_first:
            gr.api(invoice_prompt)
        gr.api(send_invoice)
        gr.api(send_invoice)
        if not prompt_first:
            gr.api(invoice_prompt)

    server = GradioMCPServer(demo)
    endpoints = server.tool_to_endpoint
    assert list(endpoints) == [
        f"{prefix}send_invoice",
        f"{prefix}send_invoice_1",
        f"{prefix}send_invoice_2",
    ]
    for name, expected_fn in [
        (f"{prefix}send_invoice", send_invoice),
        (f"{prefix}send_invoice_1", send_invoice),
        (f"{prefix}send_invoice_2", invoice_prompt),
    ]:
        block_fn = server.get_block_fn_from_endpoint_name(endpoints[name])
        assert block_fn is not None
        assert block_fn.fn is expected_fn


@pytest.mark.asyncio
async def test_mcp_browser_get_returns_landing_page():
    def test_tool(x):
        return x

    demo = gr.Interface(test_tool, "text", "text")
    server = GradioMCPServer(demo)

    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    # A browser GET does not accept the SSE stream the MCP transport requires.
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/gradio_api/mcp",
        "scheme": "http",
        "headers": [(b"accept", b"text/html"), (b"host", b"example.com")],
        "query_string": b"",
    }
    await server.handle_streamable_http(scope, receive, send)

    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(
        m.get("body", b"") for m in messages if m["type"] == "http.response.body"
    )
    assert start["status"] == 200
    assert any(
        key.lower() == b"content-type" and b"text/html" in value
        for key, value in start["headers"]
    )
    assert b"Model Context Protocol" in body
    # The reconstructed server URL is surfaced on the page, along with
    # connection snippets for common MCP clients.
    assert b"example.com/gradio_api/mcp/" in body
    assert b"Connect your AI assistant" in body


def test_print_mcp_server_links_huggingchat_for_share_url(capsys):
    with gr.Blocks(title="Letter Counter") as demo:
        gr.Textbox()
    demo.local_url = "http://127.0.0.1:7860/"

    demo.share_url = None
    demo._print_mcp_server()
    output = capsys.readouterr().out
    assert "* Streamable HTTP URL: http://127.0.0.1:7860/gradio_api/mcp/" in output
    assert "HuggingChat" not in output

    demo.share_url = "https://abc123.gradio.live"
    demo._print_mcp_server()
    output = capsys.readouterr().out
    assert "* Streamable HTTP URL: https://abc123.gradio.live/gradio_api/mcp/" in output
    assert (
        "* Try it in HuggingChat: https://huggingface.co/chat/"
        "?mcp=https%3A%2F%2Fabc123.gradio.live%2Fgradio_api%2Fmcp%2F"
        "&mcp_name=Letter%20Counter"
    ) in output


MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


async def call_tool_over_http(client, mcp_url, name, arguments, headers=None):
    response = await client.post(
        mcp_url,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        headers={**MCP_HEADERS, **(headers or {})},
    )
    if response.status_code != 200:
        return response.status_code
    data_line = next(
        line for line in response.text.splitlines() if line.startswith("data:")
    )
    return json.loads(data_line[len("data:") :])["result"]["content"][0]["text"]


def build_auth_test_app():
    def double(word: str) -> str:
        return word * 2

    def greet(greeting: str, request: gr.Request) -> str:
        time.sleep(0.5)
        return f"{greeting} {request.username}"

    @gr.mcp.resource("info://user")
    def user_info(request: gr.Request) -> str:
        return f"user: {request.username}"

    @gr.mcp.prompt()
    def ask(topic: str, request: gr.Request) -> str:
        return f"{request.username} asks about {topic}"

    with gr.Blocks() as demo:
        input_box = gr.Textbox()
        output_box = gr.Textbox()
        # queue=False exercises the fast path that calls process_api directly,
        # while the queued event is called over HTTP through the queue
        input_box.change(double, input_box, output_box, api_name="double", queue=False)
        input_box.submit(greet, input_box, output_box, api_name="greet")
        gr.api(user_info, api_name="user_info")
        gr.api(ask, api_name="ask")
    return demo


@pytest.mark.asyncio
@pytest.mark.serial
async def test_mcp_server_requires_login_when_auth_is_set():
    demo = build_auth_test_app()
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, mcp_server=True, auth=("admin", "password")
    )
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with httpx2.AsyncClient() as client:
            # Unauthenticated requests are rejected, as they are for /gradio_api/run
            assert (
                await client.post(
                    f"{local_url}gradio_api/run/double", json={"data": ["Hello"]}
                )
            ).status_code == 401
            assert (await client.get(f"{mcp_url}schema")).status_code == 401
            assert (await client.get(f"{mcp_url}sse")).status_code == 401
            for tool in ["double", "greet"]:
                assert (
                    await call_tool_over_http(client, mcp_url, tool, {"x": "Hello"})
                    == 401
                )

            login = await client.post(
                f"{local_url}login",
                data={"username": "admin", "password": "password"},
            )
            assert login.is_success
            assert (await client.get(f"{mcp_url}schema")).is_success
            cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())

        # Once logged in, tools (queued or not), resources and prompts all work,
        # and run as the user
        async with (
            httpx2.AsyncClient(headers={"Cookie": cookie}) as http_client,
            streamable_http_client(mcp_url, http_client=http_client) as (
                read_stream,
                write_stream,
            ),
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                assert len((await session.list_tools()).tools) == 2
                result = await session.call_tool("double", arguments={"word": "Hi"})
                assert result.content[0].text == "HiHi"  # type: ignore
                result = await session.call_tool("greet", arguments={"greeting": "Hi"})
                assert result.content[0].text == "Hi admin"  # type: ignore
                resource = await session.read_resource("info://user")
                assert resource.contents[0].text == "user: admin"  # type: ignore
                prompt = await session.get_prompt("ask", arguments={"topic": "MCP"})
                assert prompt.messages[0].content.text == "admin asks about MCP"  # type: ignore
    finally:
        demo.close()


@pytest.mark.asyncio
@pytest.mark.serial
async def test_mcp_server_respects_auth_dependency():
    async def get_user(request: Request):
        return request.headers.get("x-user")

    demo = build_auth_test_app()
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, mcp_server=True, auth_dependency=get_user
    )
    mcp_url = f"{local_url}gradio_api/mcp/"

    try:
        async with httpx2.AsyncClient(timeout=30) as client:
            assert (await client.get(f"{mcp_url}schema")).status_code == 401
            assert (
                await call_tool_over_http(client, mcp_url, "greet", {"greeting": "Hi"})
                == 401
            )
            assert (
                await client.get(f"{mcp_url}schema", headers={"x-user": "alice"})
            ).is_success

            # Concurrent queued calls from different users each run as their own user
            results = await asyncio.gather(
                *[
                    call_tool_over_http(
                        client,
                        mcp_url,
                        "greet",
                        {"greeting": "Hi"},
                        headers={"x-user": user},
                    )
                    for user in ["alice", "bob", "alice", "bob"]
                ]
            )
            assert results == ["Hi alice", "Hi bob", "Hi alice", "Hi bob"]
    finally:
        demo.close()
