"""Tests for durable run history: storage layout, the single recorder, and routes.

The fake Hub bucket below is a real in-memory filesystem rather than a mock with
canned returns, because most of what this feature relies on *is* the layout:
who can address which path, what a prefix listing returns, and what is left
behind when a write fails halfway.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import httpx2
import pytest
from fastapi.testclient import TestClient
from gradio_components.interface import close_all

import gradio as gr
import gradio.history as history_mod
from gradio.history import (
    HistoryRecord,
    HistoryTarget,
    PendingAsset,
    externalize_assets,
    new_record_id,
    validate_bucket_id,
)
from gradio.route_utils import _split_batched_run


def externalize(tree, counter=None, **kwargs):
    """Sync bridge: `externalize_assets` is async because capturing a remote
    asset goes through gradio's SSRF-protected client."""
    return asyncio.run(externalize_assets(tree, counter, **kwargs))


# ---------------------------------------------------------------- fake bucket


@dataclass
class _Entry:
    type: str
    path: str


class FakeHub:
    """An in-memory stand-in for the HfApi bucket surface."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.bucket_of: dict[str, str | None] = {}
        self.created: list[str] = []
        self.downloads: list[str] = []
        self.fail_next_add_paths: set[str] | None = None

    # -- HfApi surface --
    def create_bucket(self, bucket_id, private=None, exist_ok=False, **kw):
        self.created.append(bucket_id)

    def batch_bucket_files(self, bucket_id=None, add=None, delete=None, **kw):
        for path in delete or []:
            self.files.pop(path, None)
        for payload, path in add or []:
            if self.fail_next_add_paths and path in self.fail_next_add_paths:
                raise RuntimeError("simulated hub failure")
            self.bucket_of[path] = bucket_id
            if isinstance(payload, bytes):
                self.files[path] = payload
            else:
                with open(payload, "rb") as fh:
                    self.files[path] = fh.read()

    def list_bucket_tree(self, bucket_id, prefix=None, recursive=None, **kw):
        prefix = prefix or ""
        if not recursive:
            # Mirrors the real default, which returns folders rather than the
            # files inside them.
            seen = set()
            for path in self.files:
                if not path.startswith(prefix):
                    continue
                rest = path[len(prefix) :]
                if "/" in rest:
                    seen.add(prefix + rest.split("/", 1)[0])
                else:
                    yield _Entry("file", path)
            for folder in sorted(seen):
                yield _Entry("directory", folder)
            return
        for path in sorted(self.files):
            if path.startswith(prefix):
                yield _Entry("file", path)

    def download_bucket_files(self, bucket_id=None, files=None, token=None, **kw):
        for remote, local in files or []:
            path = getattr(remote, "path", remote)
            self.downloads.append(path)
            if path not in self.files:
                continue
            os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
            with open(local, "wb") as fh:
                fh.write(self.files[path])


def make_target(*, app_id="app", bucket="alice/hist", token="tok"):
    history_mod._ensured.clear()
    return HistoryTarget(bucket, token, app_id)


@contextmanager
def use_hub(hub):
    with patch.object(history_mod, "_api", lambda _target: hub):
        yield


def make_record(endpoint="predict", **kw):
    return HistoryRecord(
        record_id=kw.pop("record_id", new_record_id()),
        endpoint=endpoint,
        inputs=kw.pop("inputs", {}),
        outputs=kw.pop("outputs", {}),
        started_at=kw.pop("started_at", "2026-08-24T12:00:00.000Z"),
        **kw,
    )


# ------------------------------------------------------------------ validation


def test_validate_bucket_id_rejects_traversal():
    validate_bucket_id("alice/history")
    for bad in ["alice", "alice/..", "../etc", "alice//x", "", "alice/./x"]:
        with pytest.raises(ValueError):
            validate_bucket_id(bad)


# ------------------------------------------------------------ layout + sharing


def test_records_are_filed_under_app_endpoint():
    hub = FakeHub()
    target = make_target(app_id="myapp")
    with use_hub(hub):
        history_mod.save_record(
            target, make_record(endpoint="predict", record_id="0001abc")
        )
    (path,) = list(hub.files)
    assert path == "runs/myapp/predict/0001abc.json"


def test_a_bucket_is_one_shared_history():
    """Connecting a team to a bucket means the team shares its history.

    The Hub decides who may write to the bucket; inside it there is no finer
    owner boundary, so two people pointing at one bucket see one timeline.
    """
    hub = FakeHub()
    alice = make_target(token="alice-token")
    bob = HistoryTarget(alice.bucket, "bob-token", alice.app_id)

    with use_hub(hub):
        history_mod.save_record(
            alice,
            make_record(record_id="0001a", outputs={"o": "from alice"}),
        )
        history_mod.save_record(
            bob,
            make_record(record_id="0002b", outputs={"o": "from bob"}),
        )
        records = history_mod.list_records(bob)

    assert [r.record_id for r in records] == ["0002b", "0001a"]
    assert records[1].outputs == {"o": "from alice"}


# ------------------------------------------------------------ bounded reading


def test_list_records_downloads_only_the_page_it_returns():
    """`limit` bounds the work, not just the result.

    The previous implementation downloaded the newest 200 record files on every
    cache miss regardless of `limit`, and dropped everything past 200 entirely.
    """
    hub = FakeHub()
    target = make_target()
    with use_hub(hub):
        for i in range(300):
            history_mod.save_record(
                target, make_record(record_id=f"{i:013d}aaaaaaaaaaaa")
            )
        hub.downloads.clear()
        records = history_mod.list_records(target, limit=10)

    assert len(records) == 10
    assert len(hub.downloads) == 10
    # ...and they are the newest ten, not an arbitrary slice.
    assert [r.record_id for r in records] == [
        f"{i:013d}aaaaaaaaaaaa" for i in range(299, 289, -1)
    ]


# ------------------------------------------------------------------- assets


def test_externalize_assets_replaces_local_files_with_markers(tmp_path, monkeypatch):
    monkeypatch.setattr("gradio.history.get_upload_folder", lambda: str(tmp_path))
    f = tmp_path / "img.png"
    f.write_bytes(b"png")
    tree = {"a": {"value": {"path": str(f), "mime_type": "image/png"}}, "b": 3}
    rewritten, assets = externalize(tree)
    assert rewritten["a"]["value"] == {"__asset__": "a001.png"}
    assert rewritten["b"] == 3
    assert assets["a001.png"].local_path == str(f)


def test_untrusted_asset_path_is_not_uploaded(tmp_path, monkeypatch):
    monkeypatch.setattr("gradio.history.get_upload_folder", lambda: str(tmp_path))
    hub = FakeHub()
    target = make_target()
    with use_hub(hub):
        history_mod.save_record(
            target,
            make_record(record_id="r1"),
            {"a001.txt": PendingAsset(local_path="/etc/passwd")},
        )
    assert all(p.endswith("r1.json") for p in hub.files)


# --------------------------------------------------------- orphaned assets


def test_remote_media_is_fetched_and_stored():
    """A URL on another origin is dead within the hour; storing it verbatim
    produces a record that looks saved and renders broken later."""
    hub = FakeHub()
    target = make_target()
    with patch(
        "gradio.history.fetch_remote_asset",
        new=AsyncMock(return_value=(b"REMOTE", "image/png")),
    ):
        rewritten, assets = externalize(
            {
                "o": {
                    "value": {
                        "url": "https://other.hf.space/gradio_api/file=/tmp/x.png"
                    }
                }
            }
        )
    assert rewritten["o"]["value"] == {"__asset__": "a001.png"}
    record = make_record(record_id="r1", outputs=rewritten)
    with use_hub(hub):
        history_mod.save_record(target, record, assets)
        data, _ = history_mod.get_asset_bytes(target, "predict", "r1", "a001.png")
    assert data == b"REMOTE"


def test_remote_fetch_goes_through_gradios_ssrf_protected_client():
    """Output URLs come from the graph, so an unguarded fetch would make history
    an SSRF primitive against the host's own network. Rather than re-deriving a
    weaker check, this must route through the same guarded client gradio already
    uses everywhere else — public-host allow-list, IP-pinned, redirects
    re-validated."""
    from gradio.history import fetch_remote_asset

    response = MagicMock(
        status_code=200, content=b"OK", headers={"content-type": "image/png"}
    )
    with patch(
        "gradio.processing_utils.async_ssrf_protected_get",
        new=AsyncMock(return_value=response),
    ) as guarded:
        result = asyncio.run(fetch_remote_asset("https://example.com/x.png"))
    guarded.assert_awaited_once_with("https://example.com/x.png")
    assert result == (b"OK", "image/png")


# ------------------------------------------------------------ bucket lifecycle


# ------------------------------------------------------------------- recorder


def test_history_is_partitioned_by_app_id():
    """A new commit restarts the Space and a local restart re-execs, and either
    way `blocks.app_id` is re-minted — which is the point. An app's endpoints,
    or a workflow's whole graph, can change between deploys, and runs recorded
    against the old shape are not replayable against the new one."""
    from gradio import history

    with gr.Blocks() as demo:
        gr.Textbox()
    first = history.app_id_of(demo)
    demo.app_id = 999888777  # what a restart amounts to
    assert history.app_id_of(demo) != first


# --------------------------------------------------------------------- routes


@pytest.fixture
def history_client():
    io = gr.Interface(lambda x: x, "text", "text")
    app, _, _ = io.launch(prevent_thread_lock=True)
    yield TestClient(app)
    io.close()
    close_all()


class TestRunHistoryRoutes:
    def test_every_route_requires_a_session(self, history_client):
        for method, path in [
            ("POST", "/gradio_api/run-history/connect"),
            ("GET", "/gradio_api/run-history/buckets"),
            ("GET", "/gradio_api/run-history/records?bucket=a/b"),
            ("GET", "/gradio_api/run-history/records/p/r1/assets/a1?bucket=a/b"),
        ]:
            r = history_client.request(method, path, json={"bucket_id": "user/name"})
            assert r.status_code == 401, path

    def test_there_is_no_client_push_route(self, history_client):
        """Records are written by the server from what it ran. A route that
        accepted a record from a client would be a second, forgeable path."""
        r = history_client.post(
            "/gradio_api/run-history/records", json={"record_id": "abc"}
        )
        assert r.status_code == 405


@pytest.fixture
def authed_history():
    from gradio import oauth
    from gradio.routes import App

    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)
    hub = FakeHub()
    app.dependency_overrides[oauth.require_oauth_token] = lambda: "tok"
    with (
        patch("gradio.history.resolve_token", return_value="tok"),
        patch("gradio.history.HfApi", return_value=hub),
    ):
        yield TestClient(app), hub
    app.dependency_overrides.clear()
    close_all()


class TestRunHistoryValidation:
    def test_bucket_is_required_on_every_read(self, authed_history):
        client, _ = authed_history
        assert client.get("/gradio_api/run-history/records").status_code == 422

    def test_two_buckets_in_one_session_do_not_interfere(self, authed_history):
        """The whole point of dropping the session slot: two tabs, two buckets,
        one cookie."""
        client, hub = authed_history
        client.get("/gradio_api/run-history/records?bucket=alice/one")
        client.get("/gradio_api/run-history/records?bucket=alice/two")
        # Both reads went to the bucket each request named.
        assert (
            client.get("/gradio_api/run-history/records?bucket=alice/one").json()[
                "records"
            ]
            == []
        )


def test_run_history_false_disables_bucket_routes():
    io = gr.Interface(lambda x: x, "text", "text")
    app, _, _ = io.launch(prevent_thread_lock=True, run_history=False)
    client = TestClient(app)
    assert client.get("/gradio_api/run-history/records?bucket=a/b").status_code == 404
    io.close()
    close_all()


# --------------------------------------------------- end-to-end: regular apps


def _wait_for(predicate, timeout=30.0):
    """Poll until *predicate* holds. Recording is fire-and-forget, so there is
    nothing to await; the ceiling is generous because a loaded CI runner can be
    slow to get to the task, and a passing check returns immediately anyway."""
    import time as _time

    deadline = _time.time() + timeout
    while _time.time() < deadline:
        if predicate():
            return True
        _time.sleep(0.02)
    return False


class FakeStorage:
    """The Spaces storage HTTP API, in memory."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.auth: set[str] = set()
        self.status: int | None = None
        self.page_size = 1000

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.auth.add(request.headers["authorization"])
        if self.status:
            return httpx2.Response(self.status, json={"error": "forced"})
        path = request.url.path.removeprefix("/files").lstrip("/")
        if request.method == "PUT":
            self.files[path] = request.read()
            return httpx2.Response(201, json={"path": path})
        if path:
            return httpx2.Response(200, content=self.files[path])
        prefix = request.url.params["prefix"]
        listed = sorted(p for p in self.files if p.startswith(prefix))
        start = int(request.url.params.get("cursor", 0))
        end = start + self.page_size
        return httpx2.Response(
            200,
            json={
                "files": [{"path": p} for p in listed[start:end]],
                "cursor": str(end) if end < len(listed) else None,
            },
        )

    def client(self, target) -> httpx2.Client:
        return httpx2.Client(
            base_url=target.endpoint,
            headers={"Authorization": f"Bearer {target.token}"},
            transport=httpx2.MockTransport(self.handle),
        )


@pytest.fixture
def spaces_storage(monkeypatch):
    monkeypatch.setenv("HF_STORAGE_ENDPOINT", "http://storage.internal")
    storage = FakeStorage()
    with patch("gradio.history._storage", side_effect=storage.client):
        yield storage


def test_spaces_storage_listing_follows_the_cursor(spaces_storage):
    spaces_storage.page_size = 2
    for i in range(5):
        spaces_storage.files[f"runs/gradio/greet/{i}.json"] = b"{}"
    spaces_storage.files["assets/gradio/greet/0/a.png"] = b""
    target = history_mod.HistoryTarget(
        "spaces-storage", "tok", "gradio", "http://storage.internal"
    )
    assert history_mod._list_paths(target, "runs/") == [
        f"runs/gradio/greet/{i}.json" for i in range(5)
    ]


@pytest.fixture
def recording_app(monkeypatch):
    """A normal gradio app wired to a fake bucket, with no history-specific
    code in the app itself."""
    monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
    hub = FakeHub()

    def greet(name):
        return f"hello {name}"

    io = gr.Interface(greet, "text", "text", api_name="greet")
    app, _, _ = io.launch(prevent_thread_lock=True, executor="thread")
    with (
        patch("gradio.history.resolve_token", return_value="tok"),
        patch("gradio.history.HfApi", return_value=hub),
        TestClient(app) as client,
    ):
        yield client, hub, io
    io.close()
    close_all()


class TestServerSideRecording:
    def test_a_normal_prediction_is_recorded(self, recording_app):
        client, hub, io = recording_app
        fn_index = next(
            i for i, f in io.fns.items() if f.api_name and "greet" in f.api_name
        )
        r = client.post(
            f"/gradio_api/run/{io.fns[fn_index].api_name}",
            json={"data": ["world"]},
            headers={"X-Gradio-History-Bucket": "alice/hist"},
        )
        assert r.status_code == 200, r.text

        assert _wait_for(lambda: len(hub.files) == 1), "no record was written"
        (path,) = list(hub.files)
        assert path.startswith(f"runs/{io.app_id}/greet/")
        record = json.loads(hub.files[path])
        # The values are the server's own, not something a client supplied.
        assert record["inputs"] == ["world"]
        assert record["outputs"] == ["hello world"]
        assert record["endpoint"] == "greet"
        assert set(record) == {
            "record_id",
            "endpoint",
            "inputs",
            "outputs",
            "started_at",
            "schema_version",
        }

    def test_spaces_storage_needs_no_sign_in(self, recording_app, spaces_storage):
        """On Spaces the viewer's token addresses their own storage, and any
        bucket the browser names is ignored."""
        client, hub, io = recording_app
        headers = {"x-hf-viewer-token": "viewer-tok"}
        r = client.post(
            "/gradio_api/run/greet", json={"data": ["world"]}, headers=headers
        )
        assert r.status_code == 200, r.text
        assert _wait_for(lambda: len(spaces_storage.files) == 1), "nothing written"
        r = client.get("/gradio_api/run-history/records?bucket=spaces", headers=headers)
        assert r.status_code == 200, r.text
        assert [rec["outputs"] for rec in r.json()["records"]] == [["hello world"]]
        assert spaces_storage.auth == {"Bearer viewer-tok"}
        assert not hub.files
        assert client.get("/config").json()["history_storage"] == "spaces"

    def test_spaces_storage_needs_the_viewer_token(self, recording_app, spaces_storage):
        """A logged-out viewer, or one outside the Space page, sends no token,
        so nothing goes to anyone's storage."""
        client, hub, io = recording_app
        targets = []
        resolve = history_mod.resolve_target

        def spy(*args, **kwargs):
            targets.append(resolve(*args, **kwargs))
            return targets[-1]

        with patch("gradio.history.resolve_target", side_effect=spy):
            r = client.post("/gradio_api/run/greet", json={"data": ["world"]})
            assert r.status_code == 200, r.text
            assert _wait_for(lambda: targets), "the run was never considered"
        assert targets == [None]
        assert not spaces_storage.files
        assert not hub.files

    def test_an_expired_viewer_token_reaches_the_browser_as_401(
        self, recording_app, spaces_storage
    ):
        """The frontend asks the Space page for a new token on a 401."""
        client, hub, io = recording_app
        spaces_storage.status = 401
        r = client.get(
            "/gradio_api/run-history/records?bucket=spaces",
            headers={"x-hf-viewer-token": "expired-tok"},
        )
        assert r.status_code == 401, r.text

    def test_a_hub_failure_does_not_fail_the_prediction(self, recording_app):
        client, hub, io = recording_app
        hub.fail_next_add_paths = None
        hub.batch_bucket_files = MagicMock(side_effect=RuntimeError("hub down"))
        r = client.post(
            "/gradio_api/run/greet",
            json={"data": ["world"]},
            headers={"X-Gradio-History-Bucket": "alice/hist"},
        )
        assert r.status_code == 200
        assert r.json()["data"] == ["hello world"]

    def test_a_password_textbox_is_recorded_empty(self, monkeypatch):
        monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
        hub = FakeHub()
        io = gr.Interface(
            lambda prompt, key: (prompt, key, gr.Textbox(type="password", value=key)),
            ["text", gr.Textbox(type="password")],
            ["text", gr.Textbox(type="password"), "text"],
            api_name="ask",
        )
        app, _, _ = io.launch(prevent_thread_lock=True, executor="thread")
        try:
            with (
                patch("gradio.history.resolve_token", return_value="tok"),
                patch("gradio.history.HfApi", return_value=hub),
                TestClient(app) as client,
            ):
                r = client.post(
                    "/gradio_api/run/ask",
                    json={"data": ["hi", "sk-secret"]},
                    headers={"X-Gradio-History-Bucket": "alice/hist"},
                )
                assert r.status_code == 200, r.text
                assert _wait_for(lambda: len(hub.files) == 1)
                (record,) = [json.loads(v) for v in hub.files.values()]
                assert record["inputs"] == ["hi", None]
                assert record["outputs"] == ["hi", None, None]
                assert "sk-secret" not in json.dumps(record)
        finally:
            io.close()
            close_all()

    def test_a_password_is_blanked_in_the_gateway_too(self):
        """The gateway holds a stand-in for each component, whose `type` is the
        component's name, so the textbox's own type is read from its config."""
        from gradio.processing.gateway import app_block
        from gradio.route_utils import _blank_passwords

        text, password = (
            app_block({"id": i, "type": "textbox", "props": {"type": type}})
            for i, type in enumerate(["text", "password"])
        )
        blocks = {0: text, 1: password}
        assert _blank_passwords([text, password], blocks, ["hi", "sk-secret"]) == [
            "hi",
            None,
        ]
        update = {"__type__": "update", "type": "password", "value": "sk-secret"}
        assert _blank_passwords([text, text], blocks, ["hi", update]) == ["hi", None]

    def test_an_input_stream_is_recorded_once_without_its_chunk(self, monkeypatch):
        monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
        hub = FakeHub()
        calls = []

        def on_chunk(chunk, threshold):
            calls.append(chunk)
            return f"{len(calls)} chunks at {threshold}"

        with gr.Blocks() as demo:
            mic = gr.Audio(sources=["microphone"], streaming=True)
            threshold = gr.Number(3)
            out = gr.Textbox()
            mic.stream(on_chunk, [mic, threshold], out)

        app, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
        completed = None
        try:
            with (
                patch("gradio.history.resolve_token", return_value="tok"),
                patch("gradio.history.HfApi", return_value=hub),
                httpx2.Client(base_url=local_url, timeout=30) as client,
            ):
                with open("test/test_files/audio_sample.wav", "rb") as f:
                    (path,) = client.post(
                        "/gradio_api/upload", files={"files": f}
                    ).json()
                chunk = {"path": path, "meta": {"_type": "gradio.FileData"}}
                body = {"data": [chunk, 3], "fn_index": 0, "session_hash": "s"}
                event_id = client.post(
                    "/gradio_api/queue/join",
                    json=body,
                    headers={"X-Gradio-History-Bucket": "alice/hist"},
                ).json()["event_id"]
                chunks = 1
                with client.stream(
                    "GET", "/gradio_api/queue/data", params={"session_hash": "s"}
                ) as sse:
                    for line in sse.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        msg = json.loads(line[5:])
                        if msg["msg"] == "process_streaming":
                            if chunks < 3:
                                chunks += 1
                                client.post(f"/gradio_api/stream/{event_id}", json=body)
                            else:
                                client.post(f"/gradio_api/stream/{event_id}/close")
                        elif msg["msg"] == "process_completed":
                            completed = msg
                            break
                assert _wait_for(lambda: hub.files and not app.state.history_tasks), (
                    "no record was written"
                )
        finally:
            demo.close()
            close_all()

        assert completed is not None
        assert len(calls) == 3
        (path,) = list(hub.files)
        record = json.loads(hub.files[path])
        assert record["inputs"] == [None, 3]
        assert record["outputs"] == completed["output"]["data"]

    def test_timer_and_load_runs_are_not_recorded(self):
        hub = FakeHub()
        with gr.Blocks() as demo:
            timer = gr.Timer(1)
            button = gr.Button()
            out = gr.Textbox()
            gr.on(
                [button.click, timer.tick], lambda: "x", None, out, api_name="story"
            ).then(lambda: "y", None, out, api_name="after_story")
            demo.load(lambda: "z", None, out, api_name="on_load")
        app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
        with (
            patch("gradio.history.resolve_token", return_value="tok"),
            patch("gradio.history.HfApi", return_value=hub),
            TestClient(app) as client,
        ):
            headers = {"X-Gradio-History-Bucket": "alice/hist"}
            for api_name, trigger_id in [
                ("story", timer._id),
                ("after_story", timer._id),
                ("on_load", demo._id),
                ("story", button._id),
                ("after_story", button._id),
                ("story", None),
            ]:
                r = client.post(
                    f"/gradio_api/run/{api_name}",
                    json={"data": [], "trigger_id": trigger_id},
                    headers=headers,
                )
                assert r.status_code == 200, r.text
            assert _wait_for(lambda: len(hub.files) == 3)
            import time as _time

            _time.sleep(0.3)
            endpoints = sorted(path.split("/")[2] for path in hub.files)
            assert endpoints == ["after_story", "story", "story"], sorted(hub.files)
        demo.close()
        close_all()

    def test_a_batch_is_recorded_per_user_in_their_own_bucket(self, monkeypatch):
        monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
        hubs: dict[str, FakeHub] = defaultdict(FakeHub)
        started, release = threading.Event(), threading.Event()
        batches = []

        def upper(texts):
            batches.append(list(texts))
            started.set()
            release.wait(10)
            return [[t.upper() for t in texts]]

        with gr.Blocks() as demo:
            t = gr.Textbox()
            o = gr.Textbox()
            gr.Button().click(
                upper, t, o, batch=True, max_batch_size=2, concurrency_limit=1
            )

        def stored():
            return {
                (token, hub.bucket_of[path]): json.loads(data)
                for token, hub in list(hubs.items())
                for path, data in list(hub.files.items())
            }

        # Each user's token is distinct, so a run saved with someone else's
        # credentials lands under the wrong key.
        with (
            patch(
                "gradio.history.resolve_token",
                side_effect=lambda request, app=None: f"tok-{request.session_hash}",
            ),
            patch("gradio.history.HfApi", side_effect=lambda token: hubs[token]),
        ):
            _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
            try:
                with httpx2.Client(base_url=local_url, timeout=30) as client:

                    def join(text, session_hash, headers=None):
                        body = {
                            "data": [text],
                            "fn_index": 0,
                            "session_hash": session_hash,
                        }
                        r = client.post(
                            "/gradio_api/queue/join", json=body, headers=headers
                        )
                        assert r.status_code == 200, r.text

                    # Keep the worker busy so the next two events form one batch.
                    join("busy", "busy")
                    assert started.wait(10)
                    join(
                        "alice's secret", "a", {"X-Gradio-History-Bucket": "alice/hist"}
                    )
                    join("bob's secret", "b", {"X-Gradio-History-Bucket": "bob/hist"})
                    release.set()
                    assert _wait_for(lambda: len(stored()) == 2), "missing records"
            finally:
                release.set()
                demo.close()
                close_all()

        assert ["alice's secret", "bob's secret"] in batches
        records = stored()
        assert set(records) == {("tok-a", "alice/hist"), ("tok-b", "bob/hist")}
        assert records["tok-a", "alice/hist"]["inputs"] == ["alice's secret"]
        assert records["tok-a", "alice/hist"]["outputs"] == ["ALICE'S SECRET"]
        assert records["tok-b", "bob/hist"]["inputs"] == ["bob's secret"]
        assert records["tok-b", "bob/hist"]["outputs"] == ["BOB'S SECRET"]

    def test_a_batch_skips_only_its_timer_runs(self, monkeypatch):
        monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
        hub = FakeHub()
        started, release = threading.Event(), threading.Event()
        batches = []

        def upper(texts):
            batches.append(list(texts))
            started.set()
            release.wait(10)
            return [[t.upper() for t in texts]]

        with gr.Blocks() as demo:
            timer = gr.Timer(1, active=False)
            button = gr.Button()
            t = gr.Textbox()
            o = gr.Textbox()
            gr.on(
                [button.click, timer.tick],
                upper,
                t,
                o,
                batch=True,
                max_batch_size=2,
                concurrency_limit=1,
            )

        with (
            patch("gradio.history.resolve_token", return_value="tok"),
            patch("gradio.history.HfApi", return_value=hub),
        ):
            _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
            try:
                with httpx2.Client(base_url=local_url, timeout=30) as client:

                    def join(text, trigger_id):
                        body = {
                            "data": [text],
                            "fn_index": 0,
                            "session_hash": text,
                            "trigger_id": trigger_id,
                        }
                        r = client.post(
                            "/gradio_api/queue/join",
                            json=body,
                            headers={"X-Gradio-History-Bucket": "alice/hist"},
                        )
                        assert r.status_code == 200, r.text

                    # Keep the worker busy so the next two events form one batch.
                    join("busy", timer._id)
                    assert started.wait(10)
                    join("clicked", button._id)
                    join("ticked", timer._id)
                    release.set()
                    assert _wait_for(lambda: hub.files), "missing record"
                    import time as _time

                    _time.sleep(0.3)
            finally:
                release.set()
                demo.close()
                close_all()

        assert ["clicked", "ticked"] in batches
        records = [json.loads(data) for data in hub.files.values()]
        assert [record["inputs"] for record in records] == [["clicked"]]

    def test_split_batched_run(self):
        alice, bob = gr.Request(username="alice"), gr.Request(username="bob")
        # A direct batched call has one caller for every sample.
        assert _split_batched_run(
            alice, [["x", "y"]], [["X", "Y"]], has_outputs=True
        ) == [(alice, ["x"], ["X"]), (alice, ["y"], ["Y"])]
        # A function without outputs still records each sample.
        assert _split_batched_run(
            [alice, bob], [["x", "y"]], [], has_outputs=False
        ) == [(alice, ["x"], []), (bob, ["y"], [])]
        # Anything that does not line up is dropped, not guessed.
        assert (
            _split_batched_run(
                [alice, bob], [["x", "y", "z"]], [["X", "Y", "Z"]], has_outputs=True
            )
            == []
        )
        assert (
            _split_batched_run([alice, bob], [["x", "y"]], [], has_outputs=True) == []
        )


# ------------------------------------------------- end-to-end: workflow canvas


WORKFLOW_GRAPH = {
    "schema_version": "2",
    "references": [
        {
            "id": "prompt",
            "role": "reference",
            "label": "Prompt",
            "asset_type": "text",
            "inputs": [{"id": "in", "label": "Text", "type": "text"}],
            "outputs": [{"id": "out", "label": "Text", "type": "text"}],
            "data": {"out": "a cat"},
        }
    ],
    "operators": [
        {
            "id": "gen",
            "role": "operator",
            "kind": "model",
            "model_id": "some/model",
            "pipeline_tag": "text-to-image",
            "inputs": [
                {"id": "prompt", "label": "Prompt", "type": "text", "required": True}
            ],
            "outputs": [
                {"id": "out_0", "label": "Image", "type": "image", "output_index": 0}
            ],
            "data": {},
        }
    ],
    "subjects": [
        {
            "id": "result",
            "role": "subject",
            "label": "Result Image",
            "asset_type": "image",
            "inputs": [{"id": "in", "label": "Image", "type": "image"}],
            "outputs": [{"id": "out", "label": "Image", "type": "image"}],
            "data": {},
        }
    ],
    "edges": [
        {
            "id": "e1",
            "from_node_id": "prompt",
            "from_port_id": "out",
            "to_node_id": "gen",
            "to_port_id": "prompt",
            "type": "text",
        },
        {
            "id": "e2",
            "from_node_id": "gen",
            "from_port_id": "out_0",
            "to_node_id": "result",
            "to_port_id": "in",
            "type": "image",
        },
    ],
}


@pytest.fixture
def workflow_app(tmp_path, monkeypatch):
    monkeypatch.delenv("GRADIO_HISTORY_BUCKET", raising=False)
    monkeypatch.delenv("GRADIO_HISTORY_APP_KEY", raising=False)
    monkeypatch.delenv("SPACE_ID", raising=False)
    graph = tmp_path / "wf.json"
    graph.write_text(json.dumps(WORKFLOW_GRAPH))
    hub = FakeHub()
    with pytest.warns(UserWarning):
        wf = gr.Workflow(graph=str(graph))
    app, _, _ = wf.launch(prevent_thread_lock=True)
    canvas = next(b for b in wf.blocks.values() if type(b).__name__ == "WorkflowCanvas")
    with (
        patch("gradio.history.resolve_token", return_value="tok"),
        patch("gradio.history.HfApi", return_value=hub),
        TestClient(app) as client,
    ):
        yield client, hub, wf, canvas._id
    wf.close()
    close_all()


def _call_server_fn(client, component_id, fn_name, data):
    return client.post(
        "/gradio_api/component_server/",
        json={
            "session_hash": "test-session",
            "component_id": component_id,
            "fn_name": fn_name,
            "data": data,
        },
    )


class TestWorkflowRecording:
    def test_canvas_run_uses_the_metadata_the_canvas_already_has(self, workflow_app):
        client, hub, wf, cid = workflow_app
        r = _call_server_fn(
            client,
            cid,
            "record_workflow_run",
            [
                "alice/hist",
                "Result Image",
                {
                    "prompt": {
                        "value": "a cat",
                        "label": "Prompt",
                        "type": "text",
                        "port_id": "out",
                    }
                },
                {
                    "result": {
                        "value": "generated",
                        "label": "Result Image",
                        "type": "image",
                        "port_id": "in",
                    }
                },
            ],
        )
        assert r.status_code == 200, r.text
        payload = json.loads(r.json())
        assert "error" not in payload, payload
        assert payload["record"]["endpoint"] == "Result-Image"

        assert _wait_for(lambda: len(hub.files) == 1)
        (path,) = list(hub.files)
        app_id = __import__("gradio").history.app_id_of(wf)
        assert path.startswith(f"runs/{app_id}/Result-Image/")

        record = json.loads(hub.files[path])
        assert record["inputs"]["prompt"]["label"] == "Prompt"
        assert record["inputs"]["prompt"]["type"] == "text"
        assert record["inputs"]["prompt"]["port_id"] == "out"
        assert record["outputs"]["result"]["label"] == "Result Image"
        assert record["outputs"]["result"]["type"] == "image"

    def test_client_cannot_choose_record_metadata(self, workflow_app):
        client, hub, _wf, cid = workflow_app
        _call_server_fn(
            client,
            cid,
            "record_workflow_run",
            [
                "alice/hist",
                "result",
                {"record_id": "attacker-chosen", "started_at": "yesterday"},
                {"result": {"value": "y", "type": "text"}},
            ],
        )
        assert _wait_for(lambda: len(hub.files) == 1)
        (path,) = list(hub.files)
        record = json.loads(hub.files[path])
        assert record["record_id"] != "attacker-chosen"
        assert record["started_at"] != "yesterday"

    def test_internal_dependencies_are_not_recorded(self, monkeypatch):
        """Parity with the browser-local history, which records only the
        endpoints the API page documents. Example loaders, clear buttons and
        friends fire on page load and would otherwise fill the bucket."""
        hub = FakeHub()
        with gr.Blocks() as demo:
            box = gr.Textbox()
            out = gr.Textbox()
            gr.Button().click(
                lambda x: x, box, out, api_name="public_one", api_visibility="public"
            )
            gr.Button().click(lambda x: x, box, out, api_visibility="private")
        app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
        internal = next(f for f in demo.fns.values() if f.api_visibility != "public")
        with (
            patch("gradio.history.resolve_token", return_value="tok"),
            patch("gradio.history.HfApi", return_value=hub),
            TestClient(app) as client,
        ):
            headers = {"X-Gradio-History-Bucket": "alice/hist"}
            r = client.post(
                f"/gradio_api/run/{internal._id}",
                json={"data": ["x"], "fn_index": internal._id},
                headers=headers,
            )
            # The event really ran; it was the recorder that declined it.
            assert r.status_code == 200, r.text
            import time as _time

            _time.sleep(0.3)
            assert hub.files == {}, "an internal dependency was recorded"

            client.post(
                "/gradio_api/run/public_one",
                json={"data": ["x"]},
                headers=headers,
            )
            assert _wait_for(lambda: len(hub.files) == 1)
        demo.close()
        close_all()


def _hub_tokens(hub):
    """Patches the Hub client and records the token each call was made with."""
    tokens: list[str | None] = []

    def make_api(token=None, **kw):
        tokens.append(token)
        return hub

    return tokens, patch("gradio.history.HfApi", side_effect=make_api)


def test_the_hosts_saved_token_is_never_used_by_request_origin():
    """Not by a browser on localhost, a share proxy or a LAN visitor: where a
    request seems to come from is not a credential."""
    from gradio.routes import App

    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)
    url = "/gradio_api/run-history/records?bucket=alice/hist"

    with patch("gradio.workflow._get_locally_saved_hf_token", return_value="hf_local"):
        for base_url, client in [
            ("http://localhost", ("127.0.0.1", 50000)),
            ("https://example.gradio.live", ("127.0.0.1", 50000)),
            ("http://localhost", ("192.168.1.50", 50000)),
        ]:
            r = TestClient(app, base_url=base_url, client=client).get(url)
            assert r.status_code == 401, (base_url, client)
    close_all()


def test_a_token_given_on_connect_is_used_for_that_browsers_history():
    from gradio.routes import App

    hub = FakeHub()
    history_mod._ensured.clear()
    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)
    tokens, hf_api = _hub_tokens(hub)

    with hf_api:
        client = TestClient(app)
        r = client.post(
            "/gradio_api/run-history/connect",
            json={"bucket_id": "alice/hist", "token": " hf_alice "},
        )
        assert r.status_code == 200, r.text
        assert hub.created == ["alice/hist"]
        secure_name, unsecure_name = history_mod.token_cookie_names(app)
        set_cookies = r.headers.get_list("set-cookie")
        assert any(
            c.startswith(f"{secure_name}=hf_alice;")
            and "HttpOnly" in c
            and "Secure" in c
            for c in set_cookies
        )
        assert any(
            c.startswith(f"{unsecure_name}=hf_alice;") and "HttpOnly" in c
            for c in set_cookies
        )

        r = client.get("/gradio_api/run-history/records?bucket=alice/hist")
        assert r.status_code == 200, r.text
        assert set(tokens) == {"hf_alice"}

        # Another browser has no token of its own.
        r = TestClient(app).get("/gradio_api/run-history/records?bucket=alice/hist")
        assert r.status_code == 401
    close_all()


def test_a_rejected_token_is_not_kept():
    from gradio.routes import App

    error = RuntimeError("unauthorized")
    error.response = MagicMock(status_code=401)  # type: ignore[attr-defined]
    hub = FakeHub()
    hub.create_bucket = MagicMock(side_effect=error)  # type: ignore[method-assign]
    history_mod._ensured.clear()
    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)

    with patch("gradio.history.HfApi", return_value=hub):
        r = TestClient(app).post(
            "/gradio_api/run-history/connect",
            json={"bucket_id": "alice/hist", "token": "hf_wrong"},
        )
    assert r.status_code == 401
    assert "set-cookie" not in r.headers
    close_all()


def test_a_token_cookie_only_works_for_the_app_that_set_it():
    from gradio.routes import App

    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)
    with gr.Blocks() as other_demo:
        gr.Textbox()
    other_app = App.create_app(other_demo)
    other_name, _ = history_mod.token_cookie_names(other_app)

    client = TestClient(app, cookies={other_name: "hf_other"})
    r = client.get("/gradio_api/run-history/records?bucket=alice/hist")
    assert r.status_code == 401
    close_all()


def test_a_recorded_run_uses_the_browsers_token():
    hub = FakeHub()
    history_mod._ensured.clear()
    io = gr.Interface(lambda x: x, "text", "text", api_name="echo")
    app, _, _ = io.launch(prevent_thread_lock=True, executor="thread")
    tokens, hf_api = _hub_tokens(hub)
    secure_name, _ = history_mod.token_cookie_names(app)

    with hf_api, TestClient(app, cookies={secure_name: "hf_alice"}) as client:
        r = client.post(
            "/gradio_api/run/echo",
            json={"data": ["hi"]},
            headers={"X-Gradio-History-Bucket": "alice/hist"},
        )
        assert r.status_code == 200, r.text
        assert _wait_for(lambda: len(hub.files) == 1), "no record was written"
        assert set(tokens) == {"hf_alice"}
    io.close()
    close_all()


def test_an_oauth_session_is_only_used_on_a_space():
    """Off Spaces, signing in is mocked with a token the Hub rejects, so it must
    not stand in for a real token, or the visitor never gets asked for one."""
    from gradio.routes import App

    hub = FakeHub()
    with gr.Blocks() as demo:
        gr.Textbox()
    app = App.create_app(demo)
    tokens, hf_api = _hub_tokens(hub)
    url = "/gradio_api/run-history/records?bucket=alice/hist"
    session = {"access_token": "oauth-token"}

    with (
        hf_api,
        patch("starlette.requests.Request.session", new_callable=PropertyMock),
        patch("gradio.oauth._get_valid_oauth_info_from_session", return_value=session),
    ):
        assert TestClient(app).get(url).status_code == 401
        with patch("gradio.history.get_space", return_value="user/space"):
            assert TestClient(app).get(url).status_code == 200
    assert set(tokens) == {"oauth-token"}
    close_all()


def test_oauth_is_available_only_on_a_space_with_a_login_button():
    with gr.Blocks() as with_login:
        gr.LoginButton()
    with gr.Blocks() as without_login:
        gr.Textbox()

    assert with_login.get_config_file()["oauth_available"] is False
    with_login.space_id = without_login.space_id = "user/space"
    assert with_login.get_config_file()["oauth_available"] is True
    assert without_login.get_config_file()["oauth_available"] is False


def _app_with_history():
    from gradio.routes import App

    with gr.Blocks() as demo:
        gr.Textbox()
    return App.create_app(demo)


def test_a_read_only_token_is_not_kept():
    """create_bucket(exist_ok=True) succeeds for an existing bucket even when the
    token can only read it, so connect has to try a write."""
    error = RuntimeError("forbidden")
    error.response = MagicMock(status_code=403)  # type: ignore[attr-defined]
    hub = FakeHub()
    hub.batch_bucket_files = MagicMock(side_effect=error)  # type: ignore[method-assign]
    history_mod._ensured.clear()
    app = _app_with_history()

    with patch("gradio.history.HfApi", return_value=hub):
        r = TestClient(app).post(
            "/gradio_api/run-history/connect",
            json={"bucket_id": "alice/hist", "token": "hf_read_only"},
        )
    assert r.status_code == 403
    assert "set-cookie" not in r.headers
    close_all()


def test_the_write_check_leaves_nothing_behind():
    hub = FakeHub()
    history_mod._ensured.clear()
    app = _app_with_history()

    with patch("gradio.history.HfApi", return_value=hub):
        r = TestClient(app).post(
            "/gradio_api/run-history/connect",
            json={"bucket_id": "alice/hist", "token": "hf_alice"},
        )
    assert r.status_code == 200
    assert hub.files == {}
    close_all()


def test_another_site_cannot_set_or_clear_the_token():
    """Gradio's CORS lets other origins call the API with the visitor's
    cookies, so a cross-site request could otherwise plant its own token."""
    hub = FakeHub()
    history_mod._ensured.clear()
    app = _app_with_history()
    client = TestClient(app, base_url="https://app.hf.space")
    body = {"bucket_id": "attacker/b", "token": "hf_attacker"}

    with patch("gradio.history.HfApi", return_value=hub):
        for path in ("connect", "disconnect"):
            r = client.post(
                f"/gradio_api/run-history/{path}",
                json=body,
                headers={"Origin": "https://attacker.example"},
            )
            assert r.status_code == 403, path
            assert "set-cookie" not in r.headers
        # A no-cors request can only send a "simple" content type, or none,
        # which FastAPI still parses as JSON.
        for content_type in (None, "text/plain"):
            headers = {"Origin": "https://app.hf.space"}
            if content_type:
                headers["Content-Type"] = content_type
            r = client.post(
                "/gradio_api/run-history/connect",
                content=json.dumps(body),
                headers=headers,
            )
            assert r.status_code in (415, 422), content_type
            assert "set-cookie" not in r.headers
        r = client.post(
            "/gradio_api/run-history/connect",
            json=body,
            headers={"Origin": "https://app.hf.space"},
        )
        assert r.status_code == 200
    close_all()


@pytest.mark.parametrize("route", ["disconnect", "logout"])
def test_disconnecting_or_signing_out_forgets_the_token(route):
    app = _app_with_history()
    secure_name, unsecure_name = history_mod.token_cookie_names(app)
    client = TestClient(app, follow_redirects=False)

    if route == "disconnect":
        r = client.post("/gradio_api/run-history/disconnect", json={})
    else:
        r = client.get("/logout")
    cleared = [c for c in r.headers.get_list("set-cookie") if "Max-Age=0" in c]
    assert any(c.startswith(f"{secure_name}=") for c in cleared)
    assert any(c.startswith(f"{unsecure_name}=") for c in cleared)
    close_all()


def test_signing_in_wins_over_a_pasted_token():
    """A revoked or expired pasted token must not block a visitor who signs in."""
    hub = FakeHub()
    app = _app_with_history()
    secure_name, _ = history_mod.token_cookie_names(app)
    tokens, hf_api = _hub_tokens(hub)

    with (
        hf_api,
        patch("gradio.history.get_space", return_value="user/space"),
        patch("starlette.requests.Request.session", new_callable=PropertyMock),
        patch(
            "gradio.oauth._get_valid_oauth_info_from_session",
            return_value={"access_token": "oauth-token"},
        ),
    ):
        r = TestClient(app, cookies={secure_name: "hf_revoked"}).get(
            "/gradio_api/run-history/records?bucket=alice/hist"
        )
    assert r.status_code == 200
    assert set(tokens) == {"oauth-token"}
    close_all()
