"""`launch(replicas="auto")`: the gateway adds and retires app processes."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any, cast

import httpx2
import pytest
from gradio_client import Client

from .process_tree import needs_replicas

pytestmark = needs_replicas

APP = """
import os, time
import gradio as gr

MODEL = []

def predict(delay: float) -> str:
    MODEL.append(1)
    time.sleep(delay)
    return f"{os.getpid()} {len(MODEL)}"

demo = gr.Interface(predict, "number", "text", api_name="predict")
demo.launch(server_port=int(os.environ["PORT"]), replicas="auto")
"""

STREAM_APP = """
import os, time
import gradio as gr

def predict(delay: float) -> str:
    time.sleep(delay)
    return str(os.getpid())

def on_chunk(chunk):
    return str(os.getpid())

with gr.Blocks() as demo:
    delay = gr.Number()
    out = gr.Textbox()
    gr.Button().click(predict, delay, out, api_name="predict")
    mic = gr.Audio(sources=["microphone"], streaming=True)
    chunk = gr.Textbox()
    mic.stream(on_chunk, chunk, out, concurrency_limit=1)
demo.launch(server_port=int(os.environ["PORT"]), replicas="auto")
"""


SLOW_ROUTE_APP = """
import os, time
import gradio as gr

app = gr.Server()

@app.get("/slow")
def slow():
    time.sleep(4)
    return {"pid": os.getpid()}

app.launch(server_port=int(os.environ["PORT"]), replicas="auto")
"""

GROUP_APP = APP.replace('replicas="auto"', 'autoscale_group=os.environ["GROUP"]')


def free_port():
    """A port the OS reports free. It is outside the 7860+ range that other
    tests' `launch()` calls scan, so a parallel test can't take it first."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def launch(tmp_path):
    processes = []

    def start(port, app=APP, **env):
        path = tmp_path / f"app{len(processes)}.py"
        path.write_text(app)
        process = subprocess.Popen(
            [sys.executable, str(path)],
            env={**os.environ, "PORT": str(port), **env},
            start_new_session=True,
        )
        processes.append(process)
        url = f"http://127.0.0.1:{port}/"
        deadline = time.monotonic() + 120
        while True:
            try:
                Client(url, verbose=False)
                return url
            except Exception:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise
                time.sleep(0.5)

    yield start
    for process in processes:
        os.killpg(process.pid, 15)
        process.wait(timeout=30)


def burst(url, delay, count):
    """`count` calls at once, each from its own session, as from new tabs."""

    def call(_):
        return Client(url, verbose=False).predict(delay, api_name="/predict")

    with ThreadPoolExecutor(count) as pool:
        return {result.split()[0] for result in pool.map(call, range(count))}


def test_auto_adds_a_replica_under_backlog_and_retires_it_when_idle(launch):
    url = launch(
        free_port(),
        GRADIO_AUTOSCALE_BACKLOG_SECONDS="0.1",
        GRADIO_AUTOSCALE_IDLE_SECONDS="2",
        GRADIO_AUTOSCALE_COOLDOWN_SECONDS="1",
    )
    client = Client(url, verbose=False)
    first = [client.predict(0.3, api_name="/predict") for _ in range(4)]
    assert [r.split()[1] for r in first] == ["1", "2", "3", "4"]
    deadline = time.monotonic() + 90
    while len(burst(url, 0.4, 8)) < 2:
        assert time.monotonic() < deadline, "no replica was added"
    deadline = time.monotonic() + 30
    while True:
        status = httpx2.get(f"{url}gradio_api/processes").json()
        if len(status["processes"]) == 1:
            break
        assert time.monotonic() < deadline, "the idle replica was not retired"
        time.sleep(0.5)
    reasons = [event["reason"] for event in status["autoscale"]["events"]]
    assert "Replica ready" in reasons
    assert "Idle replica retired" in reasons
    assert burst(url, 0.1, 2) == {first[0].split()[0]}


@pytest.mark.skipif(sys.platform == "win32", reason="the launching process execs")
def test_auto_scales_to_zero_and_starts_a_process_for_the_next_event(launch):
    url = launch(
        free_port(),
        GRADIO_AUTOSCALE_MIN_REPLICAS="0",
        GRADIO_AUTOSCALE_ZERO_IDLE_SECONDS="2",
    )
    client = Client(url, verbose=False)
    first = client.predict(0.1, api_name="/predict").split()
    deadline = time.monotonic() + 30
    while httpx2.get(f"{url}gradio_api/processes").json()["processes"]:
        assert time.monotonic() < deadline, "the idle app did not scale to zero"
        time.sleep(0.5)
    # The gateway still serves the page, and the launching process, which
    # handed over, is still there for the fixture to stop
    assert httpx2.get(url).status_code == 200
    again = client.predict(0.1, api_name="/predict").split()
    assert again[0] != first[0]
    assert again[1] == "1"
    assert client.predict(0.1, api_name="/predict").split() == [again[0], "2"]
    status = httpx2.get(f"{url}gradio_api/processes").json()
    assert [process["pid"] for process in status["processes"]] == [int(again[0])]
    reasons = [event["reason"] for event in status["autoscale"]["events"]]
    assert reasons == [
        "Idle: scaled to zero",
        "Starting a process for a request",
        "Process started",
    ]


def stream(url, session_hash, chunks, outputs):
    """A stream from a new session that sends `chunks` more chunks, one every
    0.3 s as a webcam does, then closes. Records each chunk's output."""
    with httpx2.Client(base_url=url, timeout=30) as client:
        body = {"data": ["0"], "fn_index": 1, "session_hash": session_hash}
        event_id = client.post("gradio_api/queue/join", json=body).json()["event_id"]
        params = {"session_hash": session_hash}
        with client.stream("GET", "gradio_api/queue/data", params=params) as sse:
            for line in sse.iter_lines():
                if not line.startswith("data:"):
                    continue
                message = json.loads(line[5:])
                if message["msg"] == "process_completed":
                    return
                if message["msg"] != "process_streaming":
                    continue
                outputs.append(message["output"]["data"][0])
                time.sleep(0.3)
                if len(outputs) <= chunks:
                    body["data"] = [str(len(outputs))]
                    client.post(f"gradio_api/stream/{event_id}", json=body)
                else:
                    client.post(f"gradio_api/stream/{event_id}/close")


def test_auto_keeps_a_replica_that_is_running_a_stream(launch):
    url = launch(
        free_port(),
        app=STREAM_APP,
        GRADIO_AUTOSCALE_BACKLOG_SECONDS="0.1",
        GRADIO_AUTOSCALE_IDLE_SECONDS="1",
        GRADIO_AUTOSCALE_COOLDOWN_SECONDS="1",
    )
    client = Client(url, verbose=False)
    for _ in range(4):
        client.predict(0.3, api_name="/predict")
    deadline = time.monotonic() + 90
    while len(burst(url, 0.4, 8)) < 2:
        assert time.monotonic() < deadline, "no replica was added"
    outputs = {"a": [], "b": []}
    streams = [
        threading.Thread(target=stream, args=(url, key, 15, outputs[key]), daemon=True)
        for key in outputs
    ]
    for thread in streams:
        thread.start()
    while any(thread.is_alive() for thread in streams):
        status = httpx2.get(f"{url}gradio_api/processes").json()
        assert len(status["processes"]) == 2, "a replica was retired mid-stream"
        time.sleep(0.25)
    assert outputs["a"][0] != outputs["b"][0]
    assert len(outputs["a"]) == len(outputs["b"]) == 16
    deadline = time.monotonic() + 30
    while len(httpx2.get(f"{url}gradio_api/processes").json()["processes"]) > 1:
        assert time.monotonic() < deadline, "the idle replica was not retired"
        time.sleep(0.5)


def processes(url):
    return httpx2.get(f"{url}gradio_api/processes").json()


def reasons(url):
    return [event["reason"] for event in processes(url)["autoscale"]["events"]]


def scaled_to_zero(url, seconds=30):
    deadline = time.monotonic() + seconds
    while processes(url)["processes"]:
        assert time.monotonic() < deadline, "the idle app did not scale to zero"
        time.sleep(0.25)


# With the whole device held in reserve no app ever finds enough free memory,
# so one that starts a process always asks its group to make room
NO_ROOM = {
    "GRADIO_AUTOSCALE_RESERVE_FRACTION": "1",
    "GRADIO_AUTOSCALE_ZERO_IDLE_SECONDS": "2",
}


@pytest.mark.skipif(sys.platform == "win32", reason="groups use Unix sockets")
def test_group_app_has_an_idle_app_scale_to_zero_to_make_room(launch):
    group = {
        "GROUP": f"test-{uuid.uuid4()}",
        "GRADIO_AUTOSCALE_GROUP_PROTECT_SECONDS": "0",
    }
    idle = launch(free_port(), app=GROUP_APP, **group)
    waking = launch(free_port(), app=GROUP_APP, **group, **NO_ROOM)
    assert processes(idle)["autoscale"]["group"] == group["GROUP"]
    assert processes(idle)["autoscale"]["min_replicas"] == 0
    first = Client(idle, verbose=False).predict(0.1, api_name="/predict").split()
    client = Client(waking, verbose=False)
    client.predict(0.1, api_name="/predict")
    scaled_to_zero(waking)
    assert [p["pid"] for p in processes(idle)["processes"]] == [int(first[0])]
    assert client.predict(0.1, api_name="/predict").split()[1] == "1"
    assert processes(idle)["processes"] == []
    assert "Scaled to zero to make room for an app of the group" in reasons(idle)
    assert "Asked an idle app of the group to scale to zero" in reasons(waking)
    # The app that made room starts a process again for its next event
    again = Client(idle, verbose=False).predict(0.1, api_name="/predict").split()
    assert again[0] != first[0]
    assert again[1] == "1"


@pytest.mark.skipif(sys.platform == "win32", reason="groups use Unix sockets")
def test_group_app_waits_for_a_busy_app_and_leaves_it_running(launch):
    group = {
        "GROUP": f"test-{uuid.uuid4()}",
        "GRADIO_AUTOSCALE_GROUP_PROTECT_SECONDS": "0",
    }
    busy = launch(free_port(), app=GROUP_APP, **group)
    waking = launch(
        free_port(),
        app=GROUP_APP,
        **group,
        **NO_ROOM,
        GRADIO_AUTOSCALE_GROUP_WAIT_SECONDS="1",
    )
    client = Client(waking, verbose=False)
    client.predict(0.1, api_name="/predict")
    scaled_to_zero(waking)
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(
            Client(busy, verbose=False).predict, 15, api_name="/predict"
        )
        # The other app must wake while this event runs, however slow the
        # machine: wait until it does
        deadline = time.monotonic() + 30
        while not processes(busy)["processes"][0]["running"]:
            assert time.monotonic() < deadline, "the event did not start"
            time.sleep(0.1)
        assert client.predict(0.1, api_name="/predict").split()[1] == "1"
        assert running.result().split()[1] == "1"
    assert len(processes(busy)["processes"]) == 1
    assert "Waiting for an app of the group to become idle" in reasons(waking)
    assert "Scaled to zero to make room for an app of the group" not in reasons(busy)


@pytest.mark.skipif(sys.platform == "win32", reason="the launching process execs")
def test_a_forwarded_request_keeps_its_process_until_the_response_is_sent(launch):
    url = launch(
        free_port(),
        app=SLOW_ROUTE_APP,
        GRADIO_AUTOSCALE_MIN_REPLICAS="0",
        GRADIO_AUTOSCALE_ZERO_IDLE_SECONDS="1.25",
    )
    response = httpx2.get(f"{url}slow", timeout=30)
    assert response.status_code == 200, response.text
    # Idle is counted from the end of the response
    assert [p["pid"] for p in processes(url)["processes"]] == [response.json()["pid"]]
    scaled_to_zero(url)


def bare_pool(**queue) -> Any:
    from gradio.processing.gateway import Pool

    blocks = SimpleNamespace(_queue=SimpleNamespace(active_jobs=[], **queue))
    return Pool(cast(Any, blocks), "fingerprint", 10)


@pytest.mark.skipif(sys.platform == "win32", reason="scale to zero is not on Windows")
def test_a_start_from_zero_that_takes_too_long_is_stopped(monkeypatch):
    import asyncio

    from gradio.exceptions import Error
    from gradio.processing import gateway

    monkeypatch.setattr(gateway, "WAKE_TIMEOUT", 1)
    pool = bare_pool()
    pool.floor = 0
    pool.command = {
        "argv": [sys.executable, "-c", "import time; time.sleep(120)"],
        "env": dict(os.environ),
    }

    async def two_requests():
        return await asyncio.gather(pool.ready(), pool.ready(), return_exceptions=True)

    errors = asyncio.run(two_requests())
    assert all(isinstance(error, Error) for error in errors)
    assert "did not start a process within" in errors[0].message
    assert not pool.waking
    deadline = time.monotonic() + 10
    while pool.children:
        assert time.monotonic() < deadline, "the stalled process was not stopped"
        time.sleep(0.05)
    assert pool.starting_children == {}


@pytest.mark.skipif(sys.platform == "win32", reason="groups use Unix sockets")
def test_group_app_is_not_started_without_the_group_lock():
    from gradio.processing.group import Group, GroupBusyError

    def record(*args, **kwargs):
        pass

    loading = Group(f"test-{uuid.uuid4()}", "loading", dict, lambda app: False)
    loading.start()
    waking = Group(loading.name, "waking", dict, lambda app: False)
    waking.directory = loading.directory
    try:
        lock = loading.lock(time.monotonic() + 1)
        with pytest.raises(GroupBusyError):
            waking.make_room(lambda: True, 0, record, time.monotonic())
        lock.close()
        waking.make_room(lambda: True, 0, record, time.monotonic() + 1).close()
    finally:
        loading.close()
