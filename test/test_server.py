import inspect
import re
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from urllib.parse import urljoin

import httpx2
import pytest
from fastapi import Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from gradio_client import Client

import gradio as gr
from gradio.route_utils import API_PREFIX


class TestServer:
    def test_server_launch_merges_lifespan_into_request_state(self):
        @asynccontextmanager
        async def lifespan(_):
            yield {"hello": "world"}

        server = gr.Server()

        @server.get("/state-check")
        def state_check(request: Request):
            return PlainTextResponse(request.state.hello)

        @server.api(name="echo")
        def echo(x: str) -> str:
            return x

        app, _, _ = server.launch(
            app_kwargs={"lifespan": lifespan}, prevent_thread_lock=True
        )
        try:
            with TestClient(app) as client:
                assert client.get("/state-check").text.strip() == "world"
        finally:
            gr.close_all()

    def test_server_launch_queue_and_api_predict(self):
        server = gr.Server()

        @server.api(name="echo")
        def echo(x: str) -> str:
            return x

        app, local_url, _ = server.launch(prevent_thread_lock=True)
        try:
            with TestClient(app) as client:
                status = client.get(f"{API_PREFIX}/queue/status")
                assert status.status_code == 200
                assert "queue_size" in status.json()

            client_g = Client(local_url)
            try:
                assert client_g.predict("hi", api_name="/echo") == "hi"
            finally:
                client_g.close()
        finally:
            gr.close_all()

    def test_server_stream_can_resume_with_python_client(self):
        server = gr.Server()

        @server.api(name="count")
        def count(limit: int) -> Iterator[str]:
            for value in range(limit):
                time.sleep(0.02)
                yield str(value)

        app, local_url, _ = server.launch(prevent_thread_lock=True)
        session_hash = "server-resume-session"
        try:
            with TestClient(app) as test_client:
                response = test_client.post(
                    f"{API_PREFIX}/queue/join",
                    json={
                        "data": [3],
                        "fn_index": 0,
                        "event_data": None,
                        "session_hash": session_hash,
                        "trigger_id": None,
                    },
                )
                event_id = response.json()["event_id"]

            client = Client(local_url)
            try:
                job = client.resume_jobs(
                    [{"event_id": event_id, "fn_index": 0}],
                    session_hash=session_hash,
                )[0]
                deadline = time.monotonic() + 5
                while not job.done() and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert job.done()
                assert job.outputs() == ["0", "1", "2"]
            finally:
                client.close()
        finally:
            gr.close_all()

    def test_server_api_generator_can_skip_an_output(self):
        server = gr.Server()

        @server.api(name="count")
        def count(limit: int) -> Iterator[str]:
            yield "0"
            yield gr.skip()
            yield "1"

        _, local_url, _ = server.launch(prevent_thread_lock=True)
        try:
            client = Client(local_url)
            try:
                assert client.predict(2, api_name="/count") == "1"
            finally:
                client.close()
        finally:
            gr.close_all()

    def test_server_api_taking_an_oauth_token_gets_the_callers_token_without_login(
        self, monkeypatch
    ):
        # An API caller passes its token with Client(oauth_token=...), so the
        # app needs no sign-in: it must start without gradio[oauth], an HF
        # login on the machine, or `hf_oauth: true` on a Space
        from gradio import oauth

        def no_login():
            raise ValueError("Your machine must be logged in to HF")

        monkeypatch.setattr(oauth, "_get_mocked_oauth_info", no_login)
        server = gr.Server()

        @server.api(name="report")
        def report(token: gr.OAuthToken | None) -> str:
            return token.token if token else "none"

        app, local_url, _ = server.launch(prevent_thread_lock=True, executor="thread")
        try:
            with TestClient(app) as client:
                login = client.get("/login/huggingface", follow_redirects=False)
            assert login.status_code == 404
            client = Client(local_url, oauth_token="caller-token")
            try:
                assert client.predict(api_name="/report") == "caller-token"
            finally:
                client.close()
        finally:
            gr.close_all()

    def test_server_launch_enables_mcp(self):
        server = gr.Server()

        @server.api(name="double")
        def double(word: str) -> str:
            """
            Doubles the input word.

            Parameters:
                word: The word to double
            Returns:
                The doubled word
            """
            return word * 2

        app, _, _ = server.launch(prevent_thread_lock=True, mcp_server=True)
        try:
            blocks = app.get_blocks()
            if mcp_error := getattr(blocks, "mcp_error", None):
                pytest.skip(mcp_error)
            assert blocks.mcp_server is True
            assert blocks.mcp_server_obj is not None
        finally:
            gr.close_all()

    def test_server_api_appears_in_gradio_api_info(self):
        server = gr.Server()

        @server.api(name="named_echo")
        def named_echo(msg: str) -> str:
            return msg

        app, _, _ = server.launch(prevent_thread_lock=True)
        try:
            with TestClient(app) as client:
                info = client.get(f"{API_PREFIX}/info").json()
            assert "/named_echo" in info.get("named_endpoints", {})
        finally:
            gr.close_all()


def test_server_launch_args_match_blocks_launch():
    launch_params = inspect.signature(gr.Blocks.launch).parameters
    server_params = inspect.signature(gr.Server.launch).parameters

    exception_list = {"self", "_app"}
    missing_params = []
    for param_name in launch_params:
        if param_name not in exception_list and param_name not in server_params:
            missing_params.append(param_name)

    assert not missing_params, (
        f"Parameters in Blocks.launch() but missing in Server.launch(): {missing_params}"
    )

    extra_params = []
    for param_name in server_params:
        if param_name not in launch_params and param_name != "self":
            extra_params.append(param_name)

    assert not extra_params, (
        f"Parameters in Server.launch() but not in Blocks.launch(): {extra_params}"
    )


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_static_files_mounted_at_root_leave_gradio_routes(tmp_path, executor):
    (tmp_path / "index.html").write_text("<h1>home</h1>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("// app")
    app = gr.Server()

    @app.api(name="echo")
    def echo(x: str) -> str:
        return x

    app.mount("/", StaticFiles(directory=tmp_path, html=True))
    _, url, _ = app.launch(executor=executor, prevent_thread_lock=True)
    try:
        assert httpx2.get(url).text == "<h1>home</h1>"
        assert httpx2.get(url + "assets/app.js").text == "// app"
        # The Runs page must load Gradio's own bundle even when the app
        # serves its frontend (including an assets directory) at the root.
        for suffix in ("runs", "runs/"):
            history = urljoin(url, f"{API_PREFIX}/{suffix}")
            html = httpx2.get(history).text
            base = re.search(r'<base href="([^"]+)"', html)
            script = re.search(r'src="(\./assets/[^"]+\.js)"', html)
            assert base and script
            asset = urljoin(urljoin(history, base[1]), script[1])
            assert httpx2.get(asset).status_code == 200
        assert httpx2.get(url + "missing").status_code == 404
        # Gradio's own pages, such as the run history page, load their scripts
        # from /assets, which fall through to Gradio when the app has no such file.
        runs_page = httpx2.get(url + "gradio_api/runs").text
        script = re.search(r'src="\./(assets/[^"]+\.js)"', runs_page)
        assert script, runs_page
        assert httpx2.get(url + script.group(1)).status_code == 200
        assert httpx2.get(url + "assets/missing.js").status_code == 404
        assert "components" in httpx2.get(url + "config").json()
        assert Client(url, verbose=False).predict("hi", api_name="/echo") == "hi"
    finally:
        app.get_blocks().close()


def test_mounts_that_hide_gradio_routes_raise(tmp_path):
    (tmp_path / "config").mkdir()
    app = gr.Server()
    app.mount("/", StaticFiles(directory=tmp_path, html=True))
    with pytest.raises(ValueError, match="'config'"):
        app.launch(prevent_thread_lock=True)

    app = gr.Server()
    app.mount(f"{API_PREFIX}/files", StaticFiles(directory=tmp_path))
    with pytest.raises(ValueError, match="can't be mounted"):
        app.launch(prevent_thread_lock=True)

    app = gr.Server()
    app.mount("/", gr.Server())
    with pytest.raises(ValueError, match="receives every request"):
        app.launch(prevent_thread_lock=True)


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_server_pages_are_served_unchanged(tmp_path, executor):
    """@gradio/client shows the launcher, so the app's own pages are served as
    they are: no <script> tag is added to them."""
    page = "<html><head><title>home</title></head><body><h1>home</h1></body></html>"
    (tmp_path / "index.html").write_text(page)
    app = gr.Server()
    app.mount("/", StaticFiles(directory=tmp_path, html=True))
    _, url, _ = app.launch(executor=executor, prevent_thread_lock=True)
    try:
        assert httpx2.get(url).text == page
        assert httpx2.get(url + "gradio_api/launcher.js").status_code == 404
        config = httpx2.get(url + "config").json()
        assert config["mode"] == "server"
        assert config["footer_links"] == ["api", "gradio", "settings", "runs"]
    finally:
        app.get_blocks().close()


def test_server_launcher_can_be_turned_off(tmp_path):
    (tmp_path / "index.html").write_text("<body>home</body>")
    app = gr.Server()
    app.mount("/", StaticFiles(directory=tmp_path, html=True))
    _, url, _ = app.launch(footer_links=[], prevent_thread_lock=True)
    try:
        assert httpx2.get(url).text == "<body>home</body>"
        assert httpx2.get(url + "config").json()["footer_links"] == []
    finally:
        app.get_blocks().close()
