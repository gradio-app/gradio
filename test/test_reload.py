import dataclasses
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

import gradio as gr
from gradio.cli.commands.reload import _setup_config, build_app
from gradio.http_server import Server


def build_demo():
    with gr.Blocks() as demo:
        gr.Textbox("")

    return demo


@dataclasses.dataclass
class Config:
    module_name: str
    path: Path
    watch_dirs: list[str]
    demo_name: str


class TestReload:
    @pytest.fixture(autouse=True)
    def argv(self):
        return ["demo/calculator/run.py"]

    @pytest.fixture
    def config(self, monkeypatch, argv) -> Config:
        monkeypatch.setattr("sys.argv", ["gradio"] + argv)
        name = argv[1].replace("--demo-name", "").strip() if len(argv) > 1 else "demo"
        return Config(*_setup_config(argv[0]), demo_name=name)

    @pytest.fixture(params=[{}])
    def reloader(self, config):
        reloader = Server(config)
        reloader.should_exit = True
        yield reloader
        reloader.close()

    def test_config_default_app(self, config):
        assert config.module_name == "demo.calculator.run"

    @pytest.mark.parametrize("argv", [["demo/calculator/run.py", "--demo-name test"]])
    def test_config_custom_app(self, config):
        assert config.module_name == "demo.calculator.run"
        assert config.demo_name == "test"

    def test_config_watch_app(self, config):
        demo_dir = str(Path("demo/calculator/run.py").resolve().parent)
        assert demo_dir in config.watch_dirs


class TestReloadCliArgs:
    """`gradio app.py -- --name Gretel` forwards `--name Gretel` to the script."""

    @pytest.fixture
    def run_cli(self, monkeypatch):
        """Run the reload CLI without launching anything.

        Returns the CliRunner result plus the argv and env the app would have
        been launched with.
        """
        launched: list[tuple[list[str], dict]] = []

        class FakePopen:
            def __init__(self, args, **kwargs):
                launched.append((args, kwargs))

            def poll(self):
                return 0

            def wait(self):
                return 0

        monkeypatch.setattr(subprocess, "Popen", FakePopen)

        def invoke(*args: str):
            result = CliRunner().invoke(build_app(), list(args))
            argv, kwargs = launched[-1] if launched else ([], {})
            return result, argv, kwargs

        return invoke

    def test_args_after_separator_are_forwarded_to_the_app(self, run_cli):
        result, argv, _ = run_cli(
            "demo/calculator/run.py", "--", "--verbose", "--name", "Gretel"
        )
        assert result.exit_code == 0, result.output
        assert argv[-3:] == ["--verbose", "--name", "Gretel"]

    def test_gradio_and_the_app_can_use_the_same_option_name(self, run_cli):
        result, argv, kwargs = run_cli(
            "demo/calculator/run.py",
            "--demo-name",
            "mine",
            "--",
            "--demo-name",
            "theirs",
        )
        assert result.exit_code == 0, result.output
        assert kwargs["env"]["GRADIO_WATCH_DEMO_NAME"] == "mine"
        assert argv[-2:] == ["--demo-name", "theirs"]

    def test_unknown_option_is_an_error_not_silently_forwarded(self, run_cli):
        """Nothing is swept up implicitly, so adding an option to the reload CLI
        later cannot change what an existing command means."""
        result, _, _ = run_cli("demo/calculator/run.py", "--name", "Gretel")
        assert result.exit_code != 0
        assert "No such option" in result.output


def test_reassign_pending_event_fns():
    """Events that are pending or running when the app is hot-reloaded should
    be pointed at the new app's BlockFunction objects (matched by api_name)
    so that in-flight generators keep working after the reload.

    Regression test for https://github.com/gradio-app/gradio/issues/8712
    """
    from fastapi import Request

    from gradio.queueing import Event, EventQueue, Queue
    from gradio.utils import reassign_pending_event_fns

    def greet():
        return "hi"

    with gr.Blocks() as demo1:
        t1 = gr.Textbox(key="t")
        btn1 = gr.Button()
        btn1.click(greet, None, t1)

    with gr.Blocks() as demo2:
        gr.Markdown("added by the reload")
        t2 = gr.Textbox(key="t")
        btn2 = gr.Button()
        btn2.click(greet, None, t2)

    old_fn = next(
        fn for fn in demo1.default_config.fns.values() if fn.api_name == "greet"
    )
    new_fn = next(
        fn for fn in demo2.default_config.fns.values() if fn.api_name == "greet"
    )
    assert old_fn is not new_fn

    queue = Queue(
        live_updates=True,
        concurrency_count=1,
        update_intervals=1,
        max_size=None,
        blocks=demo1,
    )
    request = Request({"type": "http", "headers": [], "path": "/"})
    running_event = Event(session_hash="abc", fn=old_fn, request=request, username=None)
    queue.active_jobs = [[running_event]]
    pending_event = Event(session_hash="abc", fn=old_fn, request=request, username=None)
    event_queue = EventQueue(old_fn.concurrency_id, None)
    event_queue.queue.append(pending_event)
    queue.event_queue_per_concurrency_id[old_fn.concurrency_id] = event_queue
    demo2._queue = queue

    reassign_pending_event_fns(demo2)

    assert running_event.fn is new_fn
    assert pending_event.fn is new_fn


def test_watchfn_does_not_inherit_future_annotations():
    """The watchfn function must not carry CO_FUTURE_ANNOTATIONS.

    When a module uses `from __future__ import annotations`, every
    exec(source_string, ...) called from that module inherits the flag and
    stringifies all annotations in the exec'd code.  This breaks libraries
    (e.g. langgraph) that call get_type_hints() on user-defined classes with
    Annotated types during hot reload.

    Regression test for https://github.com/gradio-app/gradio/issues/12090
    """
    import __future__

    from gradio.utils import watchfn

    flag = __future__.annotations.compiler_flag
    assert not (watchfn.__code__.co_flags & flag), (
        "watchfn has CO_FUTURE_ANNOTATIONS set. "
        "Remove `from __future__ import annotations` from gradio/utils.py "
        "to prevent exec() from stringifying user annotations during reload."
    )


class TestAppHotReload:
    def test_reloader_finds_and_resolves_gr_app(self):
        import threading
        import types

        from gradio.utils import SourceFileReloader

        app = gr.App()

        @app.queue()
        def greet(name: str) -> str:
            return f"Hello, {name}!"

        blocks = app._build_blocks()
        app.blocks = blocks

        module = types.ModuleType("__main__")
        module.__dict__["app"] = app

        reloader = SourceFileReloader(
            app=app,
            watch_dirs=[],
            watch_module_name="app",
            demo_file="app.py",
            watch_module=module,
            stop_event=threading.Event(),
            demo_name="",
        )
        assert reloader.demo_name == "app"
        assert reloader.resolve_blocks(app) is blocks

        new_app = gr.App()

        @new_app.queue()
        def greet_v2(name: str) -> str:
            return f"Hi, {name}!"

        resolved = reloader.resolve_blocks(new_app)
        assert resolved is not None
        assert resolved is not blocks
        assert any(
            fn.api_name == "greet_v2" for fn in resolved.default_config.fns.values()
        )

    @pytest.mark.parametrize("executor", ["thread", "process"])
    def test_hot_reload_gr_app_updates_queue_and_fastapi_routes(
        self, tmp_path, executor
    ):
        import json
        import os
        import signal
        import socket
        import sys
        import time

        import httpx2

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        static = tmp_path / "static"
        static.mkdir()
        (static / "index.html").write_text("static home")
        app_file = tmp_path / "app.py"
        app_template = (
            "import gradio as gr\n\n"
            "from fastapi.staticfiles import StaticFiles\n"
            "app = gr.App()\n\n"
            "@app.queue()\n"
            "def greet(name: str) -> str:\n"
            "    return f'{prefix}, {{name}}!'\n\n"
            "@app.get('/ping')\n"
            "def ping():\n"
            "    return {{'version': {version}}}\n\n"
            "{routes}\n"
            "app.mount('/', StaticFiles(directory='static', html=True))\n"
            "app.launch(server_name='127.0.0.1', server_port={port}, "
            "executor='{executor}', quiet=True)\n"
        )
        app_file.write_text(
            app_template.format(
                prefix="Hello", version=1, port=port, executor=executor, routes=""
            ),
            encoding="utf-8",
        )

        def call_greet(base_url: str, name: str) -> str:
            resp = httpx2.post(
                f"{base_url}/gradio_api/call/greet",
                json={"data": [name]},
                timeout=10,
            )
            resp.raise_for_status()
            event_id = resp.json()["event_id"]
            sse = httpx2.get(
                f"{base_url}/gradio_api/call/greet/{event_id}",
                timeout=10,
            )
            sse.raise_for_status()
            for line in sse.text.splitlines():
                if line.startswith("data: "):
                    data = json.loads(line[len("data: ") :])
                    if isinstance(data, list) and data:
                        return data[0]
            raise AssertionError(f"Unexpected SSE response: {sse.text!r}")

        base_url = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [sys.executable, "-m", "gradio.cli.commands.reload", str(app_file)],
            cwd=str(tmp_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            # Wait for initial server startup
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                assert proc.poll() is None, (
                    f"Reload process exited early: {proc.stdout.read() if proc.stdout else ''}"
                )
                try:
                    if httpx2.get(f"{base_url}/ping", timeout=1).status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            else:
                raise TimeoutError("Timed out waiting for gr.App to start")

            assert call_greet(base_url, "World") == "Hello, World!"
            assert httpx2.get(f"{base_url}/ping", timeout=5).json() == {"version": 1}

            assert httpx2.get(base_url).text == "static home"
            if executor == "thread":
                initial_paths = httpx2.get(f"{base_url}/openapi.json").json()["paths"]
                assert "/gradio_api/queue/join" in initial_paths

            # Give watchfn a moment to finish its initial mtime scan, then update app.py
            time.sleep(0.3)
            old_mtime = app_file.stat().st_mtime
            app_file.write_text(
                app_template.format(
                    prefix="Updated",
                    version=2,
                    port=port,
                    executor=executor,
                    routes="@app.post('/ping')\ndef post_ping(): return 'posted'\n"
                    "@app.get('/')\ndef home(): return 'new home'",
                ),
                encoding="utf-8",
            )
            new_mtime = max(time.time(), old_mtime + 2.0)
            os.utime(app_file, (new_mtime, new_mtime))

            # Poll until both the @app.queue() function and FastAPI route reflect the edit
            reload_deadline = time.monotonic() + 20
            last_greet = None
            last_ping = None
            while time.monotonic() < reload_deadline:
                try:
                    last_greet = call_greet(base_url, "World")
                    last_ping = httpx2.get(f"{base_url}/ping", timeout=5).json()
                    if last_greet == "Updated, World!" and last_ping == {"version": 2}:
                        break
                except Exception:
                    pass
                time.sleep(0.2)

            assert last_greet == "Updated, World!"
            assert last_ping == {"version": 2}
            assert httpx2.post(f"{base_url}/ping").json() == "posted"
            assert httpx2.get(base_url).json() == "new home"
            assert httpx2.get(f"{base_url}/index.html").text == "static home"
            if executor == "thread":
                paths = httpx2.get(f"{base_url}/openapi.json").json()["paths"]
                assert paths.keys() >= initial_paths.keys()
                assert "post" in paths["/ping"]
        finally:
            if proc.poll() is None:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGTERM)
                else:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if os.name != "nt":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()
            output = proc.stdout.read() if proc.stdout else ""
            assert "AttributeError" not in output, output
