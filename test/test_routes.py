"""Contains tests for networking.py and app.py"""

import asyncio
import functools
import inspect
import io
import json
import math
import os
import pickle
import sys
import tempfile
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path, PurePosixPath
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlparse

import gradio_client as grc
import gradio_client.utils as client_utils
import httpx
import numpy as np
import pandas as pd
import pytest
import requests
import starlette.routing
from authlib.integrations.base_client.errors import MismatchingStateError
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

import gradio as gr
from gradio import (
    Blocks,
    Button,
    Image,
    Interface,
    Number,
    Textbox,
    close_all,
    oauth,
    route_utils,
    routes,
)
from gradio.audio_stream_encoder import parse_adts_frames
from gradio.data_classes import PredictBodyInternal
from gradio.oauth import _generate_redirect_uri, _redirect_to_target
from gradio.route_utils import (
    API_PREFIX,
    FnIndexInferError,
    MediaStream,
    _delete_state_handler,
    _lifespan_handler,
    compare_passwords_securely,
    create_lifespan_handler,
    get_api_call_path,
    get_request_origin,
    get_root_url,
    slugify,
    starts_with_protocol,
)


async def drive_aborted_run(app, fn, chunks=2):
    """Drive a generator that raises on its second chunk through the route."""
    for _ in range(chunks):
        await route_utils.call_process_api(
            app=app,
            body=PredictBodyInternal(
                data=[], session_hash="s", event_id="e1", request=None
            ),
            gr_request=gr.Request(),
            fn=fn,
            root_path="",
        )


@pytest.fixture()
def test_client():
    io = Interface(lambda x: x + x, "text", "text", api_name="predict")
    app, _, _ = io.launch(prevent_thread_lock=True)
    test_client = TestClient(app)
    yield test_client
    io.close()
    close_all()


class TestRoutes:
    def test_get_main_route(self, test_client):
        response = test_client.get("/")
        assert response.status_code == 200

    def test_get_run_history_route(self, test_client):
        response = test_client.get(f"{API_PREFIX}/runs")
        assert response.status_code == 200
        assert "<gradio-app" in response.text
        assert '<base href="../"' in response.text
        assert '"root":"http://testserver"' in response.text

    def test_run_history_route_disabled(self):
        io = Interface(lambda x: x + x, "text", "text", api_name="predict")
        app, _, _ = io.launch(prevent_thread_lock=True, run_history=False)
        try:
            assert io.config["run_history"] is False
            assert "runs" not in io.config["footer_links"]
            assert TestClient(app).get(f"{API_PREFIX}/runs").status_code == 404
        finally:
            io.close()

    def test_static_files_served_safely(self, test_client):
        # Make sure things outside the static folder are not accessible
        response = test_client.get(r"/static/..%2findex.html")
        assert response.status_code == 403
        response = test_client.get(r"/static/..%2f..%2fapi_docs.html")
        assert response.status_code == 403

    def test_get_config_route(self, test_client):
        response = test_client.get("/config/")
        assert response.status_code == 200

    def test_multipage_config_and_info_can_be_scoped_to_page(self, gradio_temp_dir):
        with Blocks() as demo:
            home_input = Textbox()
            home_output = Textbox()
            home_input.change(
                lambda value: value,
                home_input,
                home_output,
                api_name="home_endpoint",
            )
        with demo.route("Details", path="details"):
            details_input = Textbox()
            details_output = Textbox()
            details_input.change(
                lambda value: value,
                details_input,
                details_output,
                api_name="details_endpoint",
            )

        app, _, _ = demo.launch(prevent_thread_lock=True)
        try:
            client = TestClient(app)
            full_config = client.get("/config").json()
            page_config = client.get("/config?page=details").json()

            assert page_config["current_page"] == "details"
            assert page_config["pages"] == full_config["pages"]
            assert {component["id"] for component in page_config["components"]} == set(
                page_config["page"]["details"]["components"]
            )
            assert {
                dependency["id"] for dependency in page_config["dependencies"]
            } == set(page_config["page"]["details"]["dependencies"])
            assert len(page_config["components"]) < len(full_config["components"])
            assert len(page_config["dependencies"]) < len(full_config["dependencies"])

            page_info = client.get(f"{API_PREFIX}/info?page=details").json()
            assert set(page_info["named_endpoints"]) == {"/details_endpoint"}

            home_config = client.get("/config?page=").json()
            assert home_config["current_page"] == ""
            assert {component["id"] for component in home_config["components"]} == set(
                home_config["page"][""]["components"]
            )
            home_info = client.get(f"{API_PREFIX}/info?page=").json()
            assert set(home_info["named_endpoints"]) == {"/home_endpoint"}

            # Page-scoped requests leave the full API-info cache empty. The cURL
            # endpoint must initialize it lazily instead of returning a 500.
            assert app.api_info is None
            curl_response = client.post(
                f"{API_PREFIX}/call/v2/home_endpoint", json={"value": "hello"}
            )
            assert curl_response.status_code == 200
            assert app.api_info is not None
            cached_info = client.get(f"{API_PREFIX}/info").json()
            python_snippet = cached_info["named_endpoints"]["/home_endpoint"][
                "code_snippets"
            ]["python"]
            assert 'Client("http://testserver")' in python_snippet

            deep_link_dir = gradio_temp_dir / "deep_links" / "multipage"
            deep_link_dir.mkdir(parents=True)
            (deep_link_dir / "state.json").write_text(
                json.dumps(full_config["components"])
            )
            legacy_deep_link_config = client.get("/config?deep_link=multipage").json()
            assert {
                component["id"] for component in legacy_deep_link_config["components"]
            } == {component["id"] for component in full_config["components"]}
            assert details_input._id in {
                component["id"] for component in legacy_deep_link_config["components"]
            }

            home_deep_link_config = client.get(
                "/config?deep_link=multipage&page="
            ).json()
            assert {
                component["id"] for component in home_deep_link_config["components"]
            } == set(home_deep_link_config["page"][""]["components"])
        finally:
            demo.close()

    def test_deep_link_is_read_with_an_os_independent_path(self, gradio_temp_dir):
        with Blocks() as demo:
            textbox = Textbox()
            textbox.change(lambda value: value, textbox, textbox)

        app, _, _ = demo.launch(prevent_thread_lock=True)
        try:
            client = TestClient(app)
            full_config = client.get("/config").json()

            deep_link_dir = gradio_temp_dir / "deep_links" / "saved"
            deep_link_dir.mkdir(parents=True)
            (deep_link_dir / "state.json").write_text(
                json.dumps(full_config["components"])
            )

            # `safe_join` rejects the OS separator, so the deep link must be
            # looked up with a POSIX-style path on every platform.
            response = client.get("/config?deep_link=saved")
            assert response.status_code == 200
            config = response.json()
            assert config["deep_link_state"] == "valid"
            assert {component["id"] for component in config["components"]} == {
                component["id"] for component in full_config["components"]
            }
        finally:
            demo.close()

    @pytest.mark.parametrize(
        "deep_link",
        [
            "does-not-exist",
            "../escaping",
            "nested/../../escaping",
            "deep_links/../../escaping",
        ],
    )
    def test_unusable_deep_link_falls_back_to_the_default_config(self, deep_link):
        with Blocks() as demo:
            textbox = Textbox()
            textbox.change(lambda value: value, textbox, textbox)

        app, _, _ = demo.launch(prevent_thread_lock=True)
        try:
            client = TestClient(app)
            full_config = client.get("/config").json()

            response = client.get("/config", params={"deep_link": deep_link})
            # The frontend shows a toast, so the request itself must succeed.
            assert response.status_code == 200
            config = response.json()
            assert config["deep_link_state"] == "invalid"
            assert {component["id"] for component in config["components"]} == {
                component["id"] for component in full_config["components"]
            }
        finally:
            demo.close()

    def test_an_uploaded_state_json_cannot_be_loaded_as_a_deep_link(self):
        """The upload route stores a file at `<upload dir>/<hash>/<name>` and
        hands the hash back, so anyone can place a `state.json` next to
        `deep_links/` and know where it landed. Reaching it would turn uploaded
        json into component config, which is executable: an `html` component's
        `js_on_load` is run through `new Function`."""
        with Blocks() as demo:
            textbox = Textbox()
            textbox.change(lambda value: value, textbox, textbox)

        app, _, _ = demo.launch(prevent_thread_lock=True)
        try:
            client = TestClient(app)
            full_config = client.get("/config").json()

            payload = [
                {
                    "id": 1,
                    "type": "html",
                    "props": {
                        "value": "<b>hi</b>",
                        "js_on_load": "window.__pwned = true",
                        "visible": True,
                    },
                    "skip_api": True,
                    "component_class_id": "x",
                    "key": None,
                }
            ]
            upload = client.post(
                "/gradio_api/upload",
                files={
                    "files": (
                        "state.json",
                        io.BytesIO(json.dumps(payload).encode()),
                        "application/json",
                    )
                },
            )
            assert upload.status_code == 200
            upload_dir = PurePosixPath(upload.json()[0]).parent.name

            response = client.get("/config", params={"deep_link": f"../{upload_dir}"})
            assert response.status_code == 200
            config = response.json()
            assert config["deep_link_state"] == "invalid"
            assert "__pwned" not in json.dumps(config["components"])
            assert {component["id"] for component in config["components"]} == {
                component["id"] for component in full_config["components"]
            }
        finally:
            demo.close()

    def test_unusable_deep_link_does_not_mutate_the_live_config(self):
        """`/config` must never hand out the live `blocks.config` components:
        `update_root_in_config` rewrites file urls in place, so aliasing them
        would bake one request's root url into every later response."""
        with Blocks() as demo:
            Image(value=str(Path(__file__).parent / "test_files" / "bus.png"))

        app, _, _ = demo.launch(prevent_thread_lock=True)
        try:
            client = TestClient(app)

            def file_urls(config):
                return [
                    component["props"]["value"]["url"]
                    for component in config["components"]
                    if isinstance(component.get("props", {}).get("value"), dict)
                    and "url" in component["props"]["value"]
                ]

            before = file_urls(demo.config)
            assert before and all(not url.startswith("http") for url in before)

            response = client.get(
                "/config",
                params={"deep_link": "does-not-exist"},
                headers={"host": "attacker.example"},
            )
            assert response.json()["deep_link_state"] == "invalid"
            assert file_urls(demo.config) == before

            # A later, unrelated request must still get its own root url.
            other = client.get("/config", headers={"host": "victim.example"}).json()
            assert all(
                url.startswith("http://victim.example") for url in file_urls(other)
            )
        finally:
            demo.close()

    def test_deep_link_creation_requires_authentication(self):
        with Blocks() as demo:
            textbox = Textbox()
            textbox.change(lambda value: value, textbox, textbox)

        app, _, _ = demo.launch(
            prevent_thread_lock=True, auth=("user", "pass"), quiet=True
        )
        try:
            client = TestClient(app)
            response = client.get("/gradio_api/deep_link?session_hash=whatever")
            assert response.status_code == 401
        finally:
            demo.close()

    @pytest.mark.parametrize("first_request", ["call", "openapi"])
    def test_api_info_cache_uses_app_root(self, first_request):
        with Blocks() as demo:
            text = Textbox()
            text.change(lambda value: value, text, text, api_name="echo")

        app = routes.App.create_app(demo)
        client = TestClient(app)
        if first_request == "call":
            response = client.post(
                f"{API_PREFIX}/call/v2/echo", json={"value": "hello"}
            )
        else:
            response = client.get(f"{API_PREFIX}/openapi.json")
        assert response.status_code == 200

        info = client.get(f"{API_PREFIX}/info").json()
        snippets = info["named_endpoints"]["/echo"]["code_snippets"]
        assert 'Client("http://testserver")' in snippets["python"]
        assert 'Client.connect("http://testserver")' in snippets["javascript"]
        assert (
            f"curl -X POST http://testserver{API_PREFIX}/call/v2/echo"
            in snippets["bash"]
        )

    def test_page_api_info_is_cached(self):
        with Blocks() as demo:
            Textbox()
        with demo.route("Details", path="details"):
            text = Textbox()
            text.change(lambda value: value, text, text, api_name="echo")

        app = routes.App.create_app(demo)
        client = TestClient(app)
        with patch.object(demo, "get_api_info", wraps=demo.get_api_info) as get_info:
            first = client.get(f"{API_PREFIX}/info?page=details")
            second = client.get(f"{API_PREFIX}/info?page=details")

        assert first.status_code == second.status_code == 200
        assert get_info.call_count == 1

    def test_api_info_has_instructions_on_spaces(self, monkeypatch):
        monkeypatch.setenv("SYSTEM", "spaces")
        monkeypatch.setenv("SPACE_ID", "owner/space")
        with Blocks() as demo:
            text = Textbox()
            text.change(lambda value: value, text, text, api_name="echo")

        client = TestClient(routes.App.create_app(demo))
        info = client.get(f"{API_PREFIX}/info").json()

        assert "/echo" in info["named_endpoints"]
        assert "X-HF-Authorization" in info["instructions"]

    def test_page_api_info_supports_legacy_blocks_override(self):
        class CustomBlocks(Blocks):
            # This intentionally models an override written against the public
            # signature from before the page argument was added.
            def get_api_info(  # ty: ignore[invalid-method-override]
                self, all_endpoints=False
            ):
                info = super().get_api_info(all_endpoints=all_endpoints)
                for endpoint in info["named_endpoints"].values():
                    endpoint["description"] = "custom description"
                return info

        with CustomBlocks() as demo:
            home = Textbox()
            home.change(lambda value: value, home, home, api_name="home")
        with demo.route("Details", path="details"):
            details = Textbox()
            details.change(lambda value: value, details, details, api_name="details")

        response = TestClient(routes.App.create_app(demo)).get(
            f"{API_PREFIX}/info?page=details"
        )

        assert response.status_code == 200
        assert set(response.json()["named_endpoints"]) == {"/details"}
        assert (
            response.json()["named_endpoints"]["/details"]["description"]
            == "custom description"
        )

    def test_audio_stream_playlist_uses_stable_target_duration(self):
        with Blocks() as demo:
            audio = gr.Audio()
        app = routes.App.create_app(demo)
        stream = MediaStream()
        asyncio.run(
            stream.add_segment(
                {"data": b"first", "duration": 1.25, "extension": ".aac"}
            )
        )
        asyncio.run(
            stream.add_segment(
                {"data": b"second", "duration": 0.5, "extension": ".aac"}
            )
        )
        demo.pending_streams["session"]["0"] = {audio._id: stream}

        response = TestClient(app).get(
            f"{API_PREFIX}/stream/session/0/{audio._id}/playlist.m3u8"
        )

        assert response.status_code == 200
        assert "#EXT-X-TARGETDURATION:2" in response.text
        assert "#EXTINF:1.250000," in response.text
        assert "#EXT-X-DISCONTINUITY" not in response.text
        assert response.headers["cache-control"] == "no-store"

    def test_video_stream_playlist_is_continuous(self):
        """The segments share one timeline, so nothing tells the player to reset.

        The tag used to be written after every `.ts` because each segment was
        muxed on its own and started at the muxer's zero. It would now throw
        away the continuity the stream's single audio encoder gives it.
        """
        with Blocks() as demo:
            video = gr.Video()
        app = routes.App.create_app(demo)
        stream = MediaStream()
        for index in range(2):
            asyncio.run(
                stream.add_segment(
                    {"data": bytes([index]), "duration": 0.5, "extension": ".ts"}
                )
            )
        demo.pending_streams["session"]["0"] = {video._id: stream}

        response = TestClient(app).get(
            f"{API_PREFIX}/stream/session/0/{video._id}/playlist.m3u8"
        )

        assert response.status_code == 200
        assert "#EXT-X-DISCONTINUITY" not in response.text

    def test_stream_playlist_starts_at_the_first_chunk(self):
        """A viewer wants the stream from its start, not from wherever it got to.

        The playlist carries no ENDLIST until the run finishes, which players
        read as live and open near the newest segment, skipping however far the
        generator had run ahead. The `=` is load bearing: `TIME-OFFSET:0` parses
        to nothing, the attribute list wanting `KEY=VALUE`, and the tag is then
        accepted and ignored.
        """
        with Blocks() as demo:
            video = gr.Video()
        app = routes.App.create_app(demo)
        stream = MediaStream()
        asyncio.run(
            stream.add_segment({"data": b"0", "duration": 1.0, "extension": ".ts"})
        )
        demo.pending_streams["session"]["0"] = {video._id: stream}

        response = TestClient(app).get(
            f"{API_PREFIX}/stream/session/0/{video._id}/playlist.m3u8"
        )

        assert response.status_code == 200
        assert "#EXT-X-START:TIME-OFFSET=0" in response.text

    def test_audio_stream_playlist_propagates_space_signature(self):
        with Blocks() as demo:
            audio = gr.Audio()
        app = routes.App.create_app(demo)
        stream = MediaStream()
        asyncio.run(
            stream.add_segment(
                {"data": b"first", "duration": 1.25, "extension": ".aac"}
            )
        )
        demo.pending_streams["session"]["0"] = {audio._id: stream}

        response = TestClient(app).get(
            f"{API_PREFIX}/stream/session/0/{audio._id}/playlist.m3u8",
            params={"__sign": "jwt&with=special characters"},
        )

        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        segment_line = next(
            line
            for line in response.text.splitlines()
            if line and not line.startswith("#")
        )
        assert segment_line.endswith("?__sign=jwt%26with%3Dspecial+characters")

    def test_favicon_route(self, test_client):
        response = test_client.get("/favicon.ico")
        assert response.status_code == 200

    def test_openapi_route(self, test_client):
        response = test_client.get(f"{API_PREFIX}/openapi.json")
        assert response.status_code == 200
        assert response.json()["openapi"] == "3.0.2"

    def test_upload_path(self, test_client):
        with open("test/test_files/alphabet.txt", "rb") as f:
            response = test_client.post(f"{API_PREFIX}/upload", files={"files": f})
        assert response.status_code == 200
        file = response.json()[0]
        assert "alphabet" in file
        assert file.endswith(".txt")
        with open(file, "rb") as saved_file:
            assert saved_file.read() == b"abcdefghijklmnopqrstuvwxyz"

    def test_upload_path_with_empty_sanitized_filename(self, test_client):
        response = test_client.post(
            f"{API_PREFIX}/upload",
            files={"files": ("!!!", b"content", "text/plain")},
        )

        assert response.status_code == 200
        uploaded = Path(response.json()[0])
        assert uploaded.name == "file"
        assert uploaded.read_bytes() == b"content"

    def test_custom_upload_path(self, gradio_temp_dir):
        io = Interface(lambda x: x + x, "text", "text")
        app, _, _ = io.launch(prevent_thread_lock=True)
        test_client = TestClient(app)
        with open("test/test_files/alphabet.txt", "rb") as f:
            response = test_client.post(f"{API_PREFIX}/upload", files={"files": f})
        assert response.status_code == 200
        file = response.json()[0]
        assert "alphabet" in file
        assert file.startswith(str(gradio_temp_dir))
        assert file.endswith(".txt")
        with open(file, "rb") as saved_file:
            assert saved_file.read() == b"abcdefghijklmnopqrstuvwxyz"

    def test_upload_is_staged_in_custom_upload_path(self, gradio_temp_dir, monkeypatch):
        blocks = Blocks()
        blocks.max_file_size = None
        blocks.upload_file_set = set()
        blocks.share = False
        app = routes.App.create_app(blocks)
        test_client = TestClient(app)
        original_rename = os.rename
        staged_paths = []

        def record_rename(source, destination):
            source = Path(source).resolve()
            staged_paths.append(source)
            if not source.is_relative_to(gradio_temp_dir.resolve()):
                raise OSError("simulated cross-filesystem rename")
            return original_rename(source, destination)

        def reject_background_move(*_args):
            raise AssertionError("upload must be published before the response")

        monkeypatch.setattr(os, "rename", record_rename)
        monkeypatch.setattr(
            routes, "move_uploaded_files_to_cache", reject_background_move
        )
        with open("test/test_files/alphabet.txt", "rb") as file:
            response = test_client.post(f"{API_PREFIX}/upload", files={"files": file})

        assert response.status_code == 200
        assert len(staged_paths) == 1
        assert staged_paths[0].is_relative_to(gradio_temp_dir.resolve())
        assert Path(response.json()[0]).read_bytes() == b"abcdefghijklmnopqrstuvwxyz"

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="On Windows CI python_multipart raises MultipartParseError while "
        "parsing the oversized header before gradio's own size check returns a "
        "413, so the response code differs. Passes on Linux/macOS.",
    )
    def test_header_size_limit(self, test_client):
        with open("test/test_files/alphabet.txt", "rb") as f:
            long_filename = "5" * 9000
            response = test_client.post(
                f"{API_PREFIX}/upload",
                files={"files": (long_filename, f, "text/plain")},
            )
        assert response.status_code == 413

    def test_predict_route(self, test_client):
        response = test_client.post(
            f"{API_PREFIX}/api/predict/", json={"data": ["test"], "fn_index": 0}
        )
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["testtest"]

    def test_named_predict_route(self):
        with Blocks() as demo:
            i = Textbox()
            o = Textbox()
            i.change(lambda x: f"{x}1", i, o, api_name="p")
            i.change(lambda x: f"{x}2", i, o, api_name="q")

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(f"{API_PREFIX}/api/p/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test1"]

        response = client.post(f"{API_PREFIX}/api/q/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test2"]

    def test_same_named_predict_route(self):
        with Blocks() as demo:
            i = Textbox()
            o = Textbox()
            i.change(lambda x: f"{x}0", i, o, api_name="p")
            i.change(lambda x: f"{x}1", i, o, api_name="p")

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(f"{API_PREFIX}/api/p/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test0"]

        response = client.post(f"{API_PREFIX}/api/p_1/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test1"]

    def test_multiple_renamed(self):
        with Blocks() as demo:
            i = Textbox()
            o = Textbox()
            i.change(lambda x: f"{x}0", i, o, api_name="p")
            i.change(lambda x: f"{x}1", i, o, api_name="p")
            i.change(lambda x: f"{x}2", i, o, api_name="p_1")

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(f"{API_PREFIX}/api/p/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test0"]

        response = client.post(f"{API_PREFIX}/api/p_1/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test1"]

        response = client.post(f"{API_PREFIX}/api/p_1_1/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test2"]

    def test_predict_route_without_fn_index(self, test_client):
        response = test_client.post(
            f"{API_PREFIX}/api/predict/", json={"data": ["test"]}
        )
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["testtest"]

    def test_predict_route_batching(self):
        def batch_fn(x):
            results = []
            for word in x:
                results.append(f"Hello {word}")
            return (results,)

        with gr.Blocks() as demo:
            text = gr.Textbox()
            btn = gr.Button()
            btn.click(batch_fn, inputs=text, outputs=text, batch=True, api_name="pred")

        demo.queue(api_open=True)
        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(f"{API_PREFIX}/api/pred/", json={"data": ["test"]})
        output = dict(response.json())
        assert output["data"] == ["Hello test"]

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(
            f"{API_PREFIX}/api/pred/",
            json={"data": [["test", "test2"]], "batched": True},
        )
        output = dict(response.json())
        assert output["data"] == [["Hello test", "Hello test2"]]

    def test_state(self):
        def predict(input, history):
            if history is None:
                history = ""
            history += input
            return history, history

        io = Interface(
            predict, ["textbox", "state"], ["textbox", "state"], api_name="predict"
        )
        app, _, _ = io.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": ["test", None], "fn_index": 0, "session_hash": "_"},
        )
        output = dict(response.json())
        assert output["data"] == ["test", None]
        response = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": ["test", None], "fn_index": 0, "session_hash": "_"},
        )
        output = dict(response.json())
        assert output["data"] == ["testtest", None]

    def test_get_allowed_paths(self, media_data):
        allowed_file = tempfile.NamedTemporaryFile(mode="w", delete=False)
        allowed_file.write(media_data.BASE64_IMAGE)
        allowed_file.flush()

        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(prevent_thread_lock=True)
        client = TestClient(app)
        file_response = client.get(f"{API_PREFIX}/file={allowed_file.name}")
        assert file_response.status_code == 403
        io.close()

        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(
            prevent_thread_lock=True,
            allowed_paths=[os.path.dirname(allowed_file.name)],
        )
        client = TestClient(app)
        file_response = client.get(f"{API_PREFIX}/file={allowed_file.name}")
        assert file_response.status_code == 200
        assert len(file_response.text) == len(media_data.BASE64_IMAGE)
        io.close()

        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(
            prevent_thread_lock=True,
            allowed_paths=[os.path.abspath(allowed_file.name)],
        )
        client = TestClient(app)
        file_response = client.get(f"{API_PREFIX}/file={allowed_file.name}")
        assert file_response.status_code == 200
        assert len(file_response.text) == len(media_data.BASE64_IMAGE)
        io.close()

    def test_response_attachment_format(self, media_data):
        image_file = tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".png")
        image_file.write(media_data.BASE64_IMAGE)
        image_file.flush()

        html_file = tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".html")
        html_file.write("<html>Hello, world!</html>")
        html_file.flush()

        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(
            prevent_thread_lock=True,
            allowed_paths=[
                image_file.name,
                html_file.name,
            ],
        )

        html_file2 = tempfile.NamedTemporaryFile(
            mode="w", delete=False, suffix=".html", dir=app.uploaded_file_dir
        )
        html_file2.write("<html>Hello, world!</html>")
        html_file2.flush()
        html_file2_name = str(Path(app.uploaded_file_dir) / html_file2.name)

        client = TestClient(app)

        file_response = client.get(f"{API_PREFIX}/file={image_file.name}")
        assert file_response.headers["Content-Type"] == "image/png"
        assert "inline" in file_response.headers["Content-Disposition"]

        file_response = client.get(f"{API_PREFIX}/file={html_file.name}")
        assert file_response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert "inline" in file_response.headers["Content-Disposition"]

        file_response = client.get(f"{API_PREFIX}/file={html_file2_name}")
        assert file_response.headers["Content-Type"] == "application/octet-stream"
        assert "attachment" in file_response.headers["Content-Disposition"]

    def test_allowed_and_blocked_paths(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp_file:
            io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
            app, _, _ = io.launch(
                prevent_thread_lock=True,
                allowed_paths=[os.path.dirname(tmp_file.name)],
            )
            client = TestClient(app)
            file_response = client.get(f"{API_PREFIX}/file={tmp_file.name}")
            assert file_response.status_code == 200
        io.close()
        os.remove(tmp_file.name)

        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp_file:
            io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
            app, _, _ = io.launch(
                prevent_thread_lock=True,
                allowed_paths=[os.path.dirname(tmp_file.name)],
                blocked_paths=[os.path.dirname(tmp_file.name)],
            )
            client = TestClient(app)
            file_response = client.get(f"{API_PREFIX}/file={tmp_file.name}")
            assert file_response.status_code == 403
        io.close()
        os.remove(tmp_file.name)

    def test_blocked_path_case_insensitive(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_file = Path(temp_dir) / "blocked" / "test.txt"
            tmp_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_file.touch()
            io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
            app, _, _ = io.launch(
                prevent_thread_lock=True,
                allowed_paths=[temp_dir],
                blocked_paths=[str(tmp_file.parent)],
            )
            client = TestClient(app)
            file_response = client.get(
                f"{API_PREFIX}/file={str(Path(temp_dir) / 'BLOCKED' / 'test.txt')}"
            )
            assert file_response.status_code == 403
            io.close()

    def test_get_file_created_by_app(self, test_client):
        app, _, _ = gr.Interface(
            lambda s: s.name, gr.File(), gr.File(), api_name="predict"
        ).launch(prevent_thread_lock=True)
        client = TestClient(app)
        with open("test/test_files/alphabet.txt", "rb") as f:
            file_response = test_client.post(f"{API_PREFIX}/upload", files={"files": f})
        response = client.post(
            f"{API_PREFIX}/api/predict/",
            json={
                "data": [
                    {
                        "path": file_response.json()[0],
                        "size": os.path.getsize("test/test_files/alphabet.txt"),
                        "meta": {"_type": "gradio.FileData"},
                    }
                ],
                "fn_index": 0,
                "session_hash": "_",
            },
        ).json()
        created_file = response["data"][0]["path"]
        file_response = client.get(f"{API_PREFIX}/file={created_file}")
        assert file_response.is_success

        backwards_compatible_file_response = client.get(
            f"{API_PREFIX}/file/{created_file}"
        )
        assert backwards_compatible_file_response.is_success

        file_response_with_full_range = client.get(
            f"{API_PREFIX}/file={created_file}", headers={"Range": "bytes=0-"}
        )
        assert file_response_with_full_range.is_success
        assert file_response.text == file_response_with_full_range.text

        file_response_with_partial_range = client.get(
            f"{API_PREFIX}/file={created_file}", headers={"Range": "bytes=0-10"}
        )
        assert file_response_with_partial_range.is_success
        assert len(file_response_with_partial_range.text) == 11

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "content, range_header, expected",
        [
            (b"abc", "bytes=0-3", b"abc"),
            (b"abc", "bytes=0-0", b"a"),
            (b"a", "bytes=0-0", b"a"),
            (b"a", "bytes=0-3", b"a"),
            (b"a", "bytes=0-", b"a"),
        ],
    )
    async def test_file_range_end(self, tmp_path, content, range_header, expected):
        path = tmp_path / "file.txt"
        path.write_bytes(content)
        gr.set_static_paths(paths=[path])
        with gr.Blocks() as demo:
            pass
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=demo.app), base_url="http://test"
        ) as client:
            response = await asyncio.wait_for(
                client.get(
                    f"{API_PREFIX}/file={path}", headers={"Range": range_header}
                ),
                timeout=30,
            )
        assert response.status_code == 206
        assert response.headers["content-range"] == (
            f"bytes 0-{len(expected) - 1}/{len(content)}"
        )
        assert response.headers["content-length"] == str(len(expected))
        assert response.content == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "content, range_header",
        [
            (b"abc", "bytes=3-4"),
            (b"abc", "bytes=99-100"),
            (b"", "bytes=0-0"),
            (b"", "bytes=0-3"),
        ],
    )
    async def test_file_range_unsatisfiable(self, tmp_path, content, range_header):
        path = tmp_path / "file.txt"
        path.write_bytes(content)
        gr.set_static_paths(paths=[path])
        with gr.Blocks() as demo:
            pass
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=demo.app), base_url="http://test"
        ) as client:
            response = await asyncio.wait_for(
                client.get(
                    f"{API_PREFIX}/file={path}", headers={"Range": range_header}
                ),
                timeout=30,
            )
        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{len(content)}"

    def test_mount_gradio_app(self):
        app = FastAPI()

        demo = gr.Interface(
            lambda s: f"Hello from ps, {s}!", "textbox", "textbox"
        ).queue()
        demo1 = gr.Interface(
            lambda s: f"Hello from py, {s}!", "textbox", "textbox"
        ).queue()

        app = gr.mount_gradio_app(app, demo, path="/ps")
        app = gr.mount_gradio_app(app, demo1, path="/py")

        # Use context manager to trigger start up events
        with TestClient(app) as client:
            assert client.get("/ps").is_success
            assert client.get("/py").is_success

    @pytest.mark.parametrize("use_blocked_paths", [True, False])
    def test_mount_gradio_app_rejects_non_uploaded_file_inputs(
        self, tmp_path_factory, use_blocked_paths
    ):
        # Not tmp_path: the autouse gradio_temp_dir fixture makes tmp_path the
        # upload folder, which would make this file look like a user upload.
        secret = tmp_path_factory.mktemp("outside_upload_dir") / "secret.txt"
        secret.write_text("TOP SECRET")

        with gr.Blocks() as demo:
            f = gr.File()
            out = gr.Textbox()
            f.change(
                lambda x: Path(x).read_text() if x else "",
                f,
                out,
                api_name="predict",
            )

        app = gr.mount_gradio_app(
            FastAPI(),
            demo,
            path="/m",
            blocked_paths=[str(secret)] if use_blocked_paths else None,
        )
        with TestClient(app) as client:
            response = client.post(
                "/m/gradio_api/run/predict",
                json={
                    "data": [
                        {"path": str(secret), "meta": {"_type": "gradio.FileData"}}
                    ]
                },
            )
        assert "TOP SECRET" not in response.text
        assert response.status_code != 200

    def test_mount_gradio_app_reads_paths_from_env(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GRADIO_BLOCKED_PATHS", f"{tmp_path / 'a'}, {tmp_path}")
        monkeypatch.setenv("GRADIO_ALLOWED_PATHS", str(tmp_path / "b"))
        demo = gr.Interface(lambda s: s, "textbox", "textbox")
        gr.mount_gradio_app(FastAPI(), demo, path="/m")
        assert demo.blocked_paths == [str(tmp_path / "a"), str(tmp_path)]
        assert demo.allowed_paths == [str(tmp_path / "b")]
        assert demo.has_launched

        gr.mount_gradio_app(FastAPI(), demo, path="/m", blocked_paths=["/x"])
        assert demo.blocked_paths == ["/x"]

    def test_mount_gradio_app_monitoring_summary(self):
        app = FastAPI()
        app = gr.mount_gradio_app(
            app,
            gr.Interface(lambda s: s, "textbox", "textbox"),
            path="/default",
        )
        app = gr.mount_gradio_app(
            app,
            gr.Interface(lambda s: s, "textbox", "textbox"),
            path="/disabled",
            enable_monitoring=False,
        )

        with TestClient(app) as client:
            assert client.get("/default/monitoring/summary").is_success
            assert client.get("/disabled/monitoring/summary").status_code == 403

    def test_mount_gradio_app_picks_up_root_path_from_asgi_scope(self):
        """Test that media URLs include the proxy prefix when root_path is set
        via the ASGI scope (e.g. uvicorn --root-path), without needing to
        explicitly pass root_path to mount_gradio_app.
        See: https://github.com/gradio-app/gradio/issues/11848
        """
        app = FastAPI()
        demo = gr.Interface(lambda s: s, "textbox", "textbox")
        app = gr.mount_gradio_app(app, demo, path="/gradio")

        # root_path="/myapp" simulates a reverse proxy at /myapp;
        # TestClient requires the full prefixed path in requests.
        with TestClient(app, root_path="/myapp") as client:
            # Config root should include the proxy prefix
            resp = client.get("/myapp/gradio/config")
            assert resp.is_success
            config = resp.json()
            assert "/myapp/gradio" in config["root"]

            # Main page should also reflect the proxy prefix
            resp = client.get("/myapp/gradio/")
            assert resp.is_success
            assert "/myapp/gradio" in resp.text

    def test_create_app_preserves_app_kwargs_root_path(self):
        demo = gr.Interface(lambda s: s, "textbox", "textbox")
        app = routes.App.create_app(demo, app_kwargs={"root_path": "/proxy"})

        assert app.root_path == "/proxy"

        with TestClient(app) as client:
            resp = client.get("/config")
            assert resp.is_success
            assert "/proxy" in resp.json()["root"]

    def test_mount_gradio_app_with_app_kwargs(self):
        app = FastAPI()
        demo = gr.Interface(lambda s: f"You said {s}!", "textbox", "textbox").queue()
        app = gr.mount_gradio_app(
            app,
            demo,
            path="/echo",
            app_kwargs={"docs_url": "/docs-custom", "root_path": "/proxy"},
        )
        # Use context manager to trigger start up events
        with TestClient(app) as client:
            assert client.get("/echo/docs-custom").is_success

    def test_mount_gradio_app_with_auth_and_params(self):
        app = FastAPI()
        demo = gr.Interface(lambda s: f"You said {s}!", "textbox", "textbox").queue()
        app = gr.mount_gradio_app(
            app,
            demo,
            path=f"{API_PREFIX}/echo",
            auth=("a", "b"),
            root_path=f"{API_PREFIX}/echo",
            allowed_paths=["test/test_files/bus.png"],
        )
        # Use context manager to trigger start up events
        with TestClient(app) as client:
            assert client.get(f"{API_PREFIX}/echo/config").status_code == 401
        assert demo.root_path == f"{API_PREFIX}/echo"
        assert demo.allowed_paths == ["test/test_files/bus.png"]
        assert demo.show_error

    def test_mount_gradio_app_with_path_params(self):
        app = FastAPI()

        def print_id(_, request: gr.Request):
            return request.path_params["id"]

        demo = gr.Interface(print_id, "textbox", "textbox")
        app = gr.mount_gradio_app(
            app,
            demo,
            path="/project/{id}",
        )
        with TestClient(app) as client:
            response = client.get("/project/123")
            assert response.status_code == 200

    def test_mount_gradio_app_with_lifespan(self):
        @asynccontextmanager
        async def empty_lifespan(app: FastAPI):
            yield

        app = FastAPI(lifespan=empty_lifespan)

        demo = gr.Interface(
            lambda s: f"Hello from ps, {s}!", "textbox", "textbox"
        ).queue()
        demo1 = gr.Interface(
            lambda s: f"Hello from py, {s}!", "textbox", "textbox"
        ).queue()

        app = gr.mount_gradio_app(app, demo, path="/ps")
        app = gr.mount_gradio_app(app, demo1, path="/py")

        # Use context manager to trigger start up events
        with TestClient(app) as client:
            assert client.get("/ps").is_success
            assert client.get("/py").is_success

    def test_mount_gradio_app_with_startup(self):
        app = FastAPI()

        @app.on_event("startup")  # type: ignore
        async def empty_startup():
            return

        demo = gr.Interface(
            lambda s: f"Hello from ps, {s}!", "textbox", "textbox"
        ).queue()
        demo1 = gr.Interface(
            lambda s: f"Hello from py, {s}!", "textbox", "textbox"
        ).queue()

        app = gr.mount_gradio_app(app, demo, path="/ps")
        app = gr.mount_gradio_app(app, demo1, path="/py")

        # Use context manager to trigger start up events
        with TestClient(app) as client:
            assert client.get("/ps").is_success
            assert client.get("/py").is_success

    def test_gradio_app_with_auth_dependency(self):
        def block_anonymous(request: Request):
            return request.headers.get("user")

        demo = gr.Interface(lambda s: s, "textbox", "textbox")
        app, _, _ = demo.launch(
            auth_dependency=block_anonymous, prevent_thread_lock=True
        )

        with TestClient(app) as client:
            assert not client.get("/", headers={}).is_success
            assert client.get("/", headers={"user": "abubakar"}).is_success

    def test_gradio_app_with_async_auth_dependency(self):
        async def block_anonymous(request: Request):
            return request.headers.get("user")

        demo = gr.Interface(lambda s: s, "textbox", "textbox")
        app, _, _ = demo.launch(
            auth_dependency=block_anonymous, prevent_thread_lock=True
        )

        with TestClient(app) as client:
            assert not client.get("/", headers={}).is_success
            assert client.get("/", headers={"user": "abubakar"}).is_success
        demo.close()

    def test_server_mode_with_auth_dependency(self):
        def block_anonymous(request: Request):
            return request.headers.get("user")

        server = gr.Server()

        @server.api(name="echo")
        def echo(x: str) -> str:
            return x

        app, _, _ = server.launch(
            auth_dependency=block_anonymous, prevent_thread_lock=True
        )

        with TestClient(app) as client:
            assert (
                client.get(f"{API_PREFIX}/login_check", headers={}).status_code == 401
            )
            assert client.get(
                f"{API_PREFIX}/login_check", headers={"user": "abubakar"}
            ).is_success

    def test_mount_gradio_app_with_auth_dependency(self):
        app = FastAPI()

        def get_user(request: Request):
            return request.headers.get("user")

        demo = gr.Interface(lambda s: f"Hello from ps, {s}!", "textbox", "textbox")

        app = gr.mount_gradio_app(app, demo, path="/demo", auth_dependency=get_user)

        with TestClient(app) as client:
            assert client.get("/demo", headers={"user": "abubakar"}).is_success
            assert not client.get("/demo").is_success

    def test_mount_gradio_app_with_lifespan_state(
        self,
    ):
        from fastapi.responses import PlainTextResponse

        @asynccontextmanager
        async def lifespan(_):
            yield {"hello": "world"}

        app = FastAPI(lifespan=lifespan)

        gr.mount_gradio_app(app, Blocks(), "/gradio")

        @app.get("/")
        async def test_route(request: Request):
            return PlainTextResponse(request.state.hello)

        with TestClient(app) as client:
            assert client.get("/").is_success
            assert client.get("/").text.strip() == "world"

    def test_gradio_launch_lifespan_state(self, connect):
        @asynccontextmanager
        async def lifespan(_):
            yield {"hello": "world"}

        def predict(request: gr.Request):
            return request.state.hello

        demo = gr.Interface(predict, None, "textbox", api_name="predict")
        with connect(demo, app_kwargs={"lifespan": lifespan}) as client:
            result = client.predict(None, api_name="/predict")
            assert result == "world"

    def test_static_file_missing(self, test_client):
        response = test_client.get(rf"{API_PREFIX}/static/not-here.js")
        assert response.status_code == 404

    def test_asset_file_missing(self, test_client):
        response = test_client.get(rf"{API_PREFIX}/assets/not-here.js")
        assert response.status_code == 404

    def test_cannot_access_files_in_working_directory(self, test_client):
        response = test_client.get(rf"{API_PREFIX}/file=not-here.js")
        assert response.status_code == 403
        response = test_client.get(rf"{API_PREFIX}/file=subdir/.env")
        assert response.status_code == 403

    def test_cannot_access_directories_in_working_directory(self, test_client):
        response = test_client.get(rf"{API_PREFIX}/file=gradio")
        assert response.status_code == 403

    def test_block_protocols_that_expose_windows_credentials(self, test_client):
        response = test_client.get(rf"{API_PREFIX}/file=//11.0.225.200/share")
        assert response.status_code == 403

    def test_do_not_expose_existence_of_files_outside_working_directory(
        self, test_client
    ):
        response = test_client.get(
            rf"{API_PREFIX}/file=../fake-file-that-does-not-exist.js"
        )
        assert response.status_code == 403  # not a 404

    def test_proxy_route_is_restricted_to_load_urls(self):
        app = routes.App()
        interface = gr.Interface(lambda x: x, "text", "text")
        app.configure_app(interface)
        with pytest.raises(PermissionError):
            app.build_proxy_request(
                "https://gradio-tests-test-loading-examples-private.hf.space/file=Bunny.obj"
            )
        with pytest.raises(PermissionError):
            app.build_proxy_request("https://google.com")
        interface.proxy_urls = {
            "https://gradio-tests-test-loading-examples-private.hf.space"
        }
        app.build_proxy_request(
            "https://gradio-tests-test-loading-examples-private.hf.space/file=Bunny.obj"
        )

    @pytest.mark.parametrize(
        "cached_path",
        [
            "/tmp/gradio/abc/computer%20vision#Huggy.png",
            "/tmp/gradio/abc/my report.png",
            "/tmp/gradio/abc/100%.png",
            "/tmp/gradio/abc/q?mark&a=b.png",
            "/tmp/gradio/abc/plain.png",
        ],
    )
    def test_proxy_request_preserves_encoded_paths(self, cached_path):
        """The ASGI server percent-decodes the request path once before routing,
        so the proxy has to re-encode it. Otherwise the upstream server decodes a
        level too far, and a "#" is dropped as a URL fragment."""
        space = "https://gradio-tests-test-loading-examples-private.hf.space"
        app = routes.App()
        interface = gr.Interface(lambda x: x, "text", "text")
        interface.proxy_urls = {space}
        app.configure_app(interface)

        emitted = (
            f"{API_PREFIX}/proxy={space}{API_PREFIX}/file="
            f"{client_utils.encode_file_path(cached_path)}"
        )
        url_path = unquote(emitted).split(f"{API_PREFIX}/proxy=", 1)[1]

        url, _ = app.build_proxy_request(url_path)

        # `url.path` is decoded exactly once, so it is what the upstream server
        # will see as its own request path.
        assert url.path.split("file=", 1)[1] == cached_path
        assert not url.query and not url.fragment

    def test_proxy_credentials_belong_to_the_loaded_space(self):
        from packaging.version import Version

        with gr.Blocks() as source:
            gr.Textbox()
        config = source.get_config_file()
        for component in config["components"]:
            component["props"]["proxy_url"] = "https://child.hf.space/"

        def client(space, **kwargs):
            return SimpleNamespace(
                src=f"https://{space}.hf.space/",
                config=config,
                endpoints={},
                app_version=Version("6.0"),
            )

        def fetch(url, **kwargs):
            if url.endswith("/host"):
                return httpx.Response(200, json={"host": "https://example.hf.space"})
            return httpx.Response(200, json=config)

        with patch("gradio.external.Client", client), patch("httpx.get", fetch):
            first = gr.load("spaces/first", token="first-token")
            with gr.Blocks() as demo:
                first.render()
                gr.load("spaces/second", token="second-token")
                gr.load("spaces/public")
            other = gr.load("spaces/first")

        def headers(app, host):
            return app.build_proxy_request(f"https://{host}.hf.space/file=a.png")[1]

        assert headers(demo.app, "first") == {"Authorization": "Bearer first-token"}
        assert headers(demo.app, "second") == {"Authorization": "Bearer second-token"}
        assert headers(demo.app, "public") == {}
        assert headers(demo.app, "child") == {}
        assert headers(other.app, "first") == {}
        assert "first-token" not in json.dumps(demo.get_config_file())
        for target in (
            "https://google.com",
            "http://first.hf.space",
            "https://first.hf.space:8080",
        ):
            with pytest.raises(PermissionError):
                demo.app.build_proxy_request(target + "/file=a.png")

    @pytest.mark.parametrize(
        "upstream_type, expected_type, expected_disposition",
        [
            ("text/html", "application/octet-stream", "attachment"),
            ("image/svg+xml", "application/octet-stream", "attachment"),
            ("image/png", "image/png", None),
            (None, "image/png", None),
        ],
    )
    def test_proxy_uses_upstream_content_type(
        self, upstream_type, expected_type, expected_disposition
    ):
        def upstream(request):
            headers = {"Content-Type": upstream_type} if upstream_type else {}
            if upstream_type == "text/html":
                headers["Content-Disposition"] = "inline"
            return httpx.Response(
                200,
                headers=headers,
                stream=httpx.ByteStream(b"data"),
            )

        with gr.Blocks() as blocks:
            pass
        blocks.proxy_urls.add("https://source.hf.space")
        with patch("gradio.routes._proxy_transport", httpx.MockTransport(upstream)):
            with TestClient(routes.App.create_app(blocks)) as client:
                response = client.get(
                    f"{API_PREFIX}/proxy=https://source.hf.space/file=photo.png"
                )
        assert response.content == b"data"
        assert response.headers.get("content-type") == expected_type
        assert response.headers.get("content-disposition") == expected_disposition
        assert response.headers["x-content-type-options"] == "nosniff"

    @pytest.mark.parametrize(
        "mime, expected_type, disposition",
        [
            ("text/html; charset=utf-8", "application/octet-stream", "attachment"),
            ("image/svg+xml", "application/octet-stream", "attachment"),
            ("image/png; charset=binary", "image/png", "inline"),
            (None, "image/png", "inline"),
        ],
    )
    def test_remote_file_content_type(
        self, monkeypatch, mime, expected_type, disposition
    ):
        async def validate(host):
            return "192.0.2.1"

        def upstream(request):
            return httpx.Response(
                200,
                headers={"Content-Type": mime} if mime else {},
                stream=httpx.ByteStream(b"data"),
            )

        monkeypatch.setattr(route_utils.safehttpx, "async_validate_url", validate)
        monkeypatch.setattr(
            route_utils.safehttpx,
            "AsyncSecureTransport",
            lambda ip: httpx.MockTransport(upstream),
        )
        with TestClient(routes.App.create_app(gr.Blocks())) as client:
            response = client.get(f"{API_PREFIX}/file=https://remote.example/image.png")
        assert response.content == b"data"
        assert response.headers["content-type"] == expected_type
        assert response.headers["content-disposition"] == disposition
        assert response.headers["x-content-type-options"] == "nosniff"

    def test_proxy_rejects_non_hf_space_urls(self):
        """Proxy should reject non-.hf.space URLs even if they are in proxy_urls,
        to prevent SSRF via malicious proxy_url injection in configs."""
        app = routes.App()
        interface = gr.Interface(lambda x: x, "text", "text")
        interface.proxy_urls = {
            "https://gradio-tests-test-loading-examples-private.hf.space",
            "http://169.254.169.254",
            "http://internal-service.local",
        }
        app.configure_app(interface)
        # .hf.space URL should work
        app.build_proxy_request(
            "https://gradio-tests-test-loading-examples-private.hf.space/file=Bunny.obj"
        )
        # AWS metadata endpoint should be blocked
        with pytest.raises(PermissionError):
            app.build_proxy_request(
                "http://169.254.169.254/latest/meta-data/iam/security-credentials/"
            )
        # Internal service should be blocked
        with pytest.raises(PermissionError):
            app.build_proxy_request("http://internal-service.local/admin")

    def test_can_get_config_that_includes_non_pickle_able_objects(self):
        my_dict = {"a": 1, "b": 2, "c": 3}
        with Blocks() as demo:
            gr.JSON(my_dict.keys())  # type: ignore

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.get("/")
        assert response.is_success
        response = client.get("/config/")
        assert response.is_success

    def test_default_cors_restrictions(self):
        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(prevent_thread_lock=True)
        client = TestClient(app)
        custom_headers = {
            "host": "localhost:7860",
            "origin": "https://example.com",
        }
        file_response = client.get(f"{API_PREFIX}/config", headers=custom_headers)
        assert "access-control-allow-origin" not in file_response.headers

        custom_headers = {
            "host": "localhost:7860",
            "origin": "null",
        }
        file_response = client.get(f"{API_PREFIX}/config", headers=custom_headers)
        assert "access-control-allow-origin" not in file_response.headers

        custom_headers = {
            "host": "localhost:7860",
            "origin": "127.0.0.1",
        }
        file_response = client.get(f"{API_PREFIX}/config", headers=custom_headers)
        assert file_response.headers["access-control-allow-origin"] == "127.0.0.1"

        io.close()

    @pytest.mark.parametrize("add_middleware_first", [True, False])
    def test_mounted_app_respects_user_cors_middleware(self, add_middleware_first):
        from fastapi.middleware.cors import CORSMiddleware

        with gr.Blocks() as demo:
            gr.Textbox("hello")

        app = FastAPI()
        if add_middleware_first:
            app.add_middleware(CORSMiddleware, allow_origins=["https://example.com"])  # type: ignore
            app = gr.mount_gradio_app(app, demo, path="/")
        else:
            app = gr.mount_gradio_app(app, demo, path="/")
            app.add_middleware(CORSMiddleware, allow_origins=["https://example.com"])  # type: ignore

        client = TestClient(app)
        disallowed = client.get(
            f"{API_PREFIX}/config",
            headers={"host": "app.internal:7860", "origin": "https://malicious.com"},
        )
        assert "access-control-allow-origin" not in disallowed.headers

        allowed = client.get(
            f"{API_PREFIX}/config",
            headers={"host": "app.internal:7860", "origin": "https://example.com"},
        )
        assert allowed.headers["access-control-allow-origin"] == "https://example.com"

    def test_loose_cors_restrictions(self):
        io = gr.Interface(lambda s: s.name, gr.File(), gr.File())
        app, _, _ = io.launch(prevent_thread_lock=True, strict_cors=False)
        client = TestClient(app)
        custom_headers = {
            "host": "localhost:7860",
            "origin": "https://example.com",
        }
        file_response = client.get(f"{API_PREFIX}/config", headers=custom_headers)
        assert "access-control-allow-origin" not in file_response.headers

        custom_headers = {
            "host": "localhost:7860",
            "origin": "null",
        }
        file_response = client.get(f"{API_PREFIX}/config", headers=custom_headers)
        assert file_response.headers["access-control-allow-origin"] == "null"

        io.close()

    @pytest.mark.flaky
    @pytest.mark.parametrize(
        "url,allowed",
        [
            (
                "https://huggingface.co/datasets/Xenova/transformers.js-docs/resolve/main/bread_small.png",
                True,
            ),
            (
                "https://raw.githubusercontent.com/gradio-app/gradio/main/gradio/media_assets/images/cheetah1.jpg",
                True,
            ),
            ("http://169.254.169.254/latest/meta-data/", False),
            ("http://127.0.0.1:22/", False),
            ("http://10.0.0.1/admin", False),
        ],
    )
    def test_file_endpoint_ssrf_protection(self, url, allowed):
        io = gr.Interface(lambda s: s, gr.Textbox(), gr.Textbox())
        app = routes.App.create_app(io)
        client = TestClient(app)

        resp = client.get(f"{API_PREFIX}/file={url}", follow_redirects=False)
        if allowed:
            assert resp.status_code == 200
            assert resp.content
        else:
            assert resp.status_code == 403
            assert "location" not in resp.headers

    def test_delete_cache(self, connect, gradio_temp_dir, capsys):
        def check_num_files_exist(blocks: Blocks):
            num_files = 0
            for temp_file_set in blocks.temp_file_sets:
                for temp_file in temp_file_set:
                    if os.path.exists(temp_file):
                        num_files += 1
            return num_files

        demo = gr.Interface(lambda s: s, gr.Textbox(), gr.File(), delete_cache=None)
        with connect(demo) as client:
            client.predict("test/test_files/cheetah1.jpg")
        assert check_num_files_exist(demo) == 1

        demo_delete = gr.Interface(
            lambda s: s, gr.Textbox(), gr.File(), delete_cache=(60, 30)
        )
        with connect(demo_delete) as client:
            client.predict("test/test_files/alphabet.txt")
            client.predict("test/test_files/bus.png")
            assert check_num_files_exist(demo_delete) == 2
        assert check_num_files_exist(demo_delete) == 0
        assert check_num_files_exist(demo) == 1

        @asynccontextmanager
        async def mylifespan(app: FastAPI):
            print("IN CUSTOM LIFESPAN")
            yield
            print("AFTER CUSTOM LIFESPAN")

        demo_custom_lifespan = gr.Interface(
            lambda s: s, gr.Textbox(), gr.File(), delete_cache=(5, 1)
        )

        with connect(
            demo_custom_lifespan, app_kwargs={"lifespan": mylifespan}
        ) as client:
            client.predict("test/test_files/alphabet.txt")
        assert check_num_files_exist(demo_custom_lifespan) == 0
        captured = capsys.readouterr()
        assert "IN CUSTOM LIFESPAN" in captured.out
        assert "AFTER CUSTOM LIFESPAN" in captured.out

    def test_monitoring_link(self):
        with Blocks() as demo:
            i = Textbox()
            o = Textbox()
            i.change(lambda x: x, i, o)

        app, _, _ = demo.launch(prevent_thread_lock=True)
        client = TestClient(app)
        response = client.get("/monitoring")
        assert response.status_code == 200

    def test_monitoring_link_disabled(self):
        with Blocks() as demo:
            i = Textbox()
            o = Textbox()
            i.change(lambda x: x, i, o)

        app, _, _ = demo.launch(prevent_thread_lock=True, enable_monitoring=False)
        client = TestClient(app)
        response = client.get("/monitoring")
        assert response.status_code == 403
        response = client.get("/monitoring/summary")
        assert response.status_code == 403

    def test_stream_playlist_route_takes_a_string_run_key(self):
        with Blocks() as demo:
            audio = gr.Audio(streaming=True)

        app = routes.App.create_app(demo)
        client = TestClient(app)
        run = "2b0e1cb7f4a34d4b9f2b6d1c8a7e5f30"
        demo.pending_streams["session"] = {run: {audio._id: MediaStream()}}

        response = client.get(
            f"{API_PREFIX}/stream/session/{run}/{audio._id}/playlist.m3u8"
        )
        assert response.status_code == 200
        assert response.text.startswith("#EXTM3U")

    @pytest.mark.parametrize("suffix", ["segment-1.aac", "playlist-file"])
    def test_stream_routes_do_not_reject_a_string_run_key(self, suffix):
        # A `run: int` here would 422 on every uuid key, which would break the
        # segments the player fetches and the download button, not the playlist.
        with Blocks() as demo:
            audio = gr.Audio(streaming=True)

        app = routes.App.create_app(demo)
        client = TestClient(app)
        run = "2b0e1cb7f4a34d4b9f2b6d1c8a7e5f30"

        response = client.get(f"{API_PREFIX}/stream/session/{run}/{audio._id}/{suffix}")
        assert response.status_code == 404

    def test_an_aborted_run_ends_its_streams_and_drops_its_diffs(self):
        # A run that raises never reaches its final chunk, so the exception
        # path has to end its streams and drop its diff state itself.
        def stream():
            yield None
            raise RuntimeError("boom")

        with Blocks() as demo:
            audio = gr.Audio(streaming=True)
            gr.Button().click(stream, None, audio)

        app = routes.App.create_app(demo)
        fn = next(iter(demo.fns.values()))

        with pytest.raises(RuntimeError):
            asyncio.run(drive_aborted_run(app, fn))

        # `.get`, not a subscript: both dicts are defaultdicts, so reading a
        # missing session would create it and pass the assertion below.
        runs = demo.pending_streams.get("s")
        assert runs is not None and len(runs) == 1
        run = next(iter(runs))

        assert runs[run][audio._id].ended is True
        assert "s" not in demo.pending_diff_streams

    def test_a_run_with_no_streaming_output_files_no_stream_entry(self):
        # The entry is filed when an output opens a stream, not up front, so a
        # generator with no streaming output leaves nothing behind however it
        # ends.
        def stream():
            yield "chunk one"
            raise RuntimeError("boom")

        with Blocks() as demo:
            box = gr.Textbox()
            gr.Button().click(stream, None, box)

        app = routes.App.create_app(demo)
        fn = next(iter(demo.fns.values()))

        with pytest.raises(RuntimeError):
            asyncio.run(drive_aborted_run(app, fn))

        assert "s" not in demo.pending_streams

    def test_a_call_with_no_event_id_keeps_no_diff_state(self):
        # Diff state serves the later chunks of a run, and without an event id
        # there is no way to fetch them: /run/{api_name} makes one call and
        # returns. Keeping it would leave an entry per call for the life of the
        # process.
        def stream():
            yield "chunk one"
            yield "chunk two"

        with Blocks() as demo:
            box = gr.Textbox()
            gr.Button().click(stream, None, box)

        app = routes.App.create_app(demo)
        fn = next(iter(demo.fns.values()))

        async def one_call():
            return await route_utils.call_process_api(
                app=app,
                body=PredictBodyInternal(data=[], session_hash="s", request=None),
                gr_request=gr.Request(),
                fn=fn,
                root_path="",
            )

        output = asyncio.run(one_call())

        assert output["data"] == ["chunk one"]
        assert "s" not in demo.pending_diff_streams
        assert "s" not in demo.pending_streams

    def test_a_run_whose_client_goes_away_drops_its_diff_state(self):
        # A client that closes the tab mid-run does not raise, and no final
        # chunk arrives, so neither of the other two cleanups runs. The queue
        # closes the run out when the event ends, heartbeat or not: the stream
        # is ended and kept, the diff state goes.
        stop = Event()

        def stream():
            while not stop.is_set():
                time.sleep(0.1)
                yield None

        with Blocks() as demo:
            audio = gr.Audio(streaming=True)
            gr.Button().click(stream, None, audio)

        _, local_url, _ = demo.launch(prevent_thread_lock=True)
        try:
            with httpx.Client(base_url=local_url, timeout=30) as client:
                join = client.post(
                    f"{API_PREFIX}/queue/join",
                    json={"data": [], "fn_index": 0, "session_hash": "s"},
                )
                assert join.status_code == 200
                with client.stream(
                    "GET", f"{API_PREFIX}/queue/data", params={"session_hash": "s"}
                ) as sse:
                    for line in sse.iter_lines():
                        if "process_generating" in line:
                            break
                    # Checked while the connection is still open, so the run
                    # cannot have been torn down yet
                    assert len(demo.pending_streams.get("s", {})) == 1
                    assert len(demo.pending_diff_streams.get("s", {})) == 1

            for _ in range(150):
                if "s" not in demo.pending_diff_streams:
                    break
                time.sleep(0.1)
            assert "s" not in demo.pending_diff_streams
            runs = demo.pending_streams.get("s", {})
            assert len(runs) == 1
            assert next(iter(runs.values()))[audio._id].ended is True
        finally:
            stop.set()
            demo.close()

    def test_a_finished_run_keeps_its_stream_for_its_client(self):
        # A client that saw the run finish fetches the playlist afterwards, so
        # the stream has to stay, ended, once the run is closed out.
        def stream():
            for _ in range(3):
                yield None

        with Blocks() as demo:
            audio = gr.Audio(streaming=True)
            gr.Button().click(stream, None, audio)

        _, local_url, _ = demo.launch(prevent_thread_lock=True)
        try:
            with httpx.Client(base_url=local_url, timeout=30) as client:
                join = client.post(
                    f"{API_PREFIX}/queue/join",
                    json={"data": [], "fn_index": 0, "session_hash": "s"},
                )
                assert join.status_code == 200
                with client.stream(
                    "GET", f"{API_PREFIX}/queue/data", params={"session_hash": "s"}
                ) as sse:
                    for line in sse.iter_lines():
                        if "process_completed" in line:
                            break

                runs = demo.pending_streams.get("s", {})
                assert len(runs) == 1
                run = next(iter(runs))
                assert runs[run][audio._id].ended is True
                playlist = client.get(
                    f"{API_PREFIX}/stream/s/{run}/{audio._id}/playlist.m3u8"
                )
                assert playlist.status_code == 200
        finally:
            demo.close()


def test_api_listener(connect):
    with gr.Blocks() as demo:

        def fn(a: int, b: int, c: str) -> tuple[int, str]:
            return a + b, c[a:b]

        gr.api(fn, api_name="addition")

    with connect(demo) as client:
        assert client.predict(a=1, b=3, c="testing", api_name="/addition") == (4, "es")


class TestApp:
    def test_create_app(self):
        app = routes.App.create_app(Interface(lambda x: x, "text", "text"))
        assert isinstance(app, FastAPI)

    def test_create_app_debug_default_is_false(self):
        app = routes.App.create_app(Interface(lambda x: x, "text", "text"))
        assert app.debug is False

    def test_create_app_debug_flag_forwarded(self):
        app = routes.App.create_app(Interface(lambda x: x, "text", "text"), debug=True)
        assert app.debug is True


class TestLifespanHandlers:
    @staticmethod
    def _fake_app():
        blocks = SimpleNamespace(blocks={}, temp_file_sets=[])
        return SimpleNamespace(
            state_holder=SimpleNamespace(delete_all_expired_state=lambda: None),
            get_blocks=lambda: blocks,
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "make_handler",
        [
            _delete_state_handler,
            lambda app: _lifespan_handler(app, 1, 1),
            create_lifespan_handler(None, 1, 1),
        ],
        ids=["delete_state", "lifespan", "combined"],
    )
    async def test_background_tasks_do_not_leak(self, make_handler):
        """Each handler starts a `while True` task; leaving it running would leak
        one task (and the `App` it closes over) per launch."""
        pending_before = len(asyncio.all_tasks())
        for _ in range(3):
            async with make_handler(self._fake_app()):
                await asyncio.sleep(0)  # let the background task start
        await asyncio.sleep(0)  # let the cancellations be delivered
        assert len(asyncio.all_tasks()) == pending_before

    @pytest.mark.asyncio
    async def test_failing_background_task_does_not_break_shutdown(self):
        """The background tasks used to be fire-and-forget, so an error inside one
        was only logged. Awaiting them on shutdown must not surface that error or
        skip the final cleanup."""
        app = self._fake_app()
        deleted = []
        app.get_blocks().temp_file_sets.append(set())

        def boom():
            raise RuntimeError("state cleanup blew up")

        app.state_holder.delete_all_expired_state = boom

        with patch(
            "gradio.route_utils.delete_files_created_by_app",
            side_effect=lambda *a, **kw: deleted.append(kw.get("age", "unset")),
        ):
            async with create_lifespan_handler(None, 1, 1)(app):
                await asyncio.sleep(0)  # let _delete_state raise

        # Shutdown completed without propagating the error, and the final
        # "delete everything" cleanup still ran.
        assert deleted == [None]


class TestAuthenticatedRoutes:
    def test_post_login(self):
        io = Interface(lambda x: x, "text", "text")
        app, _, _ = io.launch(
            auth=("test", "correct_password"),
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(
            "/login",
            data={"username": "test", "password": "correct_password"},
        )
        assert response.status_code == 200

        response = client.post(
            "/login",
            data={"username": "test", "password": "incorrect_password"},
        )
        assert response.status_code == 400

        client.post(
            "/login",
            data={"username": "test", "password": "correct_password"},
        )
        response = client.post(
            "/login",
            data={"username": " test ", "password": "correct_password"},
        )
        assert response.status_code == 200

    def test_logout(self):
        io = Interface(lambda x: x, "text", "text", api_name="predict")
        app, _, _ = io.launch(
            auth=("test", "correct_password"),
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        client.post(
            "/login",
            data={"username": "test", "password": "correct_password"},
        )

        response = client.post(
            f"{API_PREFIX}/run/predict",
            json={"data": ["test"]},
        )
        assert response.status_code == 200

        response = client.get("/logout")

        response = client.post(
            "{API_PREFIX}/run/predict",
            json={"data": ["test"]},
        )
        assert response.status_code == 404

    def test_monitoring_route(self):
        io = Interface(lambda x: x, "text", "text")
        app, _, _ = io.launch(
            auth=("test", "correct_password"),
            prevent_thread_lock=True,
        )
        client = TestClient(app)
        client.post(
            "/login",
            data={"username": "test", "password": "correct_password"},
        )

        response = client.get(
            "/monitoring",
        )
        assert response.status_code == 200
        response = client.get("/monitoring/summary")
        assert response.status_code == 200

        response = client.get("/logout")

        response = client.get(
            "/monitoring",
        )
        assert response.status_code == 401
        response = client.get("/monitoring/summary")
        assert response.status_code == 401


class TestConfigUsername:
    """`/config` reports who is logged in. Resolving the user is async, so a
    caller that does not await it gets a coroutine, which `ORJSONResponse`
    stringifies rather than rejects. See
    https://github.com/gradio-app/gradio/issues/13758."""

    def test_username_is_none_without_auth(self):
        io = Interface(lambda x: x, "text", "text")
        app, _, _ = io.launch(prevent_thread_lock=True)

        with TestClient(app) as client:
            assert client.get("/config").json()["username"] is None

    def test_username_is_the_logged_in_user(self):
        io = Interface(lambda x: x, "text", "text")
        app, _, _ = io.launch(auth=("admin", "password"), prevent_thread_lock=True)

        with TestClient(app) as client:
            client.post("/login", data={"username": "admin", "password": "password"})
            assert client.get("/config").json()["username"] == "admin"

    def test_username_comes_from_an_async_auth_dependency(self):
        async def whoever_asked(request: Request):
            return request.headers.get("user")

        io = Interface(lambda x: x, "text", "text")
        app, _, _ = io.launch(auth_dependency=whoever_asked, prevent_thread_lock=True)

        with TestClient(app) as client:
            response = client.get("/config", headers={"user": "abubakar"})
            assert response.json()["username"] == "abubakar"


class TestQueueRoutes:
    @pytest.mark.asyncio
    async def test_queue_join_routes_sets_app_if_none_set(self):
        io = Interface(lambda x: x, "text", "text").queue()
        io.launch(prevent_thread_lock=True)
        assert io.local_url
        client = grc.Client(io.local_url)
        client.predict("test")

        assert io._queue.server_app == io.server_app


class TestDevMode:
    def test_mount_gradio_app_set_dev_mode_false(self):
        app = FastAPI()

        @app.get(f"{API_PREFIX}/")
        def read_main():
            return {"message": "Hello!"}

        with gr.Blocks() as blocks:
            gr.Textbox("Hello from gradio!")

        app = routes.mount_gradio_app(app, blocks, path=f"{API_PREFIX}/gradio")
        gradio_fast_api = next(
            route for route in app.routes if isinstance(route, starlette.routing.Mount)
        )
        assert not gradio_fast_api.app.blocks.dev_mode  # type: ignore


class TestPassingRequest:
    def test_request_included_with_interface(self):
        def identity(name, request: gr.Request):
            assert isinstance(request.client.host, str)
            return name

        app, _, _ = gr.Interface(
            identity, "textbox", "textbox", api_name="predict"
        ).launch(
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/predict/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test"]

    def test_request_included_with_chat_interface(self):
        def identity(x, y, request: gr.Request):
            assert isinstance(request.client.host, str)
            return x

        app, _, _ = gr.ChatInterface(identity, api_name="chat").launch(
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/chat/", json={"data": ["test", None]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test", None]

    def test_request_included_with_chat_interface_when_streaming(self):
        def identity(x, y, request: gr.Request):
            assert isinstance(request.client.host, str)
            for i in range(len(x)):
                yield x[: i + 1]

        app, _, _ = (
            gr.ChatInterface(identity, api_name="chat")
            .queue(api_open=True)
            .launch(
                prevent_thread_lock=True,
            )
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/chat/", json={"data": ["test", None]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["t", None]

    def test_request_get_headers(self):
        def identity(name, request: gr.Request):
            assert isinstance(request.headers["user-agent"], str)
            assert isinstance(request.headers.items(), list)
            assert isinstance(request.headers.keys(), list)
            assert isinstance(request.headers.values(), list)
            assert isinstance(dict(request.headers), dict)
            user_agent = request.headers["user-agent"]
            assert "testclient" in user_agent
            return name

        app, _, _ = gr.Interface(
            identity, "textbox", "textbox", api_name="predict"
        ).launch(
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/predict/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test"]

    def test_request_includes_username_as_none_if_no_auth(self):
        def identity(name, request: gr.Request):
            assert request.username is None
            return name

        app, _, _ = gr.Interface(
            identity, "textbox", "textbox", api_name="predict"
        ).launch(
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/predict/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test"]

    def test_request_includes_username_with_auth(self):
        def identity(name, request: gr.Request):
            assert request.username == "admin"
            return name

        app, _, _ = gr.Interface(
            identity, "textbox", "textbox", api_name="predict"
        ).launch(prevent_thread_lock=True, auth=("admin", "password"))
        client = TestClient(app)

        client.post(
            "/login",
            data={"username": "admin", "password": "password"},
        )
        response = client.post(f"{API_PREFIX}/api/predict/", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test"]

    def test_request_is_pickleable(self):
        """
        For ZeroGPU, we need to ensure that the gr.Request object is pickle-able.
        """

        def identity(name, request: gr.Request):
            pickled = pickle.dumps(request)
            unpickled = pickle.loads(pickled)
            assert request.client.host == unpickled.client.host
            assert request.client.port == unpickled.client.port
            assert dict(request.query_params) == dict(unpickled.query_params)
            assert request.query_params["a"] == unpickled.query_params["a"]
            assert dict(request.headers) == dict(unpickled.headers)
            assert request.username == unpickled.username
            return name

        app, _, _ = gr.Interface(
            identity, "textbox", "textbox", api_name="predict"
        ).launch(
            prevent_thread_lock=True,
        )
        client = TestClient(app)

        response = client.post(f"{API_PREFIX}/api/predict?a=b", json={"data": ["test"]})
        assert response.status_code == 200
        output = dict(response.json())
        assert output["data"] == ["test"]


def test_predict_route_is_blocked_if_api_open_false():
    io = Interface(
        lambda x: x, "text", "text", examples=[["freddy"]], api_name="predict"
    ).queue(api_open=False)
    app, _, _ = io.launch(prevent_thread_lock=True)
    assert "api" in (io.footer_links or [])
    assert io.api_visibility == "public"
    client = TestClient(app)
    result = client.post(
        f"{API_PREFIX}/api/predict",
        json={"fn_index": 0, "data": [5], "session_hash": "foo"},
    )
    assert result.status_code == 404


def test_predict_route_not_blocked_if_queue_disabled():
    with Blocks() as demo:
        input = Textbox()
        output = Textbox()
        number = Number()
        button = Button()
        button.click(
            lambda x: f"Hello, {x}!", input, output, queue=False, api_name="not_blocked"
        )
        button.click(lambda: 42, None, number, queue=True, api_name="blocked")
    app, _, _ = demo.queue(api_open=False).launch(prevent_thread_lock=True)
    assert "api" in (demo.footer_links or [])
    client = TestClient(app)

    result = client.post(
        f"{API_PREFIX}/api/blocked", json={"data": [], "session_hash": "foo"}
    )
    assert result.status_code == 404
    result = client.post(
        f"{API_PREFIX}/api/not_blocked",
        json={"data": ["freddy"], "session_hash": "foo"},
    )
    assert result.status_code == 200
    assert result.json()["data"] == ["Hello, freddy!"]


def test_predict_route_not_blocked_if_routes_open():
    with Blocks() as demo:
        input = Textbox()
        output = Textbox()
        button = Button()
        button.click(
            lambda x: f"Hello, {x}!", input, output, queue=True, api_name="not_blocked"
        )
    app, _, _ = demo.queue(api_open=True).launch(
        prevent_thread_lock=True, footer_links=["gradio", "settings"]
    )
    assert "api" not in (demo.footer_links or [])
    client = TestClient(app)

    result = client.post(
        f"{API_PREFIX}/api/not_blocked",
        json={"data": ["freddy"], "session_hash": "foo"},
    )
    assert result.status_code == 200
    assert result.json()["data"] == ["Hello, freddy!"]

    demo.close()
    demo.queue(api_open=False).launch(
        prevent_thread_lock=True, footer_links=["gradio", "settings"]
    )
    assert "api" not in (demo.footer_links or [])


def test_show_api_queue_not_enabled():
    io = Interface(lambda x: x, "text", "text", examples=[["freddy"]])
    app, _, _ = io.launch(prevent_thread_lock=True)
    assert io.api_visibility == "public"
    assert "api" in (io.footer_links or [])
    io.close()
    io.launch(prevent_thread_lock=True, footer_links=["gradio", "settings"])
    assert "api" not in (io.footer_links or [])


def test_config_show_api_reflects_launch_flag():
    with gr.Blocks() as demo:
        gr.Markdown("Hello")

    app, _, _ = demo.launch(
        prevent_thread_lock=True, footer_links=["gradio", "settings"]
    )
    client = TestClient(app)
    config = client.get("/config").json()
    assert config["footer_links"] == ["gradio", "settings"]
    demo.close()

    app, _, _ = demo.launch(
        prevent_thread_lock=True, footer_links=["gradio", "settings"]
    )
    client = TestClient(app)
    config = client.get("/config").json()
    assert config["footer_links"] == ["gradio", "settings"]
    demo.close()


def test_config_show_api_reflects_mount_flag():
    app = FastAPI()
    with gr.Blocks() as demo:
        gr.Markdown("Hello")

    gr.mount_gradio_app(app, demo, path="/gr", footer_links=["gradio", "settings"])
    client = TestClient(app)
    config = client.get("/gr/config").json()
    assert config["footer_links"] == ["gradio", "settings"]


def test_empty_footer_links():
    with gr.Blocks() as demo:
        gr.Markdown("Hello")
    try:
        app, _, _ = demo.launch(prevent_thread_lock=True, footer_links=[])
        client = TestClient(app)
        config = client.get("/config").json()
        assert config["footer_links"] == []
    finally:
        demo.close()
    with gr.Blocks() as demo:
        gr.Markdown("Hello")

    app, _, _ = demo.launch(prevent_thread_lock=True, footer_links=[])
    client = TestClient(app)
    config = client.get("/config").json()
    assert config["footer_links"] == []
    demo.close()


def test_orjson_serialization():
    df = pd.DataFrame(
        {
            "date_1": pd.date_range("2021-01-01", periods=2),
            "date_2": pd.date_range("2022-02-15", periods=2).strftime("%B %d, %Y, %r"),
            "number": np.array([0.2233, 0.57281]),
            "number_2": np.array([84, 23]).astype(np.int64),
            "bool": [True, False],
            "markdown": ["# Hello", "# Goodbye"],
        }
    )

    with gr.Blocks() as demo:
        gr.DataFrame(df)
    app, _, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(app)
    response = test_client.get("/")
    assert response.status_code == 200
    demo.close()


def test_api_name_set_for_all_events(connect):
    with gr.Blocks() as demo:
        i = Textbox()
        o = Textbox()
        btn = Button()
        btn1 = Button()
        btn2 = Button()
        btn3 = Button()
        btn4 = Button()
        btn5 = Button()
        btn6 = Button()
        btn7 = Button()
        btn8 = Button()

        def greet(i):
            return "Hello " + i

        def goodbye(i):
            return "Goodbye " + i

        def greet_me(i):
            return "Hello"

        def say_goodbye(i):
            return "Goodbye"

        say_goodbye.__name__ = "Say_$$_goodbye"

        # Otherwise changed by ruff
        foo = lambda s: s  # noqa

        def foo2(s):
            return s + " foo"

        foo2.__name__ = "foo-2"

        class Callable:
            def __call__(self, a) -> str:
                return "From __call__"

        def from_partial(a, b):
            return b + a

        part = functools.partial(from_partial, b="From partial: ")

        btn.click(greet, i, o)
        btn1.click(goodbye, i, o)
        btn2.click(greet_me, i, o)
        btn3.click(say_goodbye, i, o)
        btn4.click(None, i, o)
        btn5.click(foo, i, o)
        btn6.click(foo2, i, o)
        btn7.click(Callable(), i, o)
        btn8.click(part, i, o)

    with closing(demo) as io:
        app, _, _ = io.launch(prevent_thread_lock=True)
        client = TestClient(app)
        assert client.post(
            f"{API_PREFIX}/api/greet", json={"data": ["freddy"], "session_hash": "foo"}
        ).json()["data"] == ["Hello freddy"]
        assert client.post(
            f"{API_PREFIX}/api/goodbye",
            json={"data": ["freddy"], "session_hash": "foo"},
        ).json()["data"] == ["Goodbye freddy"]
        assert client.post(
            f"{API_PREFIX}/api/greet_me",
            json={"data": ["freddy"], "session_hash": "foo"},
        ).json()["data"] == ["Hello"]
        assert client.post(
            f"{API_PREFIX}/api/Say__goodbye",
            json={"data": ["freddy"], "session_hash": "foo"},
        ).json()["data"] == ["Goodbye"]
        assert client.post(
            f"{API_PREFIX}/api/lambda", json={"data": ["freddy"], "session_hash": "foo"}
        ).json()["data"] == ["freddy"]
        assert client.post(
            f"{API_PREFIX}/api/foo-2", json={"data": ["freddy"], "session_hash": "foo"}
        ).json()["data"] == ["freddy foo"]
        assert client.post(
            f"{API_PREFIX}/api/Callable",
            json={"data": ["freddy"], "session_hash": "foo"},
        ).json()["data"] == ["From __call__"]
        assert client.post(
            f"{API_PREFIX}/api/partial",
            json={"data": ["freddy"], "session_hash": "foo"},
        ).json()["data"] == ["From partial: freddy"]
        with pytest.raises(FnIndexInferError):
            client.post(
                f"{API_PREFIX}/api/Say_goodbye",
                json={"data": ["freddy"], "session_hash": "foo"},
            )

    with connect(demo) as client:
        assert client.predict("freddy", api_name="/greet") == "Hello freddy"
        assert client.predict("freddy", api_name="/goodbye") == "Goodbye freddy"
        assert client.predict("freddy", api_name="/greet_me") == "Hello"
        assert client.predict("freddy", api_name="/Say__goodbye") == "Goodbye"


def test_component_server_endpoints(connect):
    here = os.path.dirname(os.path.abspath(__file__))
    with gr.Blocks() as demo:
        file_explorer = gr.FileExplorer(root_dir=here)

    with closing(demo) as io:
        app, _, _ = io.launch(prevent_thread_lock=True)
        client = TestClient(app)
        success_req = client.post(
            f"{API_PREFIX}/component_server/",
            json={
                "session_hash": "123",
                "component_id": file_explorer._id,
                "fn_name": "ls",
                "data": None,
            },
        )
        assert success_req.status_code == 200
        assert len(success_req.json()) > 0
        fail_req = client.post(
            f"{API_PREFIX}/component_server/",
            json={
                "session_hash": "123",
                "component_id": file_explorer._id,
                "fn_name": "preprocess",
                "data": None,
            },
        )
        assert fail_req.status_code == 404


@pytest.mark.parametrize(
    "request_url, route_path, root_path, expected_root_url",
    [
        (
            f"http://localhost:7860/{API_PREFIX}",
            f"{API_PREFIX}/",
            None,
            "http://localhost:7860",
        ),
        (
            f"http://localhost:7860/{API_PREFIX}/demo/test",
            f"{API_PREFIX}/demo/test",
            None,
            "http://localhost:7860",
        ),
        (
            f"http://localhost:7860/{API_PREFIX}/demo/test?query=1",
            f"{API_PREFIX}/demo/test",
            None,
            "http://localhost:7860",
        ),
        (
            f"http://localhost:7860/{API_PREFIX}/demo/test?query=1",
            f"{API_PREFIX}/demo/test/",
            "/gradio",
            "http://localhost:7860/gradio",
        ),
        (
            "http://localhost:7860/demo/test?query=1",
            "/demo/test",
            "/gradio/",
            "http://localhost:7860/gradio",
        ),
        (
            "https://localhost:7860/demo/test?query=1",
            "/demo/test",
            "/gradio/",
            "https://localhost:7860/gradio",
        ),
        (
            "https://www.gradio.app/playground/",
            f"{API_PREFIX}/",
            "/playground",
            "https://www.gradio.app/playground",
        ),
        (
            "https://www.gradio.app/playground/",
            f"{API_PREFIX}/",
            "http://www.gradio.app/",
            "http://www.gradio.app",
        ),
    ],
)
def test_get_root_url(
    request_url: str, route_path: str, root_path: str, expected_root_url: str
):
    scope = {
        "type": "http",
        "headers": [],
        "path": request_url,
    }
    request = Request(scope)
    assert get_root_url(request, route_path, root_path) == expected_root_url


@pytest.mark.parametrize(
    "headers, root_path, route_path, expected_root_url",
    [
        ({}, "/gradio/", "/", "http://gradio.app/gradio"),
        (
            {"x-forwarded-proto": "http"},
            "/gradio/",
            "/",
            "http://gradio.app/gradio",
        ),
        (
            {"x-forwarded-proto": "https"},
            "/gradio/",
            "/",
            "https://gradio.app/gradio",
        ),
        (
            {"x-forwarded-host": "gradio.dev"},
            "/gradio/",
            "/",
            "http://gradio.dev/gradio",
        ),
        (
            {"x-forwarded-host": "gradio.dev"},
            "/gradio/",
            "/config",
            "http://gradio.dev/gradio",
        ),
        (
            {"x-forwarded-host": "gradio.dev", "x-forwarded-proto": "https"},
            "/",
            "/",
            "https://gradio.dev",
        ),
        (
            {
                "x-forwarded-host": "gradio.dev,internal.gradio.dev",
                "x-forwarded-proto": "https,http",
            },
            "/",
            "/",
            "https://gradio.dev",
        ),
        (
            {"x-forwarded-host": "gradio.dev", "x-forwarded-proto": "https"},
            "http://google.com",
            "/",
            "http://google.com",
        ),
    ],
)
def test_get_root_url_headers(
    headers: dict[str, str], root_path: str, route_path: str, expected_root_url: str
):
    scope = {
        "type": "http",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        "path": "http://gradio.app",
    }
    request = Request(scope)
    assert get_root_url(request, route_path, root_path) == expected_root_url


class TestSimpleAPIRoutes:
    def get_demo(self):
        with Blocks() as demo:
            input = Textbox()
            output = Textbox()
            output2 = Textbox()

            def fn_1(x):
                return f"Hello, {x}!"

            def fn_2(x):
                for i in range(len(x)):
                    time.sleep(0.5)
                    yield f"Hello, {x[: i + 1]}!"
                if len(x) < 3:
                    raise ValueError("Small input")

            def fn_3():
                return "a", "b"

            btn1, btn2, btn3 = Button(), Button(), Button()
            btn1.click(fn_1, input, output, api_name="fn1")
            btn2.click(fn_2, input, output2, api_name="fn2")
            btn3.click(fn_3, None, [output, output2], api_name="fn3")
        return demo

    def test_simple_route_collects_a_result_under_the_callers_session_hash(self):
        # `/call` accepts a session hash of the caller's choosing, and the GET
        # that collects the result routinely arrives after the event has
        # finished. The route has to recover that hash from somewhere the
        # finished event no longer is.
        demo = self.get_demo()
        demo.launch(prevent_thread_lock=True)

        response = requests.post(
            f"{demo.local_api_url}call/fn1",
            json={"data": ["world"], "session_hash": "a-session-of-my-own"},
        )
        assert response.status_code == 200, "Failed to call fn1"
        event_id = response.json()["event_id"]

        time.sleep(2)  # fn1 is fast, so it is done well before the GET

        output = []
        response = requests.get(f"{demo.local_api_url}call/fn1/{event_id}", stream=True)
        for line in response.iter_lines():
            if line:
                output.append(line.decode("utf-8"))

        assert output == ["event: complete", 'data: ["Hello, world!"]']

    def test_successful_simple_route(self):
        demo = self.get_demo()
        demo.launch(prevent_thread_lock=True)

        response = requests.post(
            f"{demo.local_api_url}call/fn1", json={"data": ["world"]}
        )

        assert response.status_code == 200, "Failed to call fn1"
        response = response.json()
        event_id = response["event_id"]

        output = []
        response = requests.get(f"{demo.local_api_url}call/fn1/{event_id}", stream=True)

        for line in response.iter_lines():
            if line:
                output.append(line.decode("utf-8"))

        assert output == ["event: complete", 'data: ["Hello, world!"]']

        response = requests.post(f"{demo.local_api_url}call/fn3", json={"data": []})

        assert response.status_code == 200, "Failed to call fn3"
        response = response.json()
        event_id = response["event_id"]

        output = []
        response = requests.get(f"{demo.local_api_url}call/fn3/{event_id}", stream=True)

        for line in response.iter_lines():
            if line:
                output.append(line.decode("utf-8"))

        assert output == ["event: complete", 'data: ["a", "b"]']

    def test_generative_simple_route(self):
        demo = self.get_demo()
        demo.launch(prevent_thread_lock=True)

        response = requests.post(
            f"{demo.local_api_url}call/fn2", json={"data": ["world"]}
        )

        assert response.status_code == 200, "Failed to call fn2"
        response = response.json()
        event_id = response["event_id"]

        output = []
        response = requests.get(f"{demo.local_api_url}call/fn2/{event_id}", stream=True)

        for line in response.iter_lines():
            if line:
                output.append(line.decode("utf-8"))

        assert output == [
            "event: generating",
            'data: ["Hello, w!"]',
            "event: generating",
            'data: ["Hello, wo!"]',
            "event: generating",
            'data: ["Hello, wor!"]',
            "event: generating",
            'data: ["Hello, worl!"]',
            "event: generating",
            'data: ["Hello, world!"]',
            "event: complete",
            'data: ["Hello, world!"]',
        ]

        response = requests.post(f"{demo.local_api_url}call/fn2", json={"data": ["w"]})

        assert response.status_code == 200, "Failed to call fn2"
        response = response.json()
        event_id = response["event_id"]

        output = []
        response = requests.get(f"{demo.local_api_url}call/fn2/{event_id}", stream=True)

        for line in response.iter_lines():
            if line:
                output.append(line.decode("utf-8"))

        assert output == [
            "event: generating",
            'data: ["Hello, w!"]',
            "event: error",
            f"data: {json.dumps({'error': None})}",
        ]


class TestCurlEndpointWithFiles:
    @pytest.mark.serial
    def test_image_to_image(self):
        def invert(img):
            return 255 - img

        demo = gr.Interface(invert, gr.Image(), gr.Image(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            with open("test/test_files/bus.png", "rb") as f:
                upload_resp = requests.post(
                    f"{demo.local_api_url}upload", files={"files": f}
                )
            assert upload_resp.status_code == 200
            uploaded_path = upload_resp.json()[0]

            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={
                    "img": {
                        "path": uploaded_path,
                        "meta": {"_type": "gradio.FileData"},
                    }
                },
            )
            assert post_resp.status_code == 200
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))

            assert len(output) == 2
            assert output[0] == "event: complete"
            data = json.loads(output[1].removeprefix("data: "))
            assert isinstance(data, list) and len(data) == 1
            assert "url" in data[0]
        finally:
            demo.close()

    @pytest.mark.serial
    def test_text_to_image(self):
        def generate(prompt):
            return np.zeros((64, 64, 3), dtype=np.uint8)

        demo = gr.Interface(generate, gr.Textbox(), gr.Image(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={"prompt": "a cat"},
            )
            assert post_resp.status_code == 200
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))

            assert len(output) == 2
            assert output[0] == "event: complete"
            data = json.loads(output[1].removeprefix("data: "))
            assert isinstance(data, list) and len(data) == 1
            assert "url" in data[0]
        finally:
            demo.close()

    @pytest.mark.serial
    def test_image_to_image_exception_reported_in_sse(self):
        def fail_fn(img):
            raise ValueError("Image processing failed!")

        demo = gr.Interface(fail_fn, gr.Image(), gr.Image(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            with open("test/test_files/bus.png", "rb") as f:
                upload_resp = requests.post(
                    f"{demo.local_api_url}upload", files={"files": f}
                )
            uploaded_path = upload_resp.json()[0]

            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={
                    "img": {
                        "path": uploaded_path,
                        "meta": {"_type": "gradio.FileData"},
                    }
                },
            )
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))

            data = {"error": None}
            assert output[0] == "event: error"
            assert output[1] == f"data: {json.dumps(data)}"
        finally:
            demo.close()

    @pytest.mark.serial
    def test_text_to_image_exception_reported_in_sse(self):
        def fail_fn(prompt):
            raise RuntimeError("Generation exploded!")

        demo = gr.Interface(fail_fn, gr.Textbox(), gr.Image(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={"prompt": "a cat"},
            )
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))
            data = {"error": None}
            assert output[0] == "event: error"
            assert output[1] == f"data: {json.dumps(data)}"
        finally:
            demo.close()

    @pytest.mark.serial
    def test_gr_error_reported_in_sse(self):
        def fail_fn(prompt):
            raise gr.Error("Custom user-facing error message")

        demo = gr.Interface(fail_fn, gr.Textbox(), gr.Image(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={"prompt": "a cat"},
            )
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))
            data = {
                "error": "Custom user-facing error message",
                "duration": 10,
                "visible": True,
                "title": "Error",
            }
            assert output[0] == "event: error"
            assert output[1] == f"data: {json.dumps(data)}"
        finally:
            demo.close()

    @pytest.mark.serial
    def test_gr_error_reported_in_iterator_sse(self):
        def fail_fn(prompt):
            yield "Foo"
            raise gr.Error("Custom iterator message")
            yield "Bar"

        demo = gr.Interface(fail_fn, gr.Textbox(), gr.Textbox(), api_name="predict")
        demo.launch(prevent_thread_lock=True)
        try:
            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/predict",
                json={"prompt": "a cat"},
            )
            event_id = post_resp.json()["event_id"]

            output = []
            sse_resp = requests.get(
                f"{demo.local_api_url}call/predict/{event_id}", stream=True
            )
            for line in sse_resp.iter_lines():
                if line:
                    output.append(line.decode("utf-8"))
            data = {
                "error": "Custom iterator message",
                "duration": 10,
                "visible": True,
                "title": "Error",
            }
            assert output[-2] == "event: error"
            assert output[-1] == f"data: {json.dumps(data)}"
        finally:
            demo.close()


class TestCurlEndpointWithOAuthToken:
    @pytest.mark.serial
    def test_token_reaches_only_the_endpoint_that_takes_one(self):
        def report(oauth_token: gr.OAuthToken | None) -> str:
            return "none" if oauth_token is None else "token:" + oauth_token.token

        with gr.Blocks() as demo:
            out = gr.Textbox()
            gr.Button("Report").click(report, None, out, api_name="report")
            gr.Button("Echo").click(lambda: "echo", None, out, api_name="echo")
            named = gr.Textbox(value="orig", label="oauth_token")
            gr.Button("Named").click(
                lambda oauth_token: "param:" + oauth_token,
                named,
                out,
                api_name="named",
            )

        demo.launch(prevent_thread_lock=True)

        def call(api_name: str, payload: dict) -> str:
            post_resp = requests.post(
                f"{demo.local_api_url}call/v2/{api_name}", json=payload
            )
            assert post_resp.status_code == 200, post_resp.text
            event_id = post_resp.json()["event_id"]
            sse_resp = requests.get(
                f"{demo.local_api_url}call/{api_name}/{event_id}", stream=True
            )
            output = [line.decode("utf-8") for line in sse_resp.iter_lines() if line]
            return json.loads(output[-1].removeprefix("data: "))[0]

        try:
            assert call("report", {"oauth_token": "hf_abc"}) == "token:hf_abc"
            assert call("report", {}) == "none"
            # An endpoint that takes no token ignores one rather than erroring.
            assert call("echo", {"oauth_token": "hf_abc"}) == "echo"
            # The name is only reserved where the fn takes a token, so an
            # endpoint with a parameter of that name still receives its value.
            assert call("named", {"oauth_token": "MINE"}) == "param:MINE"
            assert call("named", {}) == "param:orig"
        finally:
            demo.close()


def test_compare_passwords_securely():
    password1 = "password"
    password2 = "pässword"
    assert compare_passwords_securely(password1, password1)
    assert not compare_passwords_securely(password1, password2)
    assert compare_passwords_securely(password2, password2)


@pytest.mark.parametrize(
    "string, expected",
    [
        ("http://localhost:7860/", True),
        ("https://localhost:7860/", True),
        ("ftp://localhost:7860/", True),
        ("smb://example.com", True),
        ("ipfs://QmTzQ1Nj5R9BzF1djVQv8gvzZxVkJb1vhrLcXL1QyJzZE", True),
        ("usr/local/bin", False),
        ("localhost:7860", False),
        ("localhost", False),
        ("C:/Users/username", False),
        ("//path", True),
        ("\\\\path", True),
        ("/usr/bin//test", False),
        ("/\\10.0.225.200/share", True),
        ("\\/10.0.225.200/share", True),
        ("/home//user", False),
        ("C:\\folder\\file", False),
    ],
)
def test_starts_with_protocol(string, expected):
    assert starts_with_protocol(string) == expected


def test_max_file_size_used_in_upload_route(connect):
    with gr.Blocks() as demo:
        gr.Markdown("Max file size demo")

    app, _, _ = demo.launch(prevent_thread_lock=True, max_file_size="1kb")
    test_client = TestClient(app)
    with open("test/test_files/cheetah1.jpg", "rb") as f:
        r = test_client.post(f"{API_PREFIX}/upload", files={"files": f})
        assert r.status_code == 413
    with open("test/test_files/alphabet.txt", "rb") as f:
        r = test_client.post(f"{API_PREFIX}/upload", files={"files": f})
        assert r.status_code == 200


def test_max_file_size_used_in_component_server_route(connect):
    with gr.Blocks() as demo:
        editor = gr.ImageEditor()

    app, _, _ = demo.launch(prevent_thread_lock=True, max_file_size="1kb")
    try:
        test_client = TestClient(app)
        data = {
            "session_hash": "123",
            "component_id": str(editor._id),
            "fn_name": "accept_blobs",
            "type": "background",
            "index": "null",
            "id": "abc",
        }
        r = test_client.post(
            f"{API_PREFIX}/component_server/",
            data=data,
            files={"blob": ("big.bin", b"x" * 2048, "application/octet-stream")},
        )
        assert r.status_code == 413
        r = test_client.post(
            f"{API_PREFIX}/component_server/",
            data=data,
            files={"blob": ("small.bin", b"x" * 8, "application/octet-stream")},
        )
        assert r.status_code == 200
    finally:
        demo.close()


def test_docs_url():
    with gr.Blocks() as demo:
        num = gr.Number(value=0)
        button = gr.Button()
        button.click(lambda n: n + 1, [num], [num])

    app, _, _ = demo.launch(
        app_kwargs={"docs_url": f"{API_PREFIX}/docs"}, prevent_thread_lock=True
    )
    try:
        test_client = TestClient(app)
        with test_client:
            r = test_client.get(f"{API_PREFIX}/docs")
            assert r.status_code == 200
    finally:
        demo.close()


def test_file_access():
    with gr.Blocks() as demo:
        gr.Markdown("Test")

    allowed_dir = (Path(tempfile.gettempdir()) / "test_file_access_dir").resolve()
    allowed_dir.mkdir(parents=True, exist_ok=True)
    allowed_file = Path(allowed_dir / "allowed.txt")
    allowed_file.touch()

    not_allowed_file = Path(tempfile.gettempdir()) / "not_allowed.txt"
    not_allowed_file.touch()

    app, _, _ = demo.launch(
        prevent_thread_lock=True,
        blocked_paths=["test/test_files"],
        allowed_paths=[str(allowed_dir)],
    )
    test_client = TestClient(app)
    try:
        with test_client:
            r = test_client.get(f"{API_PREFIX}/file={allowed_dir}/allowed.txt")
            assert r.status_code == 200
            r = test_client.get(f"{API_PREFIX}/file={allowed_dir}/../not_allowed.txt")
            assert r.status_code in [403, 404]  # 403 in Linux, 404 in Windows
            r = test_client.get(f"{API_PREFIX}/file=//test/test_files/cheetah1.jpg")
            assert r.status_code == 403
            r = test_client.get(f"{API_PREFIX}/file=test/test_files/cheetah1.jpg")
            assert r.status_code == 403
            r = test_client.get(f"{API_PREFIX}/file=//test/test_files/cheetah1.jpg")
            assert r.status_code == 403
            tmp = Path(tempfile.gettempdir()) / "upload_test.txt"
            tmp.write_text("Hello")
            with open(str(tmp), "rb") as f:
                files = {"files": ("..", f)}
                response = test_client.post(f"{API_PREFIX}/upload", files=files)
                assert response.status_code == 400
    finally:
        demo.close()
        not_allowed_file.unlink()
        allowed_file.unlink()


def test_bash_api_serialization():
    demo = gr.Interface(lambda x: x, "json", "json", api_name="predict")

    app, _, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(app)

    with test_client:
        submit = test_client.post(
            f"{API_PREFIX}/call/predict", json={"data": [{"a": 1}]}
        )
        event_id = submit.json()["event_id"]
        response = test_client.get(f"{API_PREFIX}/call/predict/{event_id}")
        assert response.status_code == 200
        assert "event: complete\ndata:" in response.text
        assert json.dumps({"a": 1}) in response.text


def test_bash_api_multiple_inputs_outputs():
    demo = gr.Interface(
        lambda x, y: (y, x),
        ["textbox", "number"],
        ["number", "textbox"],
        api_name="predict",
    )

    app, _, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(app)

    with test_client:
        submit = test_client.post(
            f"{API_PREFIX}/call/predict", json={"data": ["abc", 123]}
        )
        event_id = submit.json()["event_id"]
        response = test_client.get(f"{API_PREFIX}/call/predict/{event_id}")
        assert response.status_code == 200
        assert "event: complete\ndata:" in response.text
        assert json.dumps([123, "abc"]) in response.text


def test_bash_api_uses_session_hash_for_stateful_calls():
    def increment(message, button_value, count):
        count = (count or 0) + 1
        return f"{message}:{button_value}:{count}", count

    with gr.Blocks() as demo:
        textbox = gr.Textbox()
        button = gr.Button("Go")
        state = gr.State(0)
        output = gr.Textbox()
        textbox.submit(
            increment, [textbox, button, state], [output, state], api_name="predict"
        )

    app, _, _ = demo.queue().launch(prevent_thread_lock=True, _frontend=False)
    test_client = TestClient(app)

    try:
        with test_client:
            for message, expected in [
                ("first", "first:None:1"),
                ("second", "second:None:2"),
            ]:
                submit = test_client.post(
                    f"{API_PREFIX}/call/predict",
                    json={"data": [message], "session_hash": "stateful-session"},
                )
                event_id = submit.json()["event_id"]
                response = test_client.get(f"{API_PREFIX}/call/predict/{event_id}")
                assert response.status_code == 200
                assert "event: complete\ndata:" in response.text
                assert json.dumps([expected, None]) in response.text
    finally:
        demo.close()


def test_attacker_cannot_change_root_in_config(
    attacker_threads=1, victim_threads=10, max_attempts=30
):
    def attacker(url):
        """Simulates the attacker sending a request with a malicious header."""
        for _ in range(max_attempts):
            httpx.get(url + "config", headers={"X-Forwarded-Host": "evil"})

    def victim(url, results):
        """Simulates the victim making a normal request and checking the response."""
        for _ in range(max_attempts):
            res = httpx.get(url)
            config = json.loads(
                res.text.split("window.gradio_config =", 1)[1].split(";</script>", 1)[0]
            )
            if "evil" in config["root"]:
                results.append(True)
                return

        results.append(False)

    with gr.Blocks() as demo:
        i1 = gr.Image("test/test_files/cheetah1.jpg")
        t = gr.Textbox()
        i2 = gr.Image()
        t.change(lambda x: x, i1, i2)

    _, url, _ = demo.launch(prevent_thread_lock=True)

    threads = []
    results = []

    for _ in range(attacker_threads):
        t_attacker = Thread(target=attacker, args=(url,))
        threads.append(t_attacker)

    for _ in range(victim_threads):
        t_victim = Thread(
            target=victim,
            args=(
                url,
                results,
            ),
        )
        threads.append(t_victim)

    for t in threads:
        t.start()

    for t in threads:
        t.join()

    assert not any(results), "attacker was able to modify a victim's config root url"


def test_file_without_meta_key_not_moved():
    demo = gr.Interface(
        fn=lambda s: str(s),
        inputs=gr.File(type="binary"),
        outputs="textbox",
        api_name="predict",
    )

    app, _, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(app)
    try:
        with test_client:
            req = test_client.post(
                "gradio_api/run/predict",
                json={
                    "data": [
                        {
                            "path": "test/test_files/alphabet.txt",
                            "orig_name": "test.txt",
                            "size": 4,
                            "mime_type": "text/plain",
                        }
                    ]
                },
            )
            assert req.status_code == 500
    finally:
        demo.close()


def test_mount_gradio_app_args_match_launch_args():
    """Test that all arguments in Blocks.launch() are also valid in mount_gradio_app()."""
    # Get the parameters from both functions
    launch_params = inspect.signature(gr.Blocks.launch).parameters
    mount_params = inspect.signature(routes.mount_gradio_app).parameters

    # Parameters that are intentionally not included in mount_gradio_app
    exception_list = {
        "inline",
        "inbrowser",
        "prevent_thread_lock",
        "debug",
        "quiet",
        "height",
        "width",
        "ssl_keyfile",
        "ssl_certfile",
        "ssl_keyfile_password",
        "ssl_verify",
        "share",
        "share_server_address",
        "share_server_protocol",
        "share_server_tls_certificate",
        "state_session_capacity",
        "_frontend",
        "self",
        "strict_cors",
        "max_threads",
        "i18n",
        "_app",
        "num_workers",
    }

    missing_params = []
    for param_name in launch_params:
        if param_name not in exception_list and param_name not in mount_params:
            missing_params.append(param_name)

    assert not missing_params, (
        f"Parameters in launch() but missing in mount_gradio_app(): {missing_params}"
    )


@pytest.mark.parametrize(
    "server, path",
    [
        # ASGI HTTP Connection Scope. Ref: https://asgi.readthedocs.io/en/latest/specs/www.html#http-connection-scopeg
        (
            None,  # 'server' is optional. Requests from Gradio-Lite will be this case.
            f"{API_PREFIX}/queue/join",
        ),
        (("localhost", 7860), f"{API_PREFIX}/queue/join"),
        (
            ("localhost", 7860),
            f"{API_PREFIX}/queue/join?__theme=dark",  # With query params.
        ),
        (
            ("localhost", 7860),
            f"{API_PREFIX}/queue/join?foo=bar&__theme=dark",  # With multiple query params.
        ),
        (
            None,
            f"http://localhost:7860{API_PREFIX}/queue/join?__theme=dark",  # Putting the server in the path may be invalid but we test it anyway.
        ),
    ],
)
def test_get_api_call_path_queue_join(server, path):
    scope = {"type": "http", "headers": [], "server": server, "path": path}
    request = Request(scope)

    path = get_api_call_path(request)
    assert path == f"{API_PREFIX}/queue/join"


@pytest.mark.parametrize(
    "server, path, expected",
    [
        (
            ("localhost", 7860),
            f"{API_PREFIX}/call/predict",
            f"{API_PREFIX}/call/predict",
        ),
        (
            None,
            f"http://localhost:7860{API_PREFIX}/call/predict",
            f"{API_PREFIX}/call/predict",
        ),
        (
            ("localhost", 7860),
            f"{API_PREFIX}/call/custom_function/with/extra/parts",
            f"{API_PREFIX}/call/custom_function/with/extra/parts",
        ),
        (
            None,
            f"http://localhost:7860{API_PREFIX}/call/custom_function/with/extra/parts",
            f"{API_PREFIX}/call/custom_function/with/extra/parts",
        ),
        (  # Query params are ignored.
            ("localhost", 7860),
            f"{API_PREFIX}/call/custom_function/with/extra/parts?__theme=light",
            f"{API_PREFIX}/call/custom_function/with/extra/parts",
        ),
        (  # Query params are ignored.
            None,
            f"http://localhost:7860{API_PREFIX}/call/custom_function/with/extra/parts?__theme=light",
            f"{API_PREFIX}/call/custom_function/with/extra/parts",
        ),
    ],
)
def test_get_api_call_path_generic_call(server, path, expected):
    scope = {"type": "http", "headers": [], "server": server, "path": path}
    request = Request(scope)
    path = get_api_call_path(request)
    assert path == expected


@pytest.mark.parametrize(
    "headers, server, route_path, expected_origin",
    [
        (
            {},
            ("localhost", 7860),
            "/gradio_api/predict",
            httpx.URL("http://localhost:7860"),
        ),
        (
            {"x-forwarded-host": "example.com"},
            ("localhost", 7860),
            "/gradio_api/predict",
            httpx.URL("http://example.com"),
        ),
        (
            {"x-forwarded-host": "example.com", "x-forwarded-proto": "https"},
            ("localhost", 7860),
            "/gradio_api/predict",
            httpx.URL("https://example.com"),
        ),
        (
            {
                "x-forwarded-host": "example.com,internal.example.com",
                "x-forwarded-proto": "https,http",
            },
            ("localhost", 7860),
            "/gradio_api/predict",
            httpx.URL("https://example.com"),
        ),
    ],
)
def test_get_request_origin_with_headers(headers, server, route_path, expected_origin):
    scope = {
        "type": "http",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        "server": server,
        "path": route_path,
    }
    request = Request(scope)
    origin = get_request_origin(request, route_path)
    assert origin == expected_origin


@pytest.mark.skipif(
    sys.platform == "win32", reason="Skipped on Windows due to port conflicts"
)
def test_deep_link_unique_per_session():
    import requests
    from gradio_client import Client

    with gr.Blocks() as demo:
        text = gr.Textbox()
        out = gr.Textbox(label="output")
        gr.DeepLinkButton()
        text.submit(fn=lambda x: gr.Textbox(x, lines=int(x)), inputs=text, outputs=out)

    _, url, _ = demo.launch(prevent_thread_lock=True)
    client_1 = Client(url)
    client_2 = Client(url)
    _ = client_1.predict(x="9", api_name="/lambda_1")
    _ = client_2.predict(x="6", api_name="/lambda_1")

    link_1 = requests.get(
        f"{url}/gradio_api/deep_link?session_hash={client_1.session_hash}"
    ).text
    link_2 = requests.get(
        f"{url}/gradio_api/deep_link?session_hash={client_2.session_hash}"
    ).text

    config_1 = requests.get(f"{url}/config?deep_link={link_1[1:-1]}").json()
    config_2 = requests.get(f"{url}/config?deep_link={link_2[1:-1]}").json()
    verified_configs = [False, False]
    for i, config in enumerate([config_1, config_2]):
        for component in config["components"]:
            if component["props"].get("label", "") == "output":
                number = 9
                if i == 1:
                    number = 6
                verified_configs[i] = component["props"][
                    "lines"
                ] == number and component["props"]["value"][0] == str(number)

    assert all(verified_configs)


def test_server_fn_passes_request():
    import requests

    from gradio.components.base import server

    def get_url(self, request: gr.Request):
        return request.url

    tb = gr.Textbox()
    tb.get_url = server(get_url)  # type: ignore

    iface = gr.Interface(lambda x: f"Hello {x}", inputs=tb, outputs="code")
    component_id = None
    for component in iface.config["components"]:
        if component["type"] == "textbox":  # type: ignore
            component_id = component["id"]  # type: ignore
            break

    assert component_id
    _, local_url, _ = iface.launch(prevent_thread_lock=True)
    print(local_url)

    form_data = {
        "session_hash": "foo",
        "component_id": component_id,
        "fn_name": "get_url",
        "data": json.dumps({"foo": "bar"}),
    }
    response = requests.post(f"{local_url}/gradio_api/component_server", json=form_data)
    assert response.status_code == 200
    assert response.json()["_url"].endswith("/gradio_api/component_server")


def test_server_fn_forwards_x_ip_token_via_local_context():
    """/component_server must set LocalContext.request so gradio_client.Client
    can forward the caller's x-ip-token to downstream ZeroGPU Spaces."""
    import requests

    from gradio.components.base import server
    from gradio.context import LocalContext

    def get_ip_token(self, _data):
        req = LocalContext.request.get(None)
        return req.headers.get("x-ip-token") if req else None

    tb = gr.Textbox()
    tb.get_ip_token = server(get_ip_token)  # type: ignore
    iface = gr.Interface(lambda x: x, inputs=tb, outputs="text")
    component_id = next(
        c["id"]
        for c in iface.config["components"]
        if c["type"] == "textbox"  # type: ignore
    )
    _, local_url, _ = iface.launch(prevent_thread_lock=True)
    response = requests.post(
        f"{local_url}/gradio_api/component_server",
        json={
            "session_hash": "foo",
            "component_id": component_id,
            "fn_name": "get_ip_token",
            "data": json.dumps({}),
        },
        headers={"x-ip-token": "test-token"},
    )
    assert response.status_code == 200
    assert response.json() == "test-token"


def test_slugify():
    items = (
        ("Hello, World!", "hello-world"),
        ("spam & eggs", "spam-eggs"),
        (" multiple---dash and  space ", "multiple-dash-and-space"),
        ("\t whitespace-in-value \n", "whitespace-in-value"),
        ("underscore_in-value", "underscore_in-value"),
        ("__strip__underscore-value___", "strip__underscore-value"),
        ("--strip-dash-value---", "strip-dash-value"),
        ("__strip-mixed-value---", "strip-mixed-value"),
        ("_ -strip-mixed-value _-", "strip-mixed-value"),
    )
    for value, expected_output in items:
        assert slugify(value) == expected_output


def test_json_postprocessing_with_queue_false(connect):
    with gr.Blocks() as demo:
        d = gr.Button()
        j = gr.JSON()

        d.click(
            lambda: {"epochs": 20, "learning_rate": 0.001, "batch_size": 32},
            None,
            j,
            queue=False,
        )

    with connect(demo) as client:
        output = client.predict(api_name="/lambda")
        assert output == {"epochs": 20, "learning_rate": 0.001, "batch_size": 32}


class TestOAuthSecurity:
    def test_oauth_redirect_preserves_retry_count(self, monkeypatch):
        monkeypatch.setenv("SPACE_HOST", "space.hf.space")
        scope = {
            "type": "http",
            "method": "GET",
            "headers": [],
            "query_string": b"_nb_redirects=2&_target_url=%2Fapp",
        }

        redirect_uri = _generate_redirect_uri(Request(scope))

        assert parse_qs(urlparse(redirect_uri).query) == {
            "_nb_redirects": ["2"],
            "_target_url": ["/app"],
        }

    def test_mismatching_oauth_state_clears_stale_session_cookie(self, monkeypatch):
        class FakeHuggingFaceOAuth:
            async def authorize_redirect(self, request, redirect_uri):
                return RedirectResponse(redirect_uri)

            async def authorize_access_token(self, request):
                assert request.cookies["session"] == "stale-invalid-cookie"
                assert not request.session
                raise MismatchingStateError()

        class FakeOAuth:
            def __init__(self):
                self.huggingface = FakeHuggingFaceOAuth()

            def register(self, **kwargs):
                pass

        monkeypatch.setattr("authlib.integrations.starlette_client.OAuth", FakeOAuth)
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_ID", "client")
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_SECRET", "secret")
        monkeypatch.setattr(oauth, "OAUTH_SCOPES", "openid")
        monkeypatch.setattr(oauth, "OPENID_PROVIDER_URL", "https://huggingface.co")

        app = FastAPI()
        oauth._add_oauth_routes(app)
        app.add_middleware(
            SessionMiddleware,  # type: ignore
            secret_key="secret",
            https_only=True,
        )

        with TestClient(app, base_url="https://space.hf.space") as client:
            client.cookies.set(
                "session", "stale-invalid-cookie", domain="space.hf.space"
            )
            response = client.get(
                "/login/callback?_target_url=/app", follow_redirects=False
            )

            monkeypatch.setenv("SPACE_HOST", "space.hf.space, custom.example")
            client.cookies.set(
                "session", "stale-invalid-cookie", domain="space.hf.space"
            )
            external_response = client.get(
                "/login/callback?_nb_redirects=3&_target_url=/app",
                follow_redirects=False,
            )

        assert response.headers["location"] == (
            "/login/huggingface?_nb_redirects=1&_target_url=%2Fapp"
        )
        assert 'session=""' in response.headers["set-cookie"]
        assert "Max-Age=0" in response.headers["set-cookie"]
        assert external_response.headers["location"] == (
            "https://space.hf.space/login/huggingface?"
            "_nb_redirects=4&_target_url=%2Fapp"
        )

    def test_mismatching_oauth_state_preserves_existing_login(self, monkeypatch):
        oauth_info = {"access_token": "valid"}

        class FakeHuggingFaceOAuth:
            async def authorize_redirect(self, request, redirect_uri):
                return RedirectResponse(redirect_uri)

            async def authorize_access_token(self, request):
                assert request.session["oauth_info"] == oauth_info
                raise MismatchingStateError()

        class FakeOAuth:
            def __init__(self):
                self.huggingface = FakeHuggingFaceOAuth()

            def register(self, **kwargs):
                pass

        monkeypatch.setattr("authlib.integrations.starlette_client.OAuth", FakeOAuth)
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_ID", "client")
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_SECRET", "secret")
        monkeypatch.setattr(oauth, "OAUTH_SCOPES", "openid")
        monkeypatch.setattr(oauth, "OPENID_PROVIDER_URL", "https://huggingface.co")

        app = FastAPI()

        @app.get("/seed-session")
        async def seed_session(request: Request):
            request.session["oauth_info"] = oauth_info
            request.session["_state_huggingface_stale"] = {"state": "stale"}
            return {}

        @app.get("/session")
        async def get_session(request: Request):
            return request.session

        oauth._add_oauth_routes(app)
        app.add_middleware(
            SessionMiddleware,  # type: ignore
            secret_key="secret",
            https_only=True,
        )

        with TestClient(app, base_url="https://space.hf.space") as client:
            client.get("/seed-session")
            response = client.get("/login/callback", follow_redirects=False)
            session = client.get("/session").json()

        assert "Max-Age=0" not in response.headers["set-cookie"]
        assert session == {"oauth_info": oauth_info}

    def test_mismatching_oauth_state_preserves_unrelated_session_data(
        self, monkeypatch
    ):
        preferences = {"theme": "dark"}

        class FakeHuggingFaceOAuth:
            async def authorize_redirect(self, request, redirect_uri):
                return RedirectResponse(redirect_uri)

            async def authorize_access_token(self, request):
                assert request.session["preferences"] == preferences
                raise MismatchingStateError()

        class FakeOAuth:
            def __init__(self):
                self.huggingface = FakeHuggingFaceOAuth()

            def register(self, **kwargs):
                pass

        monkeypatch.setattr("authlib.integrations.starlette_client.OAuth", FakeOAuth)
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_ID", "client")
        monkeypatch.setattr(oauth, "OAUTH_CLIENT_SECRET", "secret")
        monkeypatch.setattr(oauth, "OAUTH_SCOPES", "openid")
        monkeypatch.setattr(oauth, "OPENID_PROVIDER_URL", "https://huggingface.co")

        app = FastAPI()

        @app.get("/seed-session")
        async def seed_session(request: Request):
            request.session["preferences"] = preferences
            request.session["_state_huggingface_stale"] = {"state": "stale"}
            return {}

        @app.get("/session")
        async def get_session(request: Request):
            return request.session

        oauth._add_oauth_routes(app)
        app.add_middleware(
            SessionMiddleware,  # type: ignore
            secret_key="secret",
            https_only=True,
        )

        with TestClient(app, base_url="https://space.hf.space") as client:
            client.get("/seed-session")
            response = client.get("/login/callback", follow_redirects=False)
            session = client.get("/session").json()

        assert "Max-Age=0" not in response.headers["set-cookie"]
        assert session == {"preferences": preferences}

    def test_redirect_to_target_blocks_external_urls(self):
        """_redirect_to_target should strip scheme/host to prevent open redirects."""
        scope = {
            "type": "http",
            "method": "GET",
            "headers": [],
        }

        # External URL should be stripped to just the path
        scope["query_string"] = b"_target_url=https://evil.com/steal"
        request = Request(scope)
        response = _redirect_to_target(request)
        assert response.headers["location"] == "/steal"

        # Protocol-relative URL should be stripped
        scope["query_string"] = b"_target_url=//evil.com/steal"
        request = Request(scope)
        response = _redirect_to_target(request)
        assert response.headers["location"] == "/steal"

        # Relative path should pass through unchanged
        scope["query_string"] = b"_target_url=/my-page%3Ffoo%3Dbar"
        request = Request(scope)
        response = _redirect_to_target(request)
        location = response.headers["location"]
        assert location == "/my-page?foo=bar"

        # Default target when no _target_url
        scope["query_string"] = b""
        request = Request(scope)
        response = _redirect_to_target(request)
        assert response.headers["location"] == "/"

    def test_redirect_to_target_blocks_multi_slash_bypass(self):
        """Regression for GHSA-vwgg-rgg9-xx9q: urlparse keeps 4+ leading
        slashes in `.path`, so `////evil.com` must not be echoed as the
        scheme-relative `//evil.com` (which browsers resolve to an external
        host), bypassing the CVE-2026-28415 fix. Backslashes are treated the
        same way by browsers and must also be collapsed."""
        scope = {"type": "http", "method": "GET", "headers": []}

        # Each hostile target must resolve to a same-origin path: a single
        # leading slash, never "//host" or "/\host".
        hostile_to_expected = {
            b"_target_url=////evil.com/foo": "/evil.com/foo",
            b"_target_url=//////evil.com/foo": "/evil.com/foo",
            b"_target_url=/%5Cevil.com": "/evil.com",  # /\evil.com
        }
        for query_string, expected in hostile_to_expected.items():
            scope["query_string"] = query_string
            location = _redirect_to_target(Request(scope)).headers["location"]
            assert location == expected
            assert location.startswith("/")
            assert not location.startswith(("//", "/\\"))

    def test_mocked_oauth_does_not_leak_real_token(self):
        """_get_mocked_oauth_info should return a dummy token, not the real HF token."""
        from unittest.mock import patch

        from gradio.oauth import _get_mocked_oauth_info

        with (
            patch("gradio.oauth.get_token", return_value="hf_real_secret_token"),
            patch(
                "gradio.oauth.whoami",
                return_value={
                    "type": "user",
                    "fullname": "Test User",
                    "name": "testuser",
                    "avatarUrl": "https://huggingface.co/avatar.png",
                },
            ),
        ):
            info = _get_mocked_oauth_info()
            assert info["access_token"] != "hf_real_secret_token"
            assert info["access_token"] == "mock-oauth-token-for-local-dev"


@pytest.mark.requires_ffmpeg
@pytest.mark.parametrize("event_id", [None, "not-a-queue-job"])
def test_a_direct_run_call_returns_the_whole_first_chunk(event_id):
    """The run route takes a generator's first yield and drops the rest, so
    the stream it hands back has to carry that one chunk in full. An event id
    is the queue's to mint, so one in the body cannot make the run look
    continuable and leave its iterator and encoder held for good."""
    sample_rate, chunk_samples = 16000, 4000

    def stream():
        yield sample_rate, np.zeros(chunk_samples, dtype=np.int16)
        yield sample_rate, np.zeros(chunk_samples, dtype=np.int16)

    with gr.Blocks() as demo:
        audio = gr.Audio(streaming=True)
        gr.Button().click(stream, outputs=audio, api_name="stream")
    app, _, _ = demo.launch(prevent_thread_lock=True)
    try:
        client = TestClient(app)
        body = {"data": [], "session_hash": "direct", "event_id": event_id}
        response = client.post("/gradio_api/run/stream", json=body)
        assert response.status_code == 200
        assert not app.iterators
        url = response.json()["data"][0]["url"]
        playlist = client.get(url).text
        assert "#EXT-X-ENDLIST" in playlist
        names = [
            line for line in playlist.splitlines() if line and not line.startswith("#")
        ]
        base = url.rsplit("/", 1)[0]
        data = b"".join(client.get(f"{base}/{name}").content for name in names)
        frames, _ = parse_adts_frames(data)
        # one per 1024 samples of the chunk, plus the stream's priming frame
        assert len(frames) >= math.ceil(chunk_samples / 1024)
    finally:
        demo.close()


@pytest.mark.requires_ffmpeg
def test_a_failed_flush_still_ends_the_runs_other_streams(monkeypatch):
    """Each stream has to be ended even when an earlier one's flush raises, or
    its playlist never gets an #EXT-X-ENDLIST and its encoder is never freed."""

    def stream():
        chunk = (16000, np.zeros(4000, dtype=np.int16))
        yield chunk, chunk

    with gr.Blocks() as demo:
        first = gr.Audio(streaming=True)
        second = gr.Audio(streaming=True)
        gr.Button().click(stream, outputs=[first, second], api_name="stream")

    async def failing_flush(self, output_id):  # noqa: ARG001
        raise RuntimeError("flush failed")

    monkeypatch.setattr(gr.Audio, "flush_stream_output", failing_flush)
    app, _, _ = demo.launch(prevent_thread_lock=True)
    try:
        response = TestClient(app).post(
            "/gradio_api/run/stream", json={"data": [], "session_hash": "direct"}
        )
        assert response.status_code == 500
        runs = demo.pending_streams.get("direct") or {}
        streams = next(iter(runs.values()))
        assert [stream.ended for stream in streams.values()] == [True, True]
        assert "direct" not in demo.pending_diff_streams
    finally:
        demo.close()


def test_requests_from_other_sites_are_logged_out():
    """Other origins may call the app, and browsers send the visitor's login
    cookies along, so those requests must be treated as logged out unless the
    origin is trusted."""
    demo = gr.Interface(lambda x: x, "text", "text")
    demo.auth = [("admin", "password")]
    demo.auth_message = None
    app = routes.App.create_app(demo, trusted_origins=["https://*.partner.example"])
    with TestClient(app, base_url="https://app.example") as client:
        client.post("/login", data={"username": "admin", "password": "password"})

        def user(method="GET", **headers):
            r = client.request(method, "/gradio_api/user", headers=headers)
            return r.json() if r.status_code == 200 else r.status_code

        other = {"Origin": "https://evil.example"}
        assert user() == "admin"  # not a browser
        assert user(**{"Sec-Fetch-Site": "same-origin"}) == "admin"
        assert user(**{"Sec-Fetch-Site": "cross-site"}, **other) is None
        # A sibling subdomain is another origin too.
        assert user(**{"Sec-Fetch-Site": "same-site"}) is None
        # Browsers that send no Sec-Fetch-Site: Origin is compared with Host, or
        # with X-Forwarded-Host when a proxy replaced Host.
        assert user(Origin="https://app.example") == "admin"
        assert user(**other) is None
        # The app's plain-HTTP origin is not the app.
        assert user(Origin="http://app.example") is None
        proxied = {"Host": "127.0.0.1:7860", "X-Forwarded-Host": "app.example"}
        assert user(Origin="https://app.example", **proxied) == "admin"
        assert user(**other, **proxied) is None
        # Another site's page cannot send X-Forwarded-Host: the preflight refuses it.
        preflight = client.options(
            "/gradio_api/user",
            headers={
                **other,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "content-type, x-forwarded-host",
            },
        )
        assert preflight.headers["access-control-allow-headers"] == "content-type"
        # Following a link to the app, or loading it in an iframe, keeps the login.
        navigation = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
        assert user(**navigation) == "admin"
        assert (
            user(
                **{"Sec-Fetch-Site": "cross-site"},
                Origin="https://docs.partner.example",
            )
            == "admin"
        )


def test_origins_the_apps_own_cors_allows_credentials_for_are_trusted():
    """A gr.Server (or the app Gradio is mounted in) that already allow-lists a
    frontend on another origin with CORSMiddleware keeps working."""
    from starlette.middleware.cors import CORSMiddleware

    server = gr.Server()
    server.add_middleware(
        CORSMiddleware,  # type: ignore
        allow_origins=["https://frontend.example"],
        allow_credentials=True,
    )

    @server.get("/me")
    def me(request: Request):
        return request.cookies.get("who")

    app = routes.App.create_app(gr.Blocks(), app=server)
    with TestClient(app, base_url="https://api.example") as client:
        client.cookies.set("who", "alice")
        cross_site = {"Sec-Fetch-Site": "cross-site"}
        allowed = client.get(
            "/me", headers={**cross_site, "Origin": "https://frontend.example"}
        )
        other = client.get(
            "/me", headers={**cross_site, "Origin": "https://evil.example"}
        )
    assert allowed.json() == "alice"
    assert other.json() is None


def test_a_parent_apps_session_is_not_used_for_requests_from_other_sites():
    """Mounted in an app with its own SessionMiddleware, the session is read
    before Gradio sees the request, so dropping the cookie is not enough. Nor
    may a parent CORS policy that lets any origin send X-Forwarded-Host be a
    way to pass for the app's own pages."""
    from starlette.middleware.cors import CORSMiddleware
    from starlette.middleware.sessions import SessionMiddleware

    parent = FastAPI()
    parent.add_middleware(SessionMiddleware, secret_key="test")  # type: ignore
    parent.add_middleware(
        CORSMiddleware,  # type: ignore
        allow_origins=["*"],
        allow_credentials=True,
        allow_headers=["*"],
    )

    @parent.get("/login")
    def login(request: Request):
        request.session["user"] = "alice"

    app = gr.mount_gradio_app(
        parent,
        gr.Interface(lambda x: x, "text", "text"),
        path="/gradio",
        auth_dependency=lambda request: request.session.get("user"),
    )
    with TestClient(app, base_url="http://app.example") as client:
        client.get("/login")

        def user(**headers):
            r = client.get("/gradio/gradio_api/user", headers=headers)
            return r.json() if r.status_code == 200 else r.status_code

        assert user(Origin="http://app.example") == "alice"
        assert user(Origin="http://evil.example") != "alice"
        spoofed = {"X-Forwarded-Host": "evil.example"}
        assert user(Origin="http://evil.example", **spoofed) != "alice"
        # The parent's own session cookie is left alone.
        assert user(Origin="http://app.example") == "alice"


def test_cross_origin_requests_do_not_inherit_parent_request_state():
    parent = FastAPI()

    @parent.middleware("http")
    async def identify(request: Request, call_next):
        request.state.username = request.cookies.get("username")
        response = await call_next(request)
        assert request.state.username == "alice"
        return response

    app = gr.mount_gradio_app(
        parent,
        gr.Blocks(),
        path="/gradio",
        auth_dependency=lambda request: getattr(request.state, "username", None),
    )
    with TestClient(app, base_url="https://app.example") as client:
        client.cookies.set("username", "alice")
        path = "/gradio/gradio_api/user"
        assert (
            client.get(path, headers={"Origin": "https://app.example"}).json()
            == "alice"
        )
        assert (
            client.get(path, headers={"Origin": "https://other.example"}).json()
            != "alice"
        )
