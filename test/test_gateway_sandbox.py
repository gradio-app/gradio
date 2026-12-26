"""The file sandbox of the gateway process (`gradio.processing.sandbox`):
what the operating system lets the gateway read, whatever its Python path
checks decide."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import httpx2
import pytest
from gradio_client import Client, handle_file

import gradio as gr
from gradio.processing import sandbox

BACKEND, _ = sandbox.backend()
needs_backend = pytest.mark.skipif(
    BACKEND is None, reason="This system has no sandbox backend"
)


# ---------------------------------------------------------------------------
# The module on its own
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, "auto"),
        ("auto", "auto"),
        ("on", "auto"),
        ("off", "off"),
        ("False", "off"),
        ("0", "off"),
        ("strict", "strict"),
        ("REQUIRED", "strict"),
    ],
)
def test_mode(value, expected, monkeypatch):
    if value is None:
        monkeypatch.delenv(sandbox.SETTING, raising=False)
    else:
        monkeypatch.setenv(sandbox.SETTING, value)
    assert sandbox.mode() == expected


def test_gateway_environment_drops_secrets(monkeypatch):
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    env = {
        "PATH": "/usr/bin",
        "HOME": "/home/user",
        "LC_ALL": "C.UTF-8",
        "PYTHONPATH": "/app",
        "GRADIO_SERVER_PORT": "7861",
        "SPACE_ID": "user/space",
        "SYSTEM": "spaces",
        "https_proxy": "http://proxy:3128",
        "HF_HOME": "/data/hf",
        "HF_TOKEN": "hf_secret",
        "HUGGING_FACE_HUB_TOKEN": "hf_secret",
        "OPENAI_API_KEY": "sk-secret",
        "AWS_SECRET_ACCESS_KEY": "secret",
        "OAUTH_CLIENT_SECRET": "secret",
        "DATABASE_URL": "postgres://user:secret@host/db",
    }
    kept = sandbox.gateway_environment(env)
    assert all(kept.pop(name) == "1" for name in sandbox.SINGLE_THREAD_NAMES)
    assert set(kept) == {
        "PATH",
        "HOME",
        "LC_ALL",
        "PYTHONPATH",
        "GRADIO_SERVER_PORT",
        "SPACE_ID",
        "SYSTEM",
        "https_proxy",
        "HF_HOME",
    }
    # An app with a login button: the gateway serves the OAuth routes
    assert "OAUTH_CLIENT_SECRET" in sandbox.gateway_environment(env, oauth=True)
    # On a Space the login is real, so the developer's own token is not needed
    assert "HF_TOKEN" not in sandbox.gateway_environment(env, oauth=True)
    local = {k: v for k, v in env.items() if k != "SPACE_ID"}
    assert "HF_TOKEN" in sandbox.gateway_environment(local, oauth=True)


def test_gateway_environment_extra_names_and_off(monkeypatch):
    env = {"PATH": "/usr/bin", "MY_KEY": "k", "OTHER_KEY": "o"}
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    named = {**env, sandbox.EXTRA_ENVIRONMENT: "MY_KEY, missing"}
    assert set(sandbox.gateway_environment(named)) == {
        "PATH",
        "MY_KEY",
        sandbox.EXTRA_ENVIRONMENT,
        *sandbox.SINGLE_THREAD_NAMES,
    }
    monkeypatch.setenv(sandbox.SETTING, "off")
    assert sandbox.gateway_environment(env) == env


def test_handled_access_follows_the_abi():
    assert sandbox.handled_access(1) == (1 << 13) - 1
    assert sandbox.handled_access(2) & sandbox.FS_REFER
    assert not sandbox.handled_access(2) & sandbox.FS_TRUNCATE
    assert sandbox.handled_access(3) & sandbox.FS_TRUNCATE
    assert not sandbox.handled_access(4) & sandbox.FS_IOCTL_DEV
    assert sandbox.handled_access(5) & sandbox.FS_IOCTL_DEV
    # A newer kernel's rights are not asked for until they are known here
    assert sandbox.handled_access(99) == sandbox.handled_access(5)


def test_seatbelt_profile(tmp_path):
    public = tmp_path / "public"
    public.mkdir()
    file = tmp_path / 'odd "name".txt'
    file.write_text("x")
    blocked = public / "blocked"
    profile = sandbox.seatbelt_profile(
        sandbox.Policy(
            read=[str(public), str(file)],
            write=[str(tmp_path / "uploads")],
            deny=[str(blocked)],
        )
    )
    lines = profile.splitlines()
    real = os.path.realpath(tmp_path)
    assert "(deny file-read-data)" in lines
    assert "(deny file-write*)" in lines
    assert f'(subpath "{real}/public")' in profile
    assert f'(literal "{real}/odd \\"name\\".txt")' in profile
    assert f'(allow file-write* (subpath "{real}/uploads"))' in lines
    # The last matching rule wins, so the denied paths come last
    assert lines[-1].startswith("(deny ") and f"{real}/public/blocked" in lines[-1]


def test_python_paths_cover_the_interpreter_and_imported_packages():
    paths = sandbox.python_paths()
    covered = lambda file: any(  # noqa: E731
        os.path.realpath(file) == p or os.path.realpath(file).startswith(p + os.sep)
        for p in paths
    )
    assert covered(os.__file__)
    assert covered(httpx2.__file__)
    assert covered(gr.__file__)
    # sys.path also has the directory the tests run from, which is not
    # a place packages are installed in
    assert not covered(os.path.join(os.path.expanduser("~"), "anything.txt"))


def test_status_describe():
    assert sandbox.Status(True, "landlock", "ABI 4").describe() == (
        "on (Landlock, ABI 4)"
    )
    assert sandbox.Status(True, "seatbelt").describe() == "on (Seatbelt)"
    assert sandbox.Status(False, None, "not supported on win32").describe() == (
        "off (not supported on win32)"
    )


def test_unsupported_platform_changes_nothing(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    status = sandbox.apply(sandbox.Policy())
    assert not status.enabled and "win32" in status.detail


PROBE = """
import json, os, subprocess, sys, threading
from gradio.processing import sandbox

base = sys.argv[1]
policy = sandbox.system_paths()
policy.execute += sandbox.python_paths()
policy.read.append(os.path.join(base, "public"))
policy.read.append(os.path.join(base, "not-there-yet"))
policy.write.append(os.path.join(base, "uploads"))
status = sandbox.apply(policy)
results = {"status": status.as_dict()}


def attempt(name, fn):
    try:
        results[name] = fn()
    except OSError as err:
        results[name] = type(err).__name__


def read(*parts):
    with open(os.path.join(base, *parts)) as f:
        return f.read()


def write(*parts):
    with open(os.path.join(base, *parts), "w") as f:
        f.write("written")
    return "written"


def child():
    code = f"print(open({os.path.join(base, 'private', 'secret.txt')!r}).read())"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    return "read" if done.returncode == 0 else "PermissionError"


attempt("public", lambda: read("public", "page.txt"))
attempt("private", lambda: read("private", "secret.txt"))
attempt("symlink", lambda: read("public", "link.txt"))
attempt("traversal", lambda: read("public", "..", "private", "secret.txt"))
attempt("listing", lambda: sorted(os.listdir(os.path.join(base, "private"))))
attempt("write_public", lambda: write("public", "new.txt"))
attempt("write_uploads", lambda: write("uploads", "new.txt"))
attempt("read_uploads", lambda: read("uploads", "new.txt"))
attempt("remove_upload", lambda: os.remove(os.path.join(base, "uploads", "new.txt")))
attempt("exists", lambda: os.path.exists(os.path.join(base, "private", "secret.txt")))
attempt("child", child)
thread = threading.Thread(
    target=attempt, args=("thread", lambda: read("private", "secret.txt"))
)
thread.start()
thread.join()
import xml.dom.minidom  # an import made after the sandbox still works

print(json.dumps(results))
"""


@needs_backend
def test_apply_confines_the_process(tmp_path):
    (tmp_path / "public").mkdir()
    (tmp_path / "private").mkdir()
    (tmp_path / "uploads").mkdir()
    (tmp_path / "public" / "page.txt").write_text("public")
    (tmp_path / "private" / "secret.txt").write_text("secret")
    (tmp_path / "public" / "link.txt").symlink_to(tmp_path / "private" / "secret.txt")
    done = subprocess.run(
        [sys.executable, "-c", PROBE, str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(gr.__file__).parent.parent,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    results = json.loads(done.stdout.strip().splitlines()[-1])
    assert results["status"]["enabled"]
    assert results["status"]["backend"] == BACKEND
    assert results["public"] == "public"
    assert results["write_uploads"] == "written"
    assert results["read_uploads"] == "written"
    assert results["remove_upload"] is None
    for denied in ("private", "symlink", "traversal", "listing", "write_public"):
        assert results[denied] == "PermissionError", denied
    # A process started afterwards, and a thread, are confined too
    assert results["child"] == "PermissionError"
    assert results["thread"] == "PermissionError"
    # Looking a path up is not restricted by either backend
    assert results["exists"] is True
    if BACKEND == "landlock":
        # A rule needs the path to exist when the sandbox is applied
        missing = results["status"]["missing"]
        assert os.path.realpath(tmp_path / "not-there-yet") in missing


# ---------------------------------------------------------------------------
# The gateway under the sandbox
# ---------------------------------------------------------------------------

# A gateway router: code the app registers to run in the gateway. With
# GRADIO_TEST_BREAK_PATH_CHECKS it also turns off the Python checks of the
# file route as it is imported, which stands in for a bug in them.
GATEWAY_PROBE = """
import os
import subprocess

from fastapi import APIRouter

router = APIRouter()

if os.environ.get("GRADIO_TEST_BREAK_PATH_CHECKS"):
    from gradio import utils

    utils.is_allowed_file = lambda *args, **kwargs: (True, "allowed")


def attempt(fn):
    try:
        return {"ok": True, "value": fn()}
    except OSError as err:
        return {"ok": False, "value": type(err).__name__}


@router.get("/probe/read")
def read(path: str):
    return attempt(lambda: open(path).read())


@router.get("/probe/env")
def env():
    return sorted(os.environ)


@router.get("/probe/run")
def run(path: str):
    return attempt(lambda: subprocess.run([path], capture_output=True).returncode)
"""


@pytest.fixture
def launch_probe(tmp_path, monkeypatch):
    """Launches an app whose gateway has the probe's routes, and returns its
    URL and the app's Blocks."""
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "sandbox_probe.py").write_text(GATEWAY_PROBE)
    monkeypatch.syspath_prepend(str(tmp_path / "modules"))
    launched = []

    def launch(**kwargs):
        app = gr.App(gateway="sandbox_probe:router")

        @app.queue(name="echo")
        def echo(file: gr.FileData) -> gr.FileData:
            return file

        _, url, _ = app.launch(executor="process", prevent_thread_lock=True, **kwargs)
        launched.append(app)
        return url, app.get_blocks()

    yield launch
    for app in launched:
        app.get_blocks().close()
    sys.modules.pop("sandbox_probe", None)


@pytest.fixture
def files(tmp_path_factory):
    # Not under tmp_path, which is the upload folder in these tests
    base = tmp_path_factory.mktemp("files")
    public = base / "public"
    private = base / "private"
    public.mkdir()
    private.mkdir()
    (public / "page.txt").write_text("public page")
    (private / "secret.txt").write_text("the secret")
    return public, private


@needs_backend
def test_gateway_reads_public_directories_only(launch_probe, files, monkeypatch):
    public, private = files
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    url, blocks = launch_probe(allowed_paths=[str(public)])
    assert blocks.gateway_sandbox["enabled"]
    assert blocks.gateway_sandbox["backend"] == BACKEND
    # Every thread of the gateway is inside the sandbox
    assert blocks.gateway_sandbox["warning"] is None

    def read(path):
        return httpx2.get(f"{url}probe/read", params={"path": str(path)}).json()

    # Served through Gradio's route, and readable by the gateway's own code
    served = httpx2.get(f"{url}gradio_api/file={public / 'page.txt'}")
    assert served.status_code == 200 and served.text == "public page"
    assert read(public / "page.txt") == {"ok": True, "value": "public page"}
    # Code in the gateway that opens a path with no check at all
    assert read(private / "secret.txt") == {"ok": False, "value": "PermissionError"}
    assert read(__file__) == {"ok": False, "value": "PermissionError"}
    if sys.platform.startswith("linux"):
        assert read("/etc/passwd") == {"ok": False, "value": "PermissionError"}
        # The app's process, whose environment has its secrets
        assert read(f"/proc/{os.getpid()}/environ")["ok"] is False
    status = httpx2.get(f"{url}gradio_api/processes").json()
    assert status["gateway"]["sandbox"]["enabled"]


def test_gateway_without_the_sandbox_reads_anything(launch_probe, files, monkeypatch):
    """The same probe with the sandbox off: what the sandbox is there for."""
    _, private = files
    monkeypatch.setenv(sandbox.SETTING, "off")
    url, blocks = launch_probe()
    assert blocks.gateway_sandbox["enabled"] is False
    read = httpx2.get(
        f"{url}probe/read", params={"path": str(private / "secret.txt")}
    ).json()
    assert read == {"ok": True, "value": "the secret"}


@pytest.mark.parametrize("sandboxed", [True, False])
def test_broken_path_check_in_the_file_route(
    sandboxed, launch_probe, files, monkeypatch
):
    """The shape of CVE-2023-51449 (path traversal in the file route) and of
    the file-read advisories like it: a bug in the route's checks lets a
    request name any file. The checks are turned off here; with the sandbox,
    the file still cannot be read."""
    if sandboxed and BACKEND is None:
        pytest.skip("This system has no sandbox backend")
    public, private = files
    monkeypatch.setenv(sandbox.SETTING, "auto" if sandboxed else "off")
    monkeypatch.setenv("GRADIO_TEST_BREAK_PATH_CHECKS", "1")
    url, _ = launch_probe(allowed_paths=[str(public)])
    assert httpx2.get(f"{url}gradio_api/file={public / 'page.txt'}").text == (
        "public page"
    )
    for target in (
        private / "secret.txt",
        f"{public}/../private/secret.txt",
    ):
        response = httpx2.get(f"{url}gradio_api/file={target}")
        if sandboxed:
            assert response.status_code != 200
            assert "the secret" not in response.text
        else:
            assert response.text == "the secret"


@pytest.mark.parametrize("sandboxed", [True, False])
def test_symlink_out_of_a_public_directory(sandboxed, launch_probe, files, monkeypatch):
    """The shape of the symlink reports: a link inside a served directory
    points at a file outside it. The checks are turned off here; the sandbox
    goes by where the file really is."""
    if sandboxed and BACKEND is None:
        pytest.skip("This system has no sandbox backend")
    public, private = files
    (public / "link.txt").symlink_to(private / "secret.txt")
    monkeypatch.setenv(sandbox.SETTING, "auto" if sandboxed else "off")
    monkeypatch.setenv("GRADIO_TEST_BREAK_PATH_CHECKS", "1")
    url, _ = launch_probe(allowed_paths=[str(public)])
    response = httpx2.get(f"{url}gradio_api/file={public / 'link.txt'}")
    if sandboxed:
        assert response.status_code != 200
        assert "the secret" not in response.text
    else:
        assert response.text == "the secret"


def test_gateway_environment_has_no_app_secrets(launch_probe, monkeypatch):
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    monkeypatch.setenv("HF_TOKEN", "hf_secret")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("ROUTER_KEY", "for the gateway router")
    monkeypatch.setenv(sandbox.EXTRA_ENVIRONMENT, "ROUTER_KEY")
    url, _ = launch_probe()
    names = httpx2.get(f"{url}probe/env").json()
    assert "HF_TOKEN" not in names and "OPENAI_API_KEY" not in names
    assert "ROUTER_KEY" in names
    assert "PATH" in names and "GRADIO_TEMP_DIR" in names
    # The app's process keeps its environment
    assert os.environ["HF_TOKEN"] == "hf_secret"


def test_gateway_environment_is_whole_with_the_sandbox_off(launch_probe, monkeypatch):
    monkeypatch.setenv(sandbox.SETTING, "off")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    url, _ = launch_probe()
    assert "OPENAI_API_KEY" in httpx2.get(f"{url}probe/env").json()


@needs_backend
def test_uploads_work_and_cannot_be_run(launch_probe, tmp_path, monkeypatch):
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    url, _ = launch_probe()
    script = tmp_path / "run.sh"
    script.write_text("#!/bin/sh\nexit 0\n")
    script.chmod(0o755)
    client = Client(url, verbose=False)
    returned = client.predict(handle_file(str(script)), api_name="/echo")
    assert Path(returned).read_text() == script.read_text()
    upload_folder = os.environ["GRADIO_TEMP_DIR"]
    uploaded = next(
        p for p in Path(upload_folder).rglob("run.sh") if os.access(p, os.R_OK)
    )
    uploaded.chmod(0o755)
    ran = httpx2.get(f"{url}probe/run", params={"path": str(uploaded)}).json()
    assert ran == {"ok": False, "value": "PermissionError"}


@needs_backend
def test_cached_examples_and_static_paths_are_served(tmp_path_factory, monkeypatch):
    """Lazily cached examples are written after the gateway is confined, to a
    cache folder that was empty when it started."""
    # Not tmp_path, which is the upload folder in these tests
    tmp_path = tmp_path_factory.mktemp("app")
    monkeypatch.delenv(sandbox.SETTING, raising=False)
    monkeypatch.setenv("GRADIO_EXAMPLES_CACHE", str(tmp_path / "cache"))
    static = tmp_path / "static"
    static.mkdir()
    (static / "logo.txt").write_text("static file")
    (tmp_path / "example.txt").write_text("an example")
    gr.set_static_paths([static])

    def copy(file):
        out = tmp_path / "result.txt"
        out.write_text(Path(file).read_text().upper())
        return str(out)

    demo = gr.Interface(
        copy,
        gr.File(),
        gr.File(),
        examples=[[str(tmp_path / "example.txt")]],
        cache_examples=True,
        cache_mode="lazy",
        api_name="predict",
    )
    _, url, _ = demo.launch(executor="process", prevent_thread_lock=True)
    try:
        state = demo.gateway_sandbox
        assert state is not None and state["enabled"]
        assert state["missing"] == []
        assert httpx2.get(f"{url}gradio_api/file={static / 'logo.txt'}").text == (
            "static file"
        )
        client = Client(url, verbose=False)
        cached = client.predict(0, api_name="/load_example")
        cached_path = cached if isinstance(cached, str) else cached["path"]
        assert Path(cached_path).read_text() == "AN EXAMPLE"
        cache = os.path.realpath(tmp_path / "cache")
        in_cache = [str(p) for p in Path(cache).rglob("result.txt")]
        assert in_cache
        served = httpx2.get(f"{url}gradio_api/file={in_cache[0]}")
        assert served.status_code == 200 and served.text == "AN EXAMPLE"
    finally:
        demo.close()
        from gradio.data_classes import _StaticFiles

        _StaticFiles.clear()


def test_strict_refuses_to_start_without_a_backend(monkeypatch):
    monkeypatch.setenv(sandbox.SETTING, "strict")
    code = textwrap.dedent(
        """
        import sys
        from gradio.processing import gateway, sandbox
        sandbox.backend = lambda: (None, "no sandbox here")
        gateway.confine({}, {})
        """
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(gr.__file__).parent.parent,
        timeout=120,
    )
    assert done.returncode != 0
    assert "cannot be sandboxed: no sandbox here" in done.stderr


def test_launch_message_says_whether_the_gateway_is_sandboxed(capsys, monkeypatch):
    monkeypatch.setenv(sandbox.SETTING, "off")
    demo = gr.Interface(lambda x: x, "textbox", "textbox")
    demo.launch(executor="process", prevent_thread_lock=True)
    try:
        printed = capsys.readouterr().out
        assert f"file sandbox off ({sandbox.SETTING}=off)" in printed
    finally:
        demo.close()
