import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock, patch

import fastapi
import gradio_client as grc
import httpx2
import pytest
from fastapi.testclient import TestClient

import gradio as gr
from gradio import queueing, utils
from gradio.route_utils import API_PREFIX
from gradio.server_messages import ProcessCompletedMessage


class TestQueueing:
    def test_single_request(self, connect):
        with gr.Blocks() as demo:
            name = gr.Textbox()
            output = gr.Textbox()

            def greet(x):
                return f"Hello, {x}!"

            name.submit(greet, name, output)

        with connect(demo) as client:
            job = client.submit("x", fn_index=0)
            assert job.result() == "Hello, x!"

    def test_all_status_messages(self, connect):
        with gr.Blocks() as demo:
            name = gr.Textbox()
            output = gr.Textbox()

            def greet(x):
                time.sleep(2)
                return f"Hello, {x}!"

            name.submit(greet, name, output, concurrency_limit=2)

        app, local_url, _ = demo.launch(prevent_thread_lock=True)
        test_client = TestClient(app)
        client = grc.Client(local_url)

        client.submit("a", fn_index=0)
        job2 = client.submit("b", fn_index=0)
        client.submit("c", fn_index=0)
        job4 = client.submit("d", fn_index=0)

        sizes = []
        while job4.status().code.value != "FINISHED":
            queue_status = test_client.get(f"{API_PREFIX}/queue/status").json()
            queue_size = queue_status["queue_size"]
            if len(sizes) == 0 or queue_size != sizes[-1]:
                sizes.append(queue_size)
            time.sleep(0.01)

        time.sleep(0.1)
        queue_status = test_client.get(f"{API_PREFIX}/queue/status").json()
        queue_size = queue_status["queue_size"]
        if queue_size != sizes[-1]:
            sizes.append(queue_size)

        assert (
            max(sizes)
            in [
                2,
                3,
                4,
            ]
        )  # Can be 2 - 4, depending on if the workers have picked up jobs before the queue status is checked

        assert min(sizes) == 0
        assert sizes[-1] == 0

        assert job2.result() == "Hello, b!"
        assert job4.result() == "Hello, d!"

    @pytest.mark.parametrize("executor", ["thread", "process"])
    def test_cached_generator_finishes_on_queue_cache_hit(self, connect, executor):
        call_count = 0

        @gr.cache
        def stream_text(text):
            nonlocal call_count
            call_count += 1
            for i in range(len(text)):
                yield text[: i + 1]

        with gr.Blocks() as demo:
            name = gr.Textbox()
            output = gr.Textbox()
            name.submit(stream_text, name, output)

        demo.queue()

        with connect(demo, executor=executor) as client:
            first = client.submit("hello", fn_index=0)
            assert first.result(timeout=5) == "hello"
            assert first.outputs() == ["h", "he", "hel", "hell", "hello"]

            second = client.submit("hello", fn_index=0)
            assert second.result(timeout=5) == "hello"
            assert second.outputs() == ["h", "he", "hel", "hell", "hello"]

        assert call_count == 1
        if executor == "thread":
            assert demo._queue.process_time_per_fn[demo.fns[0]].count == 1

    def test_queue_average_excludes_manual_cache_hits(self, connect):
        def greet(x, c=gr.Cache()):
            hit = c.get(x)
            if hit is not None:
                return hit["value"]
            time.sleep(0.02)
            value = f"Hello, {x}!"
            c.set(x, value=value)
            return value

        with gr.Blocks() as demo:
            name = gr.Textbox()
            output = gr.Textbox()
            name.submit(greet, name, output)

        demo.queue()

        with connect(demo, executor="thread") as client:
            first = client.submit("x", fn_index=0)
            assert first.result(timeout=5) == "Hello, x!"

            second = client.submit("x", fn_index=0)
            assert second.result(timeout=5) == "Hello, x!"

        process_time = demo._queue.process_time_per_fn[demo.fns[0]]
        assert process_time.count == 1
        assert process_time.avg_time >= 0.02

    @pytest.mark.flaky
    @pytest.mark.parametrize(
        "default_concurrency_limit, statuses",
        [
            ("not_set", ["IN_QUEUE", "IN_QUEUE", "PROCESSING"]),
            (None, ["PROCESSING", "PROCESSING", "PROCESSING"]),
            (1, ["IN_QUEUE", "IN_QUEUE", "PROCESSING"]),
            (2, ["IN_QUEUE", "PROCESSING", "PROCESSING"]),
        ],
    )
    def test_default_concurrency_limits(self, default_concurrency_limit, statuses):
        with gr.Blocks() as demo:
            a = gr.Number()
            b = gr.Number()
            output = gr.Number()

            add_btn = gr.Button("Add")

            @add_btn.click(inputs=[a, b], outputs=output)
            def add(x, y):
                time.sleep(4)
                return x + y

        demo.queue(default_concurrency_limit=default_concurrency_limit)
        _, local_url, _ = demo.launch(
            prevent_thread_lock=True,
        )
        client = grc.Client(local_url)

        add_job_1 = client.submit(1, 1, fn_index=0)
        add_job_2 = client.submit(1, 1, fn_index=0)
        add_job_3 = client.submit(1, 1, fn_index=0)

        time.sleep(2)

        add_job_statuses = [add_job_1.status(), add_job_2.status(), add_job_3.status()]
        assert sorted([s.code.value for s in add_job_statuses]) == statuses


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Heartbeat task is not reliably cancelled by the time the SSE stream "
    "loop returns on Windows CI (cancellation does not propagate within a "
    "reasonable wait). Passes on Linux/macOS.",
)
def test_heartbeat_task_cancelled_after_stream_completes():
    """Verify the heartbeat task is cancelled when the SSE stream ends normally."""
    with gr.Blocks() as demo:
        name = gr.Textbox()
        output = gr.Textbox()

        def greet(x):
            return f"Hello, {x}!"

        name.submit(greet, name, output)

    app, _, _ = demo.launch(prevent_thread_lock=True)

    heartbeat_tasks = []
    original_create_task = asyncio.create_task

    def tracking_create_task(coro, **kwargs):
        task = original_create_task(coro, **kwargs)
        heartbeat_tasks.append(task)
        return task

    with TestClient(app) as test_client:
        with patch(
            "gradio.routes.asyncio.create_task", side_effect=tracking_create_task
        ):
            r = test_client.post(
                f"{API_PREFIX}/queue/join",
                json={
                    "data": ["hello"],
                    "fn_index": 0,
                    "event_data": None,
                    "session_hash": "test_heartbeat",
                    "trigger_id": None,
                },
            )
            assert r.status_code == 200

            r = test_client.get(f"{API_PREFIX}/queue/data?session_hash=test_heartbeat")

            # Verify we got a process_completed message
            got_completed = False
            for line in r.iter_lines():
                if "data" in line:
                    data = json.loads(line[5:])
                    if data["msg"] == "process_completed":
                        got_completed = True
            assert got_completed

        assert len(heartbeat_tasks) > 0, "No heartbeat tasks were created"
        for task in heartbeat_tasks:
            assert task.cancelled() or task.done(), (
                "Heartbeat task was not cancelled after stream completed"
            )
    demo.close()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="The readiness probe relies on run_time growing past 0, which the "
    "coarse time.monotonic() on Windows may not register for this trivial "
    "handler.",
)
@pytest.mark.parametrize("end", ["close", "disconnect"])
def test_ending_a_stream_does_not_rerun_its_last_chunk(end):
    calls = []

    def on_chunk(chunk, count):
        calls.append(chunk)
        return f"got {chunk}", count + 1

    with gr.Blocks() as demo:
        mic = gr.Audio(sources=["microphone"], streaming=True)
        chunk = gr.Textbox()
        output = gr.Textbox()
        count = gr.State(0)
        mic.stream(on_chunk, [chunk, count], [output, count])
        # Only a gr.State with .change listeners has its changes reported
        count.change(lambda c: None, count, None)

    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    # A real client rather than TestClient, which would set the event's
    # asyncio signal from another thread and cannot drop an endless response
    client = httpx2.Client(base_url=local_url.rstrip("/") + API_PREFIX, timeout=10)
    try:
        r = client.post(
            "/queue/join",
            json={
                "data": ["a", None],
                "fn_index": 0,
                "event_data": None,
                "session_hash": "sess",
                "trigger_id": None,
            },
        )
        event_id = r.json()["event_id"]
        # End once the first call has returned and the stream waits for its
        # next chunk
        for _ in range(50):
            event = demo._queue.event_ids_to_events.get(event_id)
            if event is not None and event.run_time > 0:
                break
            time.sleep(0.1)
        assert event is not None and event.run_time > 0
        if end == "close":
            assert client.post(f"/stream/{event_id}/close").status_code == 200
        else:
            # The tab closes. Its session (and the stream) is kept for a grace
            # period in case the page comes back, which here ends at once.
            r = client.post("/queue/close", json={"session_hash": "sess"})
            assert r.status_code == 200
            demo._queue.resumable_sessions["sess"].expires_at = 0
        for _ in range(50):
            if event_id not in demo._queue.event_ids_to_events:
                break
            time.sleep(0.1)
        assert event_id not in demo._queue.event_ids_to_events
        assert calls == ["a"]

        if end == "close":
            r = client.get("/queue/data", params={"session_hash": "sess"})
            messages = [
                json.loads(line[5:])
                for line in r.iter_lines()
                if line.startswith("data")
            ]
            completed = [m for m in messages if m["msg"] == "process_completed"]
            assert [m["output"]["data"][0] for m in completed] == ["got a"]
            # The page runs the gr.State's .change listeners for each report,
            # and the last chunk's change went out with that chunk
            reports = [
                m["output"].get("changed_state_ids") or []
                for m in messages
                if m["msg"] in ("process_streaming", "process_completed")
            ]
            assert sum(count._id in ids for ids in reports) == 1
    finally:
        client.close()
        demo.close()


def test_detached_queue_session_can_resume():
    finished = threading.Event()

    with gr.Blocks() as demo:
        start = gr.Button()
        output = gr.Textbox()

        def slow():
            time.sleep(0.05)
            finished.set()
            return "done"

        start.click(slow, None, output)

    demo.queue(default_concurrency_limit=1)
    app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    test_client = TestClient(app)

    try:
        # A client that acknowledges results (and so may resume) has attached
        demo._queue.mark_session_attached("resume_session")
        response = test_client.post(
            f"{API_PREFIX}/queue/join",
            json={
                "data": [],
                "fn_index": 0,
                "event_data": None,
                "session_hash": "resume_session",
                "trigger_id": None,
            },
        )
        assert response.status_code == 200
        event_id = response.json()["event_id"]

        asyncio.run(demo._queue.mark_session_detached("resume_session"))

        assert event_id in demo._queue.event_ids_to_events
        assert event_id in demo._queue.pending_event_ids_session["resume_session"]
        assert "resume_session" in demo._queue.pending_messages_per_session
        assert finished.wait(timeout=1)

        deadline = time.monotonic() + 1
        while any(demo._queue.active_jobs) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not any(demo._queue.active_jobs)

        response = test_client.get(
            f"{API_PREFIX}/queue/data?session_hash=resume_session"
            f"&resume_event_id={event_id}&acknowledgements=true"
        )
        completed_data = None
        for line in response.iter_lines():
            if "data" not in line:
                continue
            data = json.loads(line[5:])
            if data["msg"] == "process_completed":
                completed_data = data["output"]["data"]

        assert completed_data == ["done"]
        assert event_id not in demo._queue.pending_event_ids_session["resume_session"]
        assert demo._queue.resumable_sessions["resume_session"].history

        response = test_client.post(
            f"{API_PREFIX}/reset",
            json={"event_id": event_id},
        )
        assert response.status_code == 200
        assert "resume_session" not in demo._queue.pending_event_ids_session
        assert "resume_session" not in demo._queue.resumable_sessions
    finally:
        demo.close()


def test_missing_resumed_event_closes_stream():
    with gr.Blocks() as demo:
        gr.Button().click(lambda: None)

    demo.queue()
    app, _, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(app)

    try:
        response = test_client.get(
            f"{API_PREFIX}/queue/data?session_hash=missing_session"
            "&resume_event_id=missing_event&acknowledgements=true"
        )
        messages = [json.loads(line[5:]) for line in response.iter_lines() if line]

        assert messages[0]["session_not_found"] is True
        assert messages[-1]["msg"] == "close_stream"
    finally:
        demo.close()


def test_expired_detached_session_is_fully_cleaned_up():
    started = threading.Event()
    unloaded = threading.Event()

    with gr.Blocks() as demo:
        start = gr.Button()

        def slow():
            started.set()
            time.sleep(0.5)

        start.click(slow)
        demo.unload(unloaded.set)

    demo.queue(default_concurrency_limit=1)
    app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    test_client = TestClient(app)

    try:
        response = test_client.post(
            f"{API_PREFIX}/queue/join",
            json={
                "data": [],
                "fn_index": 0,
                "event_data": None,
                "session_hash": "expired_session",
                "trigger_id": None,
            },
        )
        event_id = response.json()["event_id"]
        assert started.wait(timeout=1)

        response = test_client.post(
            f"{API_PREFIX}/queue/close",
            json={"session_hash": "expired_session"},
        )
        assert response.status_code == 200
        assert (
            demo._queue.resumable_sessions["expired_session"].expires_at
            <= time.monotonic() + 5
        )

        demo._queue.resumable_sessions["expired_session"].expires_at = 0
        asyncio.run(demo._queue.clean_expired_detached_sessions())

        # The server's own queue loop may have picked the session up first, in
        # the background, so wait for it to be done
        assert unloaded.wait(timeout=5)
        deadline = time.monotonic() + 5
        while (
            "expired_session" in demo._queue.resumable_sessions
            or "expired_session" in demo._queue.pending_event_ids_session
        ) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert unloaded.is_set()
        assert app.state_holder.session_data["expired_session"].is_closed is True
        assert event_id not in demo._queue.event_ids_to_events
        assert "expired_session" not in demo._queue.pending_event_ids_session

        response = test_client.get(
            f"{API_PREFIX}/queue/data?session_hash=expired_session"
            f"&resume_event_id={event_id}&acknowledgements=true"
        )
        messages = [json.loads(line[5:]) for line in response.iter_lines() if line]
        assert messages[0]["session_not_found"] is True
        assert messages[-1]["msg"] == "close_stream"
    finally:
        demo.close()


def _heartbeat_request():
    return fastapi.Request(
        {
            "type": "http",
            "method": "GET",
            "path": f"{API_PREFIX}/heartbeat/finished_session",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "scheme": "http",
            "root_path": "",
            "client": ("127.0.0.1", 1234),
        }
    )


@pytest.mark.asyncio
async def test_reconnect_during_deferred_unload_keeps_new_work():
    unloading = asyncio.Event()
    release = asyncio.Event()

    async def unload():
        unloading.set()
        await release.wait()

    with gr.Blocks() as demo:
        gr.Button().click(lambda: None)
        demo.unload(unload)

    app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    try:
        queue = demo._queue
        session = "finished_session"
        request = _heartbeat_request()
        queue.pending_event_ids_session[session] = {"old"}
        queue.remember_unload_request(session, request, None, request.url.path)
        cleanup = asyncio.create_task(queue.acknowledge_event("old"))
        try:
            await asyncio.wait_for(unloading.wait(), timeout=5)
            app.reopen_session(session)
            queue.mark_session_attached(session)
            event = queueing.Event(session, demo.fns[0], request, None)
            queue.event_ids_to_events[event._id] = event
            queue.pending_event_ids_session[session] = {event._id}
            media = Mock()
            demo.pending_streams[session] = {"new": {0: media}}
        finally:
            release.set()
            await cleanup

        assert event.alive
        assert event._id in queue.pending_event_ids_session[session]
        assert queue.resumable_sessions[session].active_streams == 1
        media.end_stream.assert_not_called()
    finally:
        demo.close()


def test_expiring_queue_history_keeps_media_while_heartbeat_is_live(monkeypatch):
    monkeypatch.setenv("GRADIO_QUEUE_SESSION_RESUME_TTL", "0")
    with gr.Blocks() as demo:
        gr.Textbox()
    app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    try:
        queue = demo._queue
        app.heartbeat_sessions["live"] = 1
        media = Mock()
        demo.pending_streams["live"] = {"run": {0: media}}
        queue.mark_session_attached("live")
        queue.resumable_sessions["live"].history.append(
            ProcessCompletedMessage(output={}, success=True, event_id="done")
        )
        asyncio.run(queue.mark_session_detached("live"))
        asyncio.run(queue.clean_expired_detached_sessions())
        assert "live" not in queue.resumable_sessions
        assert "live" not in app.unloaded_sessions
        assert demo.pending_streams["live"]["run"][0] is media
        media.end_stream.assert_not_called()
    finally:
        demo.close()


@pytest.mark.parametrize("acknowledge", [False, True])
def test_deferred_session_runs_unload_after_its_events_are_gone(acknowledge):
    # A job that finished while nobody was watching leaves no event to take a
    # request from, so the queue keeps the heartbeat's one for `unload`.
    unloaded = threading.Event()
    with gr.Blocks() as demo:
        demo.unload(unloaded.set)

    app, _, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    try:
        queue = demo._queue
        request = _heartbeat_request()
        segment_stream = Mock()
        demo.pending_streams["finished_session"] = {"run": {0: segment_stream}}
        queue.pending_event_ids_session["finished_session"] = {"done-event"}
        queue.remember_unload_request(
            "finished_session",
            request,
            None,
            f"{API_PREFIX}/heartbeat/finished_session",
        )
        if acknowledge:
            asyncio.run(queue.acknowledge_event("done-event"))
        else:
            queue.resumable_sessions["finished_session"].expires_at = 0
            asyncio.run(queue.clean_expired_detached_sessions())

        # The server's own queue loop may have picked the session up first, in
        # the background, so wait for it to be done
        deadline = time.monotonic() + 5
        while (
            "finished_session" in queue.resumable_sessions
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        assert unloaded.wait(timeout=5)
        segment_stream.end_stream.assert_called_once()
        assert "finished_session" not in demo.pending_streams
        assert "finished_session" not in queue.resumable_sessions
    finally:
        demo.close()


def test_closing_a_session_with_an_unacknowledged_result_uses_the_grace_period():
    # The job finished (no pending ids), but the page never acknowledged its
    # result, so only its buffered messages are left for a reload to replay.
    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue = demo._queue
        resumable = queue.resumable_sessions.setdefault(
            "finished", queueing.ResumableSession()
        )
        resumable.history.append(
            ProcessCompletedMessage(output={}, success=True, event_id="done")
        )
        queue.mark_session_closing("finished")
        assert resumable.closing is True
        assert resumable.expires_at is not None
        assert resumable.expires_at <= time.monotonic() + queue.close_grace_period
    finally:
        demo.close()


def test_analytics_summary(monkeypatch):
    """Test that the analytics summary endpoint is correctly being computed every N requests,
    where N is set by the GRADIO_ANALYTICS_CACHE_FREQUENCY environment variable."""
    monkeypatch.setenv("GRADIO_ANALYTICS_CACHE_FREQUENCY", 2)
    with gr.Blocks() as demo:
        name = gr.Textbox()
        output = gr.Textbox()

        def greet(x):
            return f"Hello, {x}!"

        name.submit(greet, name, output, api_name="predict")

    _, local_url, _ = demo.launch(prevent_thread_lock=True)
    test_client = TestClient(demo.app)
    client = grc.Client(local_url)
    with test_client as tc:
        event_analytics = tc.get("/monitoring/summary").json()
        assert event_analytics == {"functions": {}}
        client.predict(
            "a",
            api_name="/predict",
        )
        client.predict(
            "a",
            api_name="/predict",
        )
        event_analytics = tc.get("/monitoring/summary").json()
        assert "predict" in event_analytics["functions"]
        assert event_analytics["functions"]["predict"]["total_requests"] == 2
        client.predict("a", api_name="/predict")
        event_analytics = tc.get("/monitoring/summary").json()
        assert "predict" in event_analytics["functions"]
        assert event_analytics["functions"]["predict"]["total_requests"] == 2
        client.predict("a", api_name="/predict")
        event_analytics = tc.get("/monitoring/summary").json()
        assert "predict" in event_analytics["functions"]
        assert event_analytics["functions"]["predict"]["total_requests"] == 4


@pytest.mark.asyncio
async def test_an_event_taken_out_of_the_line_is_recorded_as_cancelled():
    with gr.Blocks() as demo:
        gr.Textbox().submit(lambda x: x, None, None)
    fn = demo.fns[0]
    queue = demo._queue
    queue.create_event_queue_for_fn(fn)
    event = queueing.Event("s", fn, None, None)  # type: ignore
    queue.event_queue_per_concurrency_id[fn.concurrency_id].queue.append(event)
    queue.event_ids_to_events[event._id] = event
    queue.event_analytics[event._id] = {"status": "queued"}
    assert await queue.remove_from_queue(event._id)
    assert queue.event_analytics[event._id]["status"] == "cancelled"


class TestQueueDoesNotAccumulate:
    def test_finished_events_are_not_retained(self, connect):
        with gr.Blocks() as demo:
            box = gr.Textbox()
            out = gr.Textbox()
            box.submit(lambda x: x, box, out)

        with connect(demo) as client:
            for _ in range(5):
                client.predict("a", api_name="/lambda")

        assert demo._queue.event_ids_to_events == {}

    def test_finished_tasks_are_not_retained(self, connect):
        with gr.Blocks() as demo:
            box = gr.Textbox()
            out = gr.Textbox()
            box.submit(lambda x: x, box, out)

        with connect(demo) as client:
            for _ in range(5):
                client.predict("a", api_name="/lambda")

        assert demo._queue._asyncio_tasks == set()

    def test_completing_an_event_does_not_mark_its_iterator_for_reset(self, connect):
        with gr.Blocks() as demo:
            box = gr.Textbox()
            out = gr.Textbox()
            box.submit(lambda x: x, box, out)

        with connect(demo, executor="thread") as client:
            for _ in range(5):
                client.predict("a", api_name="/lambda")

        assert demo._queue.server_app.iterators_to_reset == set()

    def test_event_analytics_is_bounded(self, connect):
        with gr.Blocks() as demo:
            box = gr.Textbox()
            out = gr.Textbox()
            box.submit(lambda x: x, box, out)

        demo._queue.ANALYTICS_MAX_EVENTS = 3
        with connect(demo, executor="thread") as client:
            for _ in range(8):
                client.predict("a", api_name="/lambda")

        assert len(demo._queue.event_analytics) == 3
        assert demo._queue.events_recorded == 8
        assert (
            demo._queue.cached_event_analytics_summary["functions"]["lambda"][
                "total_requests"
            ]
            == 8
        )


class TestOwnEventStream:
    @staticmethod
    def join(demo, data, session_hash, params=None):
        return httpx2.stream(
            "POST",
            f"{demo.local_url}{API_PREFIX.lstrip('/')}/queue/join",
            params=params,
            json={
                "data": data,
                "fn_index": demo.config["dependencies"][0]["id"],
                "session_hash": session_hash,
                "event_data": None,
                "trigger_id": None,
            },
            headers={"Accept": "text/event-stream"},
            timeout=10,
        )

    @staticmethod
    def read(lines, until=None):
        messages = []
        for line in lines:
            if line.startswith("data:"):
                messages.append(json.loads(line[5:]))
                if messages[-1]["msg"] == until:
                    break
        return messages

    def test_streams_the_event_on_the_join_response(self):
        def count(n):
            for i in range(int(n)):
                yield str(i)

        with gr.Blocks() as demo:
            n, out = gr.Number(), gr.Textbox()
            gr.Button().click(count, n, out)
        demo.launch(prevent_thread_lock=True)
        try:
            with self.join(demo, [3], "own-stream") as response:
                assert response.status_code == 200
                messages = self.read(response.iter_lines())
            assert [m["msg"] for m in messages] == [
                "estimation",
                "process_starts",
                "process_generating",
                "process_generating",
                "process_generating",
                "process_completed",
            ]
            assert messages[-1]["output"]["data"] == ["2"]
            assert "own-stream" not in demo._queue.pending_messages_per_session
        finally:
            demo.close()

    def test_leaving_cancels_only_that_event(self):
        finished = []

        async def slow(x):
            await asyncio.sleep(1.5)
            finished.append(x)
            return x

        with gr.Blocks() as demo:
            t, out = gr.Textbox(), gr.Textbox()
            gr.Button().click(slow, t, out, concurrency_limit=None)
        demo.launch(prevent_thread_lock=True)
        try:
            with self.join(demo, ["kept"], "one-session") as kept:
                with self.join(demo, ["dropped"], "one-session") as dropped:
                    self.read(dropped.iter_lines(), until="process_starts")
                messages = self.read(kept.iter_lines())
            assert messages[-1]["output"]["data"] == ["kept"]
            time.sleep(0.5)
            assert finished == ["kept"]
            assert not any(demo._queue.active_jobs)
        finally:
            demo.close()

    def test_a_page_that_resumes_keeps_the_event_when_its_request_drops(self):
        finished = []

        async def slow(x):
            await asyncio.sleep(1)
            finished.append(x)
            return x

        with gr.Blocks() as demo:
            t, out = gr.Textbox(), gr.Textbox()
            gr.Button().click(slow, t, out)
        demo.launch(prevent_thread_lock=True)
        try:
            with self.join(
                demo, ["kept"], "resumes", params={"acknowledgements": "true"}
            ) as dropped:
                started = self.read(dropped.iter_lines(), until="process_starts")
            event_id = started[-1]["event_id"]
            with httpx2.stream(
                "GET",
                f"{demo.local_url}{API_PREFIX.lstrip('/')}/queue/data",
                params={
                    "session_hash": "resumes",
                    "resume_event_id": event_id,
                    "acknowledgements": "true",
                },
                timeout=10,
            ) as resumed:
                messages = self.read(resumed.iter_lines(), until="process_completed")
            assert messages[-1]["event_id"] == event_id
            assert messages[-1]["output"]["data"] == ["kept"]
            assert finished == ["kept"]
        finally:
            demo.close()

    @pytest.mark.parametrize("ttl", ["0", "3600"])
    @pytest.mark.parametrize("own_stream", [True, False])
    def test_resuming_while_original_stream_still_open(
        self, monkeypatch, ttl, own_stream
    ):
        monkeypatch.setenv("GRADIO_QUEUE_SESSION_RESUME_TTL", ttl)
        monkeypatch.setenv("GRADIO_HEARTBEAT_INTERVAL", "0.1")
        gate = threading.Event()

        def slow(x):
            gate.wait(timeout=10)
            return f"done:{x}"

        with gr.Blocks() as demo:
            t, out = gr.Textbox(), gr.Textbox()
            gr.Button().click(slow, t, out)
        demo.launch(prevent_thread_lock=True, executor="thread")
        try:
            api = f"{demo.local_url.rstrip('/')}{API_PREFIX}"
            params = {"acknowledgements": "true", "session_hash": "halfopen"}
            if own_stream:
                original = self.join(demo, ["mobile"], "halfopen", params=params)
            else:
                httpx2.post(
                    f"{api}/queue/join",
                    json={
                        "data": ["mobile"],
                        "fn_index": 0,
                        "session_hash": "halfopen",
                    },
                ).raise_for_status()
                original = httpx2.stream(
                    "GET", f"{api}/queue/data", params=params, timeout=10
                )
            # Keep the iterator alive while the replacement request takes over.
            with original as stale:
                stale_lines = stale.iter_lines()
                started = self.read(stale_lines, until="process_starts")
                event_id = started[-1]["event_id"]
                with httpx2.stream(
                    "GET",
                    f"{demo.local_url}{API_PREFIX.lstrip('/')}/queue/data",
                    params={
                        "session_hash": "halfopen",
                        "resume_event_id": event_id,
                        "acknowledgements": "true",
                    },
                    timeout=10,
                ) as resumed:
                    # The superseded reader exits before the job completes.
                    assert all("process_completed" not in line for line in stale_lines)
                    gate.set()
                    messages = self.read(
                        resumed.iter_lines(), until="process_completed"
                    )
            assert messages[-1]["event_id"] == event_id
            assert messages[-1]["output"]["data"] == ["done:mobile"]
        finally:
            gate.set()
            demo.close()


def test_has_resumable_events_tracks_own_stream_and_unacknowledged_history():
    with gr.Blocks() as demo:
        gr.Textbox()
    queue = demo._queue
    assert not queue.has_resumable_events("s")

    # Active sse_v4 own_stream event (not in pending_event_ids_session yet)
    queue.event_ids_to_events["e1"] = type(
        "E", (), {"session_hash": "s", "own_stream": True}
    )()
    assert not queue.has_resumable_events("s")  # non-acknowledging client
    queue.mark_session_attached("s")
    assert queue.has_resumable_events("s")
    queue.event_ids_to_events.pop("e1")
    asyncio.run(queue.mark_session_detached("s"))
    assert not queue.has_resumable_events("s")

    # Finished-but-unacknowledged event waiting in resumable history
    resumable = queue.resumable_sessions.setdefault(
        "s", queueing.ResumableSession(acknowledges=True)
    )
    resumable.history.append(
        ProcessCompletedMessage(output={"data": ["ok"]}, success=True, event_id="e1")
    )
    assert queue.has_resumable_events("s")


def test_resuming_one_event_keeps_messages_waiting_for_another():
    from gradio.server_messages import ProcessStartsMessage

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue = demo._queue
        waiting = ProcessCompletedMessage(output={}, success=True, event_id="fast")
        replayed = ProcessStartsMessage(event_id="slow")
        queue.pending_messages_per_session["s"] = asyncio.Queue()
        queue.pending_messages_per_session["s"].put_nowait(waiting)
        resumable = queue.resumable_sessions.setdefault(
            "s", queueing.ResumableSession(acknowledges=True)
        )
        resumable.history.append(replayed)
        queue.event_ids_to_events["slow"] = type("E", (), {"session_hash": "s"})()
        try:
            queue.resume_session("s", ["slow"])
        finally:
            queue.event_ids_to_events.pop("slow", None)
        messages = queue.pending_messages_per_session["s"]
        order = [messages.get_nowait().event_id for _ in range(messages.qsize())]
        assert order == ["slow", "fast"]
    finally:
        demo.close()


def test_an_acknowledged_stream_does_not_cut_off_the_open_message_stream():
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(lambda x: "chunk", audio, heard)
        gr.Button().click(lambda: "clicked", None, heard)
    _, local_url, _ = demo.launch(prevent_thread_lock=True)
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    messages = []

    def read_messages():
        with httpx2.Client(timeout=30) as http:
            with http.stream(
                "GET",
                f"{api}/queue/data",
                params={"session_hash": "s", "acknowledgements": "true"},
            ) as response:
                for line in response.iter_lines():
                    if line.startswith("data:"):
                        messages.append(json.loads(line[5:]))

    try:
        with httpx2.Client(timeout=10) as http:
            stream_event = _join(http, api, "s")
            reader = threading.Thread(target=read_messages, daemon=True)
            reader.start()
            _wait_for(
                lambda: any(m.get("msg") == "process_streaming" for m in messages)
            )
            # The page stops the stream while its message stream stays open, as
            # when a gr.Audio stream is stopped: the acknowledgement goes out
            # before the close request
            http.post(f"{api}/reset", json={"event_id": stream_event})
            http.post(f"{api}/stream/{stream_event}/close")
            time.sleep(0.5)
            click_event = http.post(
                f"{api}/queue/join",
                json={"data": [], "fn_index": 1, "session_hash": "s"},
            ).json()["event_id"]
            # The next event's result arrives on the same open stream
            _wait_for(
                lambda: any(
                    m.get("msg") == "process_completed"
                    and m.get("event_id") == click_event
                    for m in messages
                ),
                timeout=3,
                message="The open message stream missed the next event",
            )
    finally:
        demo.close()


def test_history_is_only_kept_for_clients_that_may_resume():
    with gr.Blocks() as demo:
        name = gr.Textbox()
        name.submit(lambda x: x, name, name, api_name="echo")
    app, _, _ = demo.launch(prevent_thread_lock=True)
    try:
        with TestClient(app) as client:
            for _ in range(3):
                event_id = client.post(
                    f"{API_PREFIX}/call/echo", json={"data": ["hi"]}
                ).json()["event_id"]
                client.get(f"{API_PREFIX}/call/echo/{event_id}")
        assert not any(
            resumable.history for resumable in demo._queue.resumable_sessions.values()
        )
    finally:
        demo.close()


@pytest.mark.parametrize("leave", ["cancel", "reset"])
def test_the_line_moves_up_when_someone_leaves_it(leave):
    from gradio.server_messages import EstimationMessage

    with gr.Blocks() as demo:
        gr.Button().click(lambda: time.sleep(3), None, None, concurrency_limit=1)
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    queue = demo._queue

    def ranks(session_hash):
        # Peeks at the messages waiting for the page, without taking them
        waiting = queue.pending_messages_per_session[session_hash]._queue
        return [m.rank for m in waiting if isinstance(m, EstimationMessage)]

    try:
        with httpx2.Client(timeout=10) as http:

            def join(session_hash):
                return http.post(
                    f"{api}/queue/join",
                    json={"data": [], "fn_index": 0, "session_hash": session_hash},
                ).json()["event_id"]

            join("running")
            _wait_for(lambda: queue.get_active_worker_count() == 1)
            ahead = join("ahead")
            join("behind")
            _wait_for(lambda: ranks("behind") == [1])
            # Someone ahead leaves the line: by the button (cancel) or by
            # closing the page (reset), while nothing new starts
            if leave == "cancel":
                http.post(
                    f"{api}/cancel",
                    json={"event_id": ahead, "fn_index": 0, "session_hash": "ahead"},
                )
            else:
                http.post(f"{api}/reset", json={"event_id": ahead})
            _wait_for(
                lambda: ranks("behind")[-1:] == [0],
                timeout=1.5,
                message="The event behind did not hear that it moved up",
            )
    finally:
        demo.close()


def _history_session(demo):
    """A session whose history is kept, and a stand-in for its events."""
    from types import SimpleNamespace

    queue = demo._queue
    queue.pending_messages_per_session["s"] = asyncio.Queue()
    resumable = queue.resumable_sessions.setdefault(
        "s", queueing.ResumableSession(acknowledges=True)
    )

    def event(event_id, types_generator, connection="sse"):
        return cast(
            queueing.Event,
            SimpleNamespace(
                _id=event_id,
                alive=True,
                own_stream=False,
                session_hash="s",
                streaming=connection == "stream",
                fn=SimpleNamespace(
                    types_generator=types_generator, connection=connection
                ),
            ),
        )

    return queue, resumable, event


def test_a_streams_logs_skip_the_history_but_reach_a_reconnecting_page():
    from gradio.server_messages import (
        LogMessage,
        ProcessGeneratingMessage,
        ProgressMessage,
        ServerMessage,
    )

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue, resumable, event = _history_session(demo)
        stream = event("stream", False, connection="stream")
        other = event("other", True)
        # Sent while the page's /queue/data connection was down
        for i in range(3):
            for e in (stream, other):
                queue.send_message(
                    e, LogMessage(log=f"chunk {i}", level="info", title="")
                )
                queue.send_message(e, ProgressMessage(progress_data=[]))
            queue.send_message(
                stream,
                ProcessGeneratingMessage(
                    msg=ServerMessage.process_streaming,
                    output={"data": [f"value {i}"]},
                    success=True,
                ),
            )
        assert [m.msg for m in resumable.history if m.event_id == "stream"] == [
            ServerMessage.process_streaming
        ]
        assert len([m for m in resumable.history if m.event_id == "other"]) == 6
        # The page reconnects and resumes its running events
        queue.resume_session("s", ["stream", "other"])
        waiting = queue.pending_messages_per_session["s"]._queue
        # A stream's logs are not in the history (they would pile up), so
        # the ones waiting for the page are still delivered: each is a toast
        assert [(m.event_id, m.msg) for m in waiting] == [
            *[("other", ServerMessage.log), ("other", ServerMessage.progress)] * 3,
            ("stream", ServerMessage.process_streaming),
            *[("stream", ServerMessage.log)] * 3,
        ]
    finally:
        demo.close()


def test_a_stream_with_its_own_message_stream_keeps_waiting_logs_when_it_moves():
    from gradio.server_messages import LogMessage, ServerMessage

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue, resumable, event = _history_session(demo)
        stream = event("stream", False, connection="stream")
        stream.own_stream = True
        queue.event_ids_to_events["stream"] = stream
        queue.pending_messages_per_event["stream"] = asyncio.Queue()
        # Waiting in the event's own (sse_v4) stream when its request broke
        queue.send_message(stream, LogMessage(log="careful", level="warning", title=""))
        queue.move_to_session_stream("stream", "s")
        queue.resume_session("s", ["stream"])
        waiting = queue.pending_messages_per_session["s"]._queue
        assert [(m.event_id, m.msg) for m in waiting] == [("stream", ServerMessage.log)]
    finally:
        queue.event_ids_to_events.pop("stream", None)
        demo.close()


def _replay(messages):
    """What a page holds after applying the outputs of the messages in order."""
    data, state, changed = {}, {}, []
    for message in messages:
        output = cast(Any, message).output
        for i, value in enumerate(output["data"]):
            held = data.get(i, {"__type__": "update"})
            if isinstance(value, dict) and value.get("__type__") == "update":
                data[i] = {**held, **value}
            else:
                data[i] = {**held, "value": value}
        state.update(output.get("state") or {})
        changed += [
            i for i in output.get("changed_state_ids") or [] if i not in changed
        ]
    return data, state, changed


def test_history_of_a_stream_keeps_outputs_that_later_calls_skip():
    from gradio.server_messages import ProcessGeneratingMessage, ServerMessage

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue, resumable, event = _history_session(demo)
        stream = event("stream", False)
        skip = {"__type__": "update"}
        sent = []
        for output in (
            {"data": ["text", skip]},
            {
                "data": [skip, "image"],
                "state": {"n": 1, "m": 1},
                "changed_state_ids": [3],
            },
            # Only the browser-held state changed
            {"data": [skip, skip], "state": {"n": 2}, "changed_state_ids": [4]},
            {"data": [{"__type__": "update", "visible": False}, skip]},
            # A call that changed no state sends none
            {"data": [skip, skip], "state": {}, "changed_state_ids": []},
            # None tells the client to drop its token
            {"data": [skip, skip], "state": {"m": None}},
            # A new value keeps the props an earlier call set
            {"data": ["new text", skip]},
        ):
            message = ProcessGeneratingMessage(
                msg=ServerMessage.process_streaming, output=output, success=True
            )
            sent.append(message.model_copy(deep=True))
            queue.send_message(stream, message)
        assert (
            _replay(resumable.history)
            == _replay(sent)
            == (
                {
                    0: {"__type__": "update", "value": "new text", "visible": False},
                    1: {"__type__": "update", "value": "image"},
                },
                {"n": 2, "m": None},
                # Each one runs the .change listeners of that gr.State
                [3, 4],
            )
        )
        # The first call's value is set again by the last one, and the call
        # that changed nothing adds nothing: a stream that runs for hours must
        # not fill the history
        assert len(resumable.history) == len(sent) - 2
        # The messages still waiting for the client are not changed
        waiting = queue.pending_messages_per_session["s"]
        assert [m.output for m in waiting._queue] == [m.output for m in sent]
        # Every output of a generator event is kept
        generating = event("generating", True)
        for i in range(3):
            queue.send_message(
                generating,
                ProcessGeneratingMessage(
                    msg=ServerMessage.process_generating,
                    output={"data": [f"value {i}"]},
                    success=True,
                ),
            )
        assert [m.event_id for m in resumable.history].count("generating") == 3
    finally:
        demo.close()


def test_history_of_streams_keeps_the_order_of_writes_to_a_shared_output():
    from gradio.server_messages import ProcessGeneratingMessage, ServerMessage

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.launch(prevent_thread_lock=True)
    try:
        queue, resumable, event = _history_session(demo)
        a, b = event("a", False), event("b", False)
        sent = []
        for e, value in (
            (a, "old"),
            (b, "new"),
            # A quiet stream wakes with nothing new
            (a, {"__type__": "update"}),
            (a, {"__type__": "update", "visible": False}),
            (b, {"__type__": "update", "visible": True}),
            (a, "newest"),
        ):
            message = ProcessGeneratingMessage(
                msg=ServerMessage.process_streaming,
                output={"data": [value]},
                success=True,
            )
            sent.append(message.model_copy(deep=True))
            queue.send_message(e, message)
            assert _replay(resumable.history) == _replay(sent)
        assert _replay(sent)[0] == {
            0: {"__type__": "update", "value": "newest", "visible": True}
        }
    finally:
        demo.close()


@pytest.mark.parametrize("time_limit", [10, None])
def test_eta_of_a_stream_waiting_for_a_slot(time_limit):
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(
            lambda x: "chunk",
            audio,
            heard,
            concurrency_limit=1,
            time_limit=time_limit,
        )
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:

            def join(session_hash):
                return http.post(
                    f"{api}/queue/join",
                    json={"data": [None], "fn_index": 0, "session_hash": session_hash},
                ).json()["event_id"]

            stream_queue = demo._queue.event_queue_per_concurrency_id

            def wait_for_streams(count):
                deadline = time.monotonic() + 5
                group = stream_queue[demo.fns[0].concurrency_id]
                while group.current_concurrency != count:
                    if time.monotonic() > deadline:
                        pytest.fail(f"Expected {count} running streams")
                    time.sleep(0.05)

            # A stream that already ran gives the queue a processing time for
            # the function, which must not be taken as the time a stream holds
            # its slot
            http.post(f"{api}/stream/{join('earlier')}/close")
            wait_for_streams(0)

            join("first")
            wait_for_streams(1)
            join("second")
            join("third")

            etas = {}
            for session_hash in ("second", "third"):
                with http.stream(
                    "GET", f"{api}/queue/data", params={"session_hash": session_hash}
                ) as messages:
                    for line in messages.iter_lines():
                        if line.startswith("data:"):
                            message = json.loads(line[5:])
                            if message.get("msg") == "estimation":
                                etas[session_hash] = message["rank_eta"]
                                break
        if time_limit is None:
            # A stream without a time limit can hold its slot for any time
            assert etas == {"second": None, "third": None}
        else:
            # The first stream frees its slot within its time limit, and each
            # stream ahead in line can then hold it for a full time limit
            # (plus the few milliseconds the first call of a stream takes)
            assert 8 < etas["second"] <= 10.5
            assert 18 < etas["third"] <= 20.5
    finally:
        demo.close()


def test_streams_waiting_for_chunks_do_not_block_other_events():
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(lambda x: "chunk", audio, heard, concurrency_limit=None)
        button = gr.Button()
        clicked = gr.Textbox()
        button.click(lambda: "clicked", None, clicked)
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, max_threads=2, executor="thread"
    )
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    client = grc.Client(local_url)
    stream_queue = demo._queue.event_queue_per_concurrency_id
    try:
        with httpx2.Client(timeout=10) as http:
            event_ids = {}
            for session_hash in ("a", "b"):
                response = http.post(
                    f"{api}/queue/join",
                    json={"data": [None], "fn_index": 0, "session_hash": session_hash},
                )
                event_ids[session_hash] = response.json()["event_id"]
            deadline = time.monotonic() + 5
            while stream_queue[demo.fns[0].concurrency_id].current_concurrency < 2:
                if time.monotonic() > deadline:
                    pytest.fail("The streams did not start")
                time.sleep(0.05)

            # Both streams now wait for their next chunk, holding no worker
            # slot, so the click runs
            assert client.submit(fn_index=1).result(timeout=5) == "clicked"

            # A stream that gets a chunk takes a slot again and keeps going
            http.post(
                f"{api}/stream/{event_ids['a']}",
                json={"data": [None], "fn_index": 0, "session_hash": "a"},
            )
            streamed = 0
            with http.stream(
                "GET", f"{api}/queue/data", params={"session_hash": "a"}
            ) as messages:
                for line in messages.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    message = json.loads(line[5:])
                    if message.get("msg") == "process_streaming":
                        assert message["output"]["data"] == ["chunk"]
                        streamed += 1
                        if streamed == 2:
                            break
            assert demo._queue.get_active_worker_count() == 0
    finally:
        client.close()
        demo.close()


def _launch_audio_stream(fn, concurrency_limit=1, executor="thread"):
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(fn, audio, heard, concurrency_limit=concurrency_limit)
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor=executor)

    def group():
        return demo._queue.event_queue_per_concurrency_id[demo.fns[0].concurrency_id]

    return demo, f"{local_url.rstrip('/')}{API_PREFIX}", group


def _wait_for(condition, timeout=5.0, message="Timed out"):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(message)
        time.sleep(0.05)


def _join(http, api, session_hash):
    return http.post(
        f"{api}/queue/join",
        json={"data": [None], "fn_index": 0, "session_hash": session_hash},
    ).json()["event_id"]


@pytest.mark.asyncio
async def test_waking_a_stream_leaves_no_timer_behind():
    event = cast(queueing.Event, SimpleNamespace(signal=asyncio.Event()))
    event.signal.set()
    assert await queueing.Queue.wait_for_event_or_timeout(event, 60) == "signal"
    await asyncio.sleep(0)
    # A stream woken many times a second must not leave a sleeping task each time
    timers = [t for t in asyncio.all_tasks() if "Queue.timeout" in repr(t)]
    assert timers == []


@pytest.mark.asyncio
async def test_cancelling_a_stream_wait_leaves_no_timer_behind():
    event = cast(queueing.Event, SimpleNamespace(signal=asyncio.Event()))
    waiting = asyncio.create_task(queueing.Queue.wait_for_batch([event], [3600]))
    await asyncio.sleep(0.01)
    # As /cancel does to the event's task
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    await asyncio.sleep(0)
    left = [
        t
        for t in asyncio.all_tasks()
        if "Queue.timeout" in repr(t) or "Queue.wait_for_event" in repr(t)
    ]
    assert left == []


@pytest.mark.asyncio
async def test_a_wait_woken_as_it_times_out_counts_as_woken():
    for _ in range(20):
        event = cast(queueing.Event, SimpleNamespace(signal=asyncio.Event()))
        event.signal.set()
        # Both the wake and the timeout are done by the time the wait returns
        assert await queueing.Queue.wait_for_event_or_timeout(event, 0) == "signal"


@pytest.mark.asyncio
async def test_a_batch_wait_tells_which_events_woke():
    for _ in range(20):
        events = [
            cast(queueing.Event, SimpleNamespace(signal=asyncio.Event()))
            for _ in range(4)
        ]
        events[2].signal.set()
        awake, closed = await queueing.Queue.wait_for_batch(events, [0.01] * 4)
        assert awake == [events[2]]
        assert closed == [events[0], events[1], events[3]]


def test_a_stream_event_dropped_by_its_session_frees_its_slot():
    demo, api, group = _launch_audio_stream(lambda x: "chunk")
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: group().current_concurrency == 1)
            # The page acknowledges the event away, as a reload does for a
            # stream it cannot continue
            http.post(f"{api}/reset", json={"event_id": event_id})
            _wait_for(
                lambda: group().current_concurrency == 0,
                timeout=3,
                message="The dropped stream kept its slot",
            )
    finally:
        demo.close()


def test_stream_chunks_keep_the_event_id():
    from gradio.context import LocalContext

    seen = []

    async def record(x):
        seen.append(LocalContext.event_id.get(None))
        return "chunk"

    demo, api, group = _launch_audio_stream(record)
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: len(seen) == 1)
            # A chunk as the browser sends it, without the event id
            http.post(
                f"{api}/stream/{event_id}",
                json={"data": [None], "fn_index": 0, "session_hash": "s"},
            )
            _wait_for(lambda: len(seen) == 2)
            # gr.Info, progress and the like rely on it in every call
            assert seen == [event_id, event_id]
    finally:
        demo.close()


def _launch_text_stream(fn, executor="thread", **stream_kwargs):
    """A stream event of a gr.Audio whose input is a gr.Textbox, so that a
    chunk's value is plain text."""
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        text = gr.Textbox()
        heard = gr.Textbox()
        audio.stream(fn, text, heard, **stream_kwargs)
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor=executor)
    return demo, f"{local_url.rstrip('/')}{API_PREFIX}"


def _stream_outputs(http, api, session_hash, after_output):
    """Reads a session's messages until its event completes, calling
    `after_output(n)` after the n-th chunk's output; returns the outputs and
    the completion message."""
    outputs = []
    completed = None
    with http.stream(
        "GET", f"{api}/queue/data", params={"session_hash": session_hash}
    ) as messages:
        for line in messages.iter_lines():
            if not line.startswith("data:"):
                continue
            message = json.loads(line[5:])
            if message.get("msg") == "process_streaming":
                outputs.append(message["output"]["data"])
                after_output(len(outputs))
            if message.get("msg") == "process_completed":
                completed = message
                break
    return outputs, completed


def _send_chunk(http, api, event_id, session_hash, value):
    http.post(
        f"{api}/stream/{event_id}",
        json={"data": [value], "fn_index": 0, "session_hash": session_hash},
    )


@pytest.mark.parametrize(
    "executor,kind",
    [("thread", "sync"), ("thread", "async"), ("process", "sync")],
)
def test_a_generator_stream_function_is_sent_each_chunk(executor, kind, tmp_path):
    log_file = tmp_path / "log"

    def log(line):
        with open(log_file, "a") as f:
            f.write(f"{line}\n")

    def respond(request: gr.Request):
        log(f"created {request.session_hash}")
        total = 0
        try:
            chunk = yield "first"
            while True:
                total += 1
                chunk = yield f"{chunk} {total}"
        finally:
            log("closed")

    async def respond_async(request: gr.Request):
        generator = respond(request)
        value = None
        try:
            while True:
                value = yield generator.send(value)
        finally:
            generator.close()

    demo, api = _launch_text_stream(
        respond_async if kind == "async" else respond, executor=executor
    )
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]
            held = []

            def after_output(n):
                if n == 1:
                    _send_chunk(http, api, event_id, "s", "b")
                    return
                if executor == "thread":
                    # Held, so that only the stream's end closes the
                    # generator, not garbage collection
                    held.append(demo.server_app.iterators.get(event_id))
                http.post(f"{api}/stream/{event_id}/close")

            outputs, completed = _stream_outputs(http, api, "s", after_output)
            # One generator for the stream: what it yields first is dropped,
            # and its count goes on from chunk to chunk
            assert outputs == [["a 1"], ["b 2"]]
            # Closed by the page, not ended by the function
            assert completed is not None and completed["stream_ended"] is False
            _wait_for(lambda: log_file.read_text().count("closed") == 1)
            assert log_file.read_text().splitlines() == ["created s", "closed"]
            assert executor != "thread" or held[0] is not None
    finally:
        demo.close()


def test_a_generator_stream_function_that_returns_ends_the_stream():
    def respond():
        chunk = yield
        yield f"only {chunk}"

    demo, api = _launch_text_stream(respond)
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]
            # Completes without the page closing it, and says so, so the page
            # stops recording instead of joining the queue again
            outputs, completed = _stream_outputs(
                http,
                api,
                "s",
                lambda n: _send_chunk(http, api, event_id, "s", "b"),
            )
            assert outputs == [["only a"]]
            assert completed is not None and completed["stream_ended"] is True
            # The completion carries what the last chunk showed instead of
            # clearing the output (run history records it too)
            assert completed["output"]["data"] == ["only a"]
            _wait_for(lambda: event_id not in demo._queue.event_ids_to_events)
    finally:
        demo.close()


def test_a_chunk_sent_while_in_line_reaches_a_generator_once():
    def counts():
        seen = []
        chunk = yield
        while True:
            seen.append(chunk)
            chunk = yield " ".join(seen)

    demo, api = _launch_text_stream(counts, concurrency_limit=1)

    def group():
        groups = demo._queue.event_queue_per_concurrency_id
        return groups.get(demo.fns[0].concurrency_id)

    try:
        with httpx2.Client(timeout=10) as http:
            first = http.post(
                f"{api}/queue/join",
                json={"data": ["x"], "fn_index": 0, "session_hash": "a"},
            ).json()["event_id"]
            _wait_for(lambda: group() is not None and group().current_concurrency == 1)
            second = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "b"},
            ).json()["event_id"]
            _wait_for(lambda: len(group().queue) == 1)
            # Sent while it waits in line: its first call gets it
            _send_chunk(http, api, second, "b", "b")
            http.post(f"{api}/stream/{first}/close")

            def after(n):
                if n == 1:
                    _send_chunk(http, api, second, "b", "c")
                else:
                    http.post(f"{api}/stream/{second}/close")

            outputs, _ = _stream_outputs(http, api, "b", after)
            # Not sent "b" a second time by the wake-up it left behind
            assert outputs[:2] == [["b"], ["b c"]]
    finally:
        demo.close()


def test_a_close_just_after_a_stream_left_the_line_ends_it():
    def respond(chunk):
        return f"got {chunk}"

    demo, api = _launch_text_stream(respond)
    queue = demo._queue
    process_events = queue.process_events

    async def closed_on_the_way(events, *args, **kwargs):
        # /stream/{id}/close after the event left the line, before its first
        # call: the route sets closed and wakes it
        for event in events:
            event.closed = True
            event.signal.set()
        return await process_events(events, *args, **kwargs)

    queue.process_events = closed_on_the_way
    try:
        with httpx2.Client(timeout=10) as http:
            http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            started = time.monotonic()
            _, completed = _stream_outputs(http, api, "s", lambda n: None)
            # Not after the 30 s wait for a next chunk
            assert completed is not None
            assert time.monotonic() - started < 5
    finally:
        demo.close()


def test_a_generator_stream_function_that_fails_ends_the_stream():
    def respond():
        chunk = yield
        chunk = yield f"got {chunk}"
        raise gr.Error("out of GPU time")

    demo, api = _launch_text_stream(respond)
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]
            outputs, completed = _stream_outputs(
                http,
                api,
                "s",
                lambda n: _send_chunk(http, api, event_id, "s", "b"),
            )
            assert outputs == [["got a"]]
            # Failed, and for good: the page stops instead of starting the
            # generator again with its next chunk
            assert completed is not None
            assert completed["success"] is False
            assert completed["stream_ended"] is True
    finally:
        demo.close()


def test_a_stream_s_time_limit_counts_from_the_end_of_its_first_call():
    def respond():
        time.sleep(2.5)  # getting ready, e.g. waiting for a GPU
        chunk = yield
        while True:
            chunk = yield f"got {chunk}"

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        text = gr.Textbox()
        heard = gr.Textbox()
        # "stop", so that the stream ends when its time runs out
        audio.stream(respond, text, heard, time_limit=1, on_time_limit="stop")
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]

            def next_chunk(n):
                time.sleep(0.1)
                _send_chunk(http, api, event_id, "s", f"c{n}")

            outputs, _ = _stream_outputs(http, api, "s", next_chunk)
            # Its 2.5 s first call is not counted, even past the 1 s limit, so it
            # keeps answering chunks for 1 s after that, instead of ending with
            # the first output
            assert len(outputs) >= 4
    finally:
        demo.close()


def test_a_stream_refuses_a_time_limit_that_is_not_above_zero():
    with gr.Blocks():
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        for time_limit in (0, -1):
            with pytest.raises(ValueError, match="time_limit must be"):
                audio.stream(lambda x: x, audio, heard, time_limit=time_limit)
        # Other events ignore it, as they always have (their stubs leave it out)
        cast(Any, gr.Button()).click(lambda: None, None, None, time_limit=0)


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_a_stream_that_runs_out_of_time_ends_with_on_time_limit_stop(executor):
    demo, api = _launch_text_stream(
        lambda chunk: f"got {chunk}",
        executor=executor,
        time_limit=1,
        on_time_limit="stop",
    )
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]

            def next_chunk(n):
                time.sleep(0.1)
                _send_chunk(http, api, event_id, "s", f"c{n}")

            outputs, completed = _stream_outputs(http, api, "s", next_chunk)
            assert len(outputs) >= 2
            # Ended for good: the page stops recording instead of joining the
            # queue again
            assert completed is not None and completed["success"] is True
            assert completed["stream_ended"] is True
    finally:
        demo.close()


def test_a_stream_whose_time_runs_out_while_waiting_for_a_chunk_ends_with_stop():
    demo, api = _launch_text_stream(
        lambda chunk: f"got {chunk}", time_limit=1, on_time_limit="stop"
    )
    try:
        with httpx2.Client(timeout=10) as http:
            http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            # No second chunk comes, so its time runs out while it waits
            outputs, completed = _stream_outputs(http, api, "s", lambda n: None)
            assert outputs == [["got a"]]
            assert completed is not None and completed["stream_ended"] is True
    finally:
        demo.close()


def test_with_processes_a_stream_past_its_limit_ends_if_its_process_is_awaited():
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(lambda chunk: chunk, audio, heard, time_limit=1)
    fn = demo.fns[0]
    queue = demo._queue
    queue.create_event_queue_for_fn(fn)
    event_queue = queue.event_queue_per_concurrency_id[fn.concurrency_id]
    # One slot per process in two processes: the group is not full overall
    event_queue.concurrency_limit = 2
    event_queue.current_concurrency = 1
    event_queue.queue.append(queueing.Event("waiting", fn, None, None))  # type: ignore
    stream = queueing.Event("streaming", fn, None, None)  # type: ignore
    queue.frees_slot_for = lambda event: True
    assert queue._slot_wanted(stream)
    event_queue.current_concurrency = 2
    queue.frees_slot_for = lambda event: False
    assert not queue._slot_wanted(stream)


def test_the_wait_behind_a_stream_that_went_on_lasts_to_the_end_of_its_period():
    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(lambda chunk: chunk, audio, heard, time_limit=10)
    fn = demo.fns[0]
    queue = demo._queue
    queue.create_event_queue_for_fn(fn)
    event_queue = queue.event_queue_per_concurrency_id[fn.concurrency_id]
    event_queue.concurrency_limit = 1
    event_queue.current_concurrency = 1
    # 25 s in: past two periods of 10 s, so it ends 5 s from now at the latest
    event_queue.start_times_per_fn[fn].add(time.time() - 25)
    event_queue.queue.append(queueing.Event(None, fn, None, None))  # type: ignore

    sent = []
    with patch.object(queue, "send_message", lambda e, m: sent.append(m)):
        queue.broadcast_estimations(fn.concurrency_id)
    assert sent[0].rank_eta == pytest.approx(5.0, abs=0.5)


def test_a_stream_whose_first_call_outlasts_its_time_limit_goes_on_while_nobody_waits():
    calls = []

    def respond(chunk):
        calls.append(chunk)
        if len(calls) == 1:
            time.sleep(1.85)  # e.g. loading a model
        return f"got {chunk}"

    demo, api = _launch_text_stream(respond, time_limit=1)
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            ).json()["event_id"]

            def next_chunk(n):
                if n < 8:
                    time.sleep(0.3)
                    _send_chunk(http, api, event_id, "s", f"c{n}")

            outputs, completed = _stream_outputs(http, api, "s", next_chunk)
            # It went on until its chunks stopped coming
            assert len(outputs) == 8
            assert completed is not None and completed["stream_ended"] is False
    finally:
        demo.close()


def test_a_stream_that_gets_no_chunk_for_its_time_limit_rejoins_by_default():
    demo, api = _launch_text_stream(lambda chunk: f"got {chunk}", time_limit=1)
    try:
        with httpx2.Client(timeout=10) as http:
            http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            _, completed = _stream_outputs(http, api, "s", lambda n: None)
            # The page joins the queue again with its next chunk
            assert completed is not None and completed["stream_ended"] is False
    finally:
        demo.close()


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_a_stream_that_runs_out_of_time_goes_on_while_nobody_waits(executor):
    def respond():
        total = 0
        chunk = yield
        while True:
            total += 1
            chunk = yield f"{chunk} {total}"

    demo, api = _launch_text_stream(respond, executor=executor, time_limit=1)
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]
            started = time.monotonic()

            def next_chunk(n):
                if time.monotonic() - started > 2.5:
                    http.post(f"{api}/stream/{event_id}/close")
                    return
                time.sleep(0.1)
                _send_chunk(http, api, event_id, "s", f"c{n}")

            outputs, completed = _stream_outputs(http, api, "s", next_chunk)
            # Past two periods of its time limit, and with the same generator
            # all along: its count goes on
            assert time.monotonic() - started > 2.5
            assert outputs[-1] == [f"c{len(outputs) - 1} {len(outputs)}"]
            # Closed by the page
            assert completed is not None and completed["stream_ended"] is False
    finally:
        demo.close()


def test_a_generator_stream_gets_a_progress_of_its_own():
    default = gr.Progress(track_tqdm=True)
    seen = []

    def respond(progress=default):
        chunk = yield
        while True:
            seen.append(progress)
            chunk = yield f"got {chunk}"

    demo, api = _launch_text_stream(respond, time_limit=1)
    try:
        with httpx2.Client(timeout=10) as http:
            http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            _stream_outputs(http, api, "s", lambda n: None)
        # As an event's function gets: not the default shared by all streams,
        # and one that tracks tqdm as asked
        assert seen and seen[0] is not default
        assert seen[0].track_tqdm
    finally:
        demo.close()


def test_on_zero_gpu_a_stream_that_goes_on_says_so_once(monkeypatch):
    demo, api = _launch_text_stream(lambda chunk: f"got {chunk}", time_limit=0.5)
    # After the launch, which sets up ZeroGPU itself when it is on
    monkeypatch.setattr("gradio.utils.is_zero_gpu_space", lambda: True)
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "s"},
            )
            event_id = response.json()["event_id"]
            started = time.monotonic()
            logs = []
            with http.stream(
                "GET", f"{api}/queue/data", params={"session_hash": "s"}
            ) as messages:
                for line in messages.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    message = json.loads(line[5:])
                    if message.get("msg") == "log":
                        logs.append(message)
                    elif message.get("msg") == "process_streaming":
                        if time.monotonic() - started > 2:
                            http.post(f"{api}/stream/{event_id}/close")
                        else:
                            time.sleep(0.1)
                            _send_chunk(http, api, event_id, "s", "b")
                    elif message.get("msg") == "process_completed":
                        break
            # Past three periods of its time limit, one notice
            assert len(logs) == 1
            # Not every stream on a ZeroGPU Space uses the GPU
            assert (
                "If it uses the GPU, it keeps using your GPU quota" in (logs[0]["log"])
            )
    finally:
        demo.close()


def test_a_stream_that_runs_out_of_time_hands_over_to_an_event_waiting():
    demo, api = _launch_text_stream(lambda chunk: f"got {chunk}", time_limit=1)
    try:
        with httpx2.Client(timeout=10) as http:
            response = http.post(
                f"{api}/queue/join",
                json={"data": ["a"], "fn_index": 0, "session_hash": "first"},
            )
            event_id = response.json()["event_id"]
            second: list[str] = []

            def next_chunk(n):
                if n == 1:
                    # Waits: the stream holds the only slot
                    joined = http.post(
                        f"{api}/queue/join",
                        json={"data": ["b"], "fn_index": 0, "session_hash": "second"},
                    )
                    second.append(joined.json()["event_id"])
                if time.monotonic() - started > 4:
                    # It did not hand over: end it, for the assertion below
                    http.post(f"{api}/stream/{event_id}/close")
                    return
                time.sleep(0.1)
                _send_chunk(http, api, event_id, "first", f"c{n}")

            started = time.monotonic()
            _, completed = _stream_outputs(http, api, "first", next_chunk)
            assert second
            # Ends at its time limit, and the page joins the queue again
            assert time.monotonic() - started < 2.5
            assert completed is not None and completed["stream_ended"] is False
            # The one that waited gets the slot
            outputs, _ = _stream_outputs(
                http,
                api,
                "second",
                lambda n: http.post(f"{api}/stream/{second[0]}/close"),
            )
            assert outputs == [["got b"]]
    finally:
        demo.close()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="On Windows the queue looks for a free worker every 50 ms (1 ms "
    "elsewhere). A stream whose chunks keep coming frees its worker for less "
    "than that between them, so the second stream never starts and none "
    "waits for a worker.",
)
def test_streams_that_keep_the_workers_busy_hand_over_at_their_time_limit():
    def respond(chunk):
        time.sleep(0.2)
        return chunk

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        text = gr.Textbox()
        audio.stream(respond, text, text, time_limit=1, concurrency_limit=None)
        gr.Button().click(lambda: "clicked", None, text)
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, max_threads=1, executor="thread"
    )
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    client = grc.Client(local_url)
    done = threading.Event()
    try:
        with httpx2.Client(timeout=10) as http:

            def keep_sending(session_hash):
                event_id = http.post(
                    f"{api}/queue/join",
                    json={"data": ["x"], "fn_index": 0, "session_hash": session_hash},
                ).json()["event_id"]
                while not done.wait(0.05):
                    _send_chunk(http, api, event_id, session_hash, "x")

            senders = [
                threading.Thread(target=keep_sending, args=(s,)) for s in ("a", "b")
            ]
            for sender in senders:
                sender.start()
            _wait_for(lambda: demo._queue.streams_waiting_for_worker > 0)
            # Without the hand-over, the click waits for the streams to stop
            assert client.submit(fn_index=1).result(timeout=8) == "clicked"
            done.set()
            for sender in senders:
                sender.join()
    finally:
        done.set()
        client.close()
        demo.close()


def test_a_lease_hands_over_at_its_time_limit_when_streams_hold_the_workers():
    from types import SimpleNamespace

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.queue()
    queue = demo._queue
    closed = []
    fn = SimpleNamespace(close_stream=closed.append)
    event = SimpleNamespace(
        _id="lease",
        fn=fn,
        closed=False,
        concurrency_id="streams",
        told_it_goes_on=False,
        called_once=False,
    )
    waiting = queueing.EventQueue("click", 1)
    waiting.queue.append(cast(queueing.Event, object()))
    queue.event_queue_per_concurrency_id = {
        "streams": queueing.EventQueue("streams", None),
        "click": waiting,
    }
    queue.streams_waiting_for_worker = 1
    # The waiting event could not start anyway (its process is full)
    queue.could_start = lambda waiting: False
    queue.time_up(cast(queueing.Event, event))
    assert closed == []
    queue.could_start = None
    queue.time_up(cast(queueing.Event, event))
    assert closed == ["lease"]


def test_a_stream_called_once_makes_way_for_an_event_waiting_for_a_worker():
    from types import SimpleNamespace

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.queue()
    queue = demo._queue
    # Unlike a page's stream, it keeps its worker slot between its steps
    event = SimpleNamespace(concurrency_id="streams", called_once=True)
    waiting = queueing.EventQueue("click", 1)
    waiting.queue.append(cast(queueing.Event, object()))
    queue.event_queue_per_concurrency_id = {
        "streams": queueing.EventQueue("streams", None),
        "click": waiting,
    }
    queue.active_jobs = [cast(Any, [event])]
    assert queue._slot_wanted(cast(queueing.Event, event))
    # A free worker would start the waiting event anyway
    queue.active_jobs = [None]
    assert not queue._slot_wanted(cast(queueing.Event, event))
    # A stream waiting to take a worker back needs no queued event
    waiting.queue.clear()
    queue.active_jobs = [cast(Any, [event])]
    queue.streams_waiting_for_worker = 1
    assert queue._slot_wanted(cast(queueing.Event, event))


@pytest.mark.asyncio
@pytest.mark.parametrize("closes", [True, False])
async def test_a_lease_has_handed_over_only_if_its_stream_closed(closes):
    from types import SimpleNamespace

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.queue()
    queue = demo._queue
    queue._slot_wanted = lambda event: True

    # As the gateway's, which says False when the app's process did not
    # answer in time and the stream goes on
    async def close_stream(event_id):
        return closes

    event = SimpleNamespace(
        _id="lease",
        fn=SimpleNamespace(close_stream=close_stream),
        closed=False,
        handed_over=False,
    )
    queue.time_up(cast(queueing.Event, event))
    await asyncio.gather(*queue._asyncio_tasks)
    assert event.handed_over is closes


def test_on_time_limit_takes_rejoin_or_stop():
    with gr.Blocks():
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        with pytest.raises(ValueError, match="on_time_limit"):
            audio.stream(
                lambda x: x,
                audio,
                heard,
                time_limit=1,
                on_time_limit="restart",  # ty: ignore[invalid-argument-type]
            )


def test_a_stream_generator_takes_no_parameter_for_the_inputs():
    def takes_chunk(chunk):
        yield chunk

    def has_a_default(chunk=None):
        yield chunk

    def takes_any(*chunks):
        yield chunks

    @gr.cache
    def cached():
        chunk = yield
        while True:
            chunk = yield chunk

    with gr.Blocks():
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        with pytest.raises(ValueError, match="takes chunk"):
            audio.stream(takes_chunk, audio, heard)
        with pytest.raises(ValueError, match="takes chunk"):
            audio.stream(has_a_default, audio, heard)
        # It would fail on the first chunk instead
        with pytest.raises(ValueError, match=r"takes \*chunks"):
            audio.stream(takes_any, audio, heard)
        with pytest.raises(ValueError, match="gr.cache"):
            audio.stream(cached, audio, heard)
        # Each chunk would get a new generator
        with pytest.raises(ValueError, match="queue=False"):
            audio.stream(cached.__wrapped__, audio, heard, queue=False)


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_progress_of_a_chunk_reaches_the_page_before_the_next_chunk(executor):
    def respond(x, progress=gr.Progress()):
        progress(0.5, desc="half way")
        return "chunk"

    demo, api, group = _launch_audio_stream(respond, executor=executor)
    try:
        with httpx2.Client(timeout=10) as http:
            _join(http, api, "s")
            progress = []
            # No second chunk comes: the event waits for it without a worker
            # slot, which must not hold back what the first chunk reported
            try:
                with http.stream(
                    "GET",
                    f"{api}/queue/data",
                    params={"session_hash": "s"},
                    timeout=5,
                ) as messages:
                    for line in messages.iter_lines():
                        if line.startswith("data:"):
                            message = json.loads(line[5:])
                            if message.get("msg") == "progress":
                                progress = message["progress_data"]
                                break
            except httpx2.ReadTimeout:
                pass
            assert [unit["desc"] for unit in progress] == ["half way"]
    finally:
        demo.close()


@pytest.mark.parametrize("executor", ["thread", "process"])
def test_progress_of_a_lease_reaches_the_page_while_it_waits(executor, tmp_path):
    # A WebRTC stream's function reports progress from its own thread while
    # its event waits without a worker slot (e.g. warming up before it sends
    # its first frame)
    import contextvars

    # A file, as with executor="process" the function runs in another process
    slot_freed = tmp_path / "slot_freed"

    def lease(*args):
        progress = gr.Progress()

        def warm_up():
            deadline = time.monotonic() + 10
            while not slot_freed.exists():
                if time.monotonic() > deadline:
                    return
                time.sleep(0.05)
            progress(0.5, desc="warming up")

        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(warm_up,), daemon=True).start()
        yield "admitted"
        while True:
            yield None

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        lease.runs_a_stream = True  # ty: ignore[missing-attribute]
        audio.stream(lease, audio, heard)
    demo.fns[0].lease = True
    demo.fns[0].sends_to_generator = False
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor=executor)
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            _join(http, api, "s")
            progress = []
            try:
                with http.stream(
                    "GET",
                    f"{api}/queue/data",
                    params={"session_hash": "s"},
                    timeout=5,
                ) as messages:
                    for line in messages.iter_lines():
                        if line.startswith("data:"):
                            message = json.loads(line[5:])
                            if message.get("msg") == "process_streaming":
                                # The queue frees the slot as it sends this
                                slot_freed.touch()
                            elif message.get("msg") == "progress":
                                progress = message["progress_data"]
                                break
            except httpx2.ReadTimeout:
                pass
            assert [unit["desc"] for unit in progress] == ["warming up"]
    finally:
        demo.close()


def test_a_message_for_a_session_dropped_from_the_cache_is_dropped():
    # The cache of sessions' messages can drop the session of an event that
    # outlives many newer ones, such as a long stream
    from gradio.server_messages import ProgressMessage

    with gr.Blocks() as demo:
        pass
    event = SimpleNamespace(
        _id="e", alive=True, own_stream=False, session_hash="dropped", streaming=True
    )
    demo._queue.send_message(
        cast(queueing.Event, event), ProgressMessage(progress_data=[])
    )


def test_leaving_the_line_completes_the_event_for_the_client():
    demo, api, group = _launch_audio_stream(lambda x: "chunk")
    try:
        with httpx2.Client(timeout=10) as http:
            _join(http, api, "a")
            _wait_for(lambda: group().current_concurrency == 1)
            waiting = _join(http, api, "b")
            _wait_for(lambda: len(group().queue) == 1)
            http.post(f"{api}/stream/{waiting}/close")
            assert not group().queue
            # The client hears that the event is over, so it stops treating it
            # as running
            completed = False
            with http.stream(
                "GET", f"{api}/queue/data", params={"session_hash": "b"}
            ) as messages:
                for line in messages.iter_lines():
                    if line.startswith("data:"):
                        message = json.loads(line[5:])
                        if message.get("msg") == "process_completed":
                            completed = message.get("event_id") == waiting
                            break
            assert completed
    finally:
        demo.close()


def test_a_stream_dropped_while_waiting_for_a_worker_does_not_run_again():
    calls = []

    def record(x):
        calls.append(time.monotonic())
        return "chunk"

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(record, audio, heard)
        gr.Button().click(lambda: time.sleep(2), None, None)
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, max_threads=1, executor="thread"
    )
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: len(calls) == 1)
            # A long job takes the only worker slot while the stream waits
            http.post(
                f"{api}/queue/join",
                json={"data": [], "fn_index": 1, "session_hash": "busy"},
            )
            _wait_for(lambda: demo._queue.get_active_worker_count() == 1)
            # The next chunk wakes the stream, which waits for the slot...
            http.post(
                f"{api}/stream/{event_id}",
                json={"data": [None], "fn_index": 0, "session_hash": "s"},
            )
            time.sleep(0.2)
            # ...and its session drops it meanwhile (e.g. a reload)
            http.post(f"{api}/reset", json={"event_id": event_id})
            time.sleep(2.5)
            assert len(calls) == 1
    finally:
        demo.close()


def test_chunks_that_arrive_while_waiting_for_a_worker_run_once():
    calls = []
    busy = threading.Event()

    def record(x):
        calls.append(time.monotonic())
        return "chunk"

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        audio.stream(record, audio, heard)
        gr.Button().click(lambda: busy.set() or time.sleep(1), None, None)
    _, local_url, _ = demo.launch(
        prevent_thread_lock=True, max_threads=1, executor="thread"
    )
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: len(calls) == 1)
            http.post(
                f"{api}/queue/join",
                json={"data": [], "fn_index": 1, "session_hash": "busy"},
            )
            _wait_for(busy.is_set)
            # Two chunks while the stream waits for the slot: one call takes both
            for _ in range(2):
                http.post(
                    f"{api}/stream/{event_id}",
                    json={"data": [None], "fn_index": 0, "session_hash": "s"},
                )
            _wait_for(lambda: len(calls) >= 2)
            time.sleep(0.5)
            assert len(calls) == 2
    finally:
        demo.close()


def test_a_log_reaches_a_running_event_between_its_calls():
    # A gr.WebRTC handler logs (gr.Info, gr.Warning) between the calls of its
    # stream's event, while the event holds no worker slot
    from types import SimpleNamespace

    with gr.Blocks() as demo:
        gr.Textbox()
    demo.queue()
    queue = demo._queue
    event = SimpleNamespace(_id="stream-event")
    queue.event_ids_to_events["stream-event"] = cast(queueing.Event, event)
    sent = []
    queue.send_message = lambda event, message: sent.append((event, message))

    queue.log_message("stream-event", "Careful", "Warning", "warning")
    queue.log_message("unknown-event", "Lost", "Info", "info")

    assert [(e._id, m.log, m.level) for e, m in sent] == [
        ("stream-event", "Careful", "warning")
    ]


def test_a_lease_runs_past_its_time_limit_until_it_ends_itself():
    # A gr.WebRTC stream event: a generator that the queue steps each time the
    # event is woken, and that keeps its own time limit
    from gradio.context import LocalContext

    handles = []
    end = []

    async def lease(*args):
        blocks = cast(Any, LocalContext.blocks.get())
        handles.append(blocks._queue.event_handle(LocalContext.event_id.get()))
        yield "admitted"
        while not end:
            yield None

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        # As add_stream_event registers a WebRTC stream's runner
        lease.runs_a_stream = True  # ty: ignore[missing-attribute]
        audio.stream(lease, audio, heard, time_limit=0.5)
    # As add_stream_event makes a WebRTC stream's event
    demo.fns[0].lease = True
    demo.fns[0].sends_to_generator = False
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: bool(handles))
            # Well past the time limit, and nothing woke it meanwhile
            time.sleep(1.5)
            assert event_id in demo._queue.event_ids_to_events
            end.append(True)
            handles[0].wake()
            _wait_for(lambda: event_id not in demo._queue.event_ids_to_events)
    finally:
        demo.close()


def test_a_lease_is_not_finished_by_its_time_limit():
    from types import SimpleNamespace

    fn = SimpleNamespace(connection="stream", time_limit=1, lease=True)
    # Its calls add up past its time limit; the stream keeps that limit itself
    event = SimpleNamespace(
        fn=fn,
        closed=False,
        run_time=5.0,
        uncounted_time=0.0,
        streaming=True,
        called_once=False,
    )
    out_of_time = cast(Any, queueing.Event.out_of_time).fget
    assert out_of_time(event) is False
    # Called once without the page, it has no stream to keep the limit
    event.called_once = True
    assert out_of_time(event) is True
    event.called_once = False
    fn.lease = False
    assert out_of_time(event) is True


def test_a_lease_completes_with_the_outputs_of_its_last_step():
    # As a stream's last outputs do: the step that finishes the run sends its
    # outputs with the event's completion, not in a message of their own
    from gradio.context import LocalContext

    handles = []

    async def lease(*args):
        blocks = cast(Any, LocalContext.blocks.get())
        handle = blocks._queue.event_handle(LocalContext.event_id.get())
        handles.append(handle)
        yield "first"
        handle.finish()
        yield "last"

    with gr.Blocks() as demo:
        audio = gr.Audio(sources=["microphone"], streaming=True)
        heard = gr.Textbox()
        lease.runs_a_stream = True  # ty: ignore[missing-attribute]
        audio.stream(lease, audio, heard)
    # As add_stream_event makes a WebRTC stream's event
    demo.fns[0].lease = True
    demo.fns[0].sends_to_generator = False
    _, local_url, _ = demo.launch(prevent_thread_lock=True, executor="thread")
    api = f"{local_url.rstrip('/')}{API_PREFIX}"
    try:
        with httpx2.Client(timeout=10) as http:
            event_id = _join(http, api, "s")
            _wait_for(lambda: bool(handles))
            streamed = []
            completion = None
            with http.stream(
                "GET", f"{api}/queue/data", params={"session_hash": "s"}
            ) as messages:
                for line in messages.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    message = json.loads(line[5:])
                    if message.get("event_id") != event_id:
                        continue
                    if message.get("msg") == "process_streaming":
                        streamed.append(message["output"]["data"])
                        handles[0].wake()
                    if message.get("msg") == "process_completed":
                        completion = message
                        break
            assert streamed == [["first"]]
            assert completion is not None
            assert completion["success"] is True
            assert completion["output"]["data"] == ["last"]
    finally:
        demo.close()


class TestEtaHints:
    @staticmethod
    def make_demo(eta):
        with gr.Blocks() as demo:
            prompt = gr.Textbox()
            steps = gr.Number()
            out = gr.Textbox()
            gr.Button().click(lambda p, s: p, [prompt, steps], out, eta=eta)
        return demo

    def test_eta_is_stored_on_the_block_function(self):
        demo = self.make_demo(12)
        assert demo.fns[0].eta == 12

    def test_estimate_prefers_event_hint_then_static_eta_then_history(self):
        demo = self.make_demo(None)
        fn = demo.fns[0]
        queue = demo._queue
        assert queue.estimate_process_time(fn) is None

        queue.process_time_per_fn[fn].add(4.0)
        assert queue.estimate_process_time(fn) == 4.0

        fn.eta = 10
        assert queue.estimate_process_time(fn) == 10.0

        event = queueing.Event(None, fn, None, None)  # type: ignore
        event.eta_hint = 2.5
        assert queue.estimate_process_time(fn, event) == 2.5

    def test_callable_eta_receives_raw_inputs(self):
        demo = self.make_demo(lambda prompt, steps: steps * 0.5)
        assert queueing.compute_eta_hint(demo.fns[0], ["a cat", 30]) == 15.0

    @pytest.mark.parametrize("returned", [None, -1])
    def test_none_or_negative_eta_falls_back(self, returned):
        demo = self.make_demo(lambda prompt, steps: returned)
        assert queueing.compute_eta_hint(demo.fns[0], ["a", 1]) is None

    def test_failing_eta_warns_and_falls_back(self):
        demo = self.make_demo(lambda prompt, steps: "soon")
        with pytest.warns(UserWarning, match="eta"):
            assert queueing.compute_eta_hint(demo.fns[0], ["a", 1]) is None

    @pytest.mark.parametrize("eta", [-5, "5", float("inf"), float("nan"), True])
    def test_invalid_eta_is_rejected_when_the_listener_is_created(self, eta):
        with pytest.raises((TypeError, ValueError), match="eta"):
            self.make_demo(eta)

    def test_numpy_eta_is_accepted(self):
        np = pytest.importorskip("numpy")
        demo = self.make_demo(np.int64(5))
        assert demo._queue.estimate_process_time(demo.fns[0]) == 5.0

    @pytest.mark.parametrize(
        "returned,expected",
        [(float("inf"), None), (float("nan"), None), (1e300, queueing.MAX_ETA)],
    )
    def test_non_finite_or_huge_hints_are_rejected_or_capped(self, returned, expected):
        demo = self.make_demo(lambda prompt, steps: returned)
        assert queueing.compute_eta_hint(demo.fns[0], ["a", 1]) == expected

    @pytest.mark.asyncio
    async def test_slow_eta_does_not_block_the_event_loop(self):
        def slow(prompt, steps):
            time.sleep(3)
            return 1

        demo = self.make_demo(slow)
        body = queueing.PredictBodyInternal(
            data=["a", 1], fn_index=0, session_hash="s", request=None
        )
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        task = asyncio.create_task(ticker())
        start = time.monotonic()
        with patch.object(queueing, "ETA_TIMEOUT", 0.5):
            hint = await demo._queue.request_eta_hint(demo.fns[0], body)
        task.cancel()
        assert hint is None
        assert time.monotonic() - start < 2
        assert ticks >= 5

    def test_eta_is_not_called_with_files_the_user_did_not_upload(self, tmp_path):
        seen = []
        demo = self.make_demo(lambda f, steps: seen.append(f) or 1)
        fn = demo.fns[0]

        def file(path):
            return {"path": str(path), "meta": {"_type": "gradio.FileData"}}

        assert queueing.compute_eta_hint(fn, [file("/etc/passwd"), 1]) is None
        assert queueing.compute_eta_hint(fn, [{"path": "/etc/passwd"}, 1]) is None
        assert seen == []

        uploaded = Path(utils.get_upload_folder()) / "eta-test" / "a.txt"
        assert queueing.compute_eta_hint(fn, [file(uploaded), 1]) == 1.0
        assert queueing.compute_eta_hint(fn, [file("https://x.co/a.png"), 1]) == 1.0
        assert len(seen) == 2

    def test_eta_files_respect_blocked_paths(self):
        demo = self.make_demo(lambda f, steps: 1)
        uploaded = Path(utils.get_upload_folder()) / "eta-test" / "a.txt"
        data = [{"path": str(uploaded)}, 1]
        blocked = [str(uploaded.parent)]
        assert queueing.compute_eta_hint(demo.fns[0], data, blocked) is None

    def test_async_eta_is_rejected_when_the_listener_is_created(self):
        async def eta(prompt, steps):
            return 1

        with pytest.raises(TypeError, match="async"):
            self.make_demo(eta)

    def test_eta_returning_an_awaitable_falls_back(self):
        async def later():
            return 1

        demo = self.make_demo(lambda prompt, steps: later())
        with pytest.warns(UserWarning, match="eta"):
            assert queueing.compute_eta_hint(demo.fns[0], ["a", 1]) is None

    def test_eta_warning_does_not_include_client_input(self):
        demo = self.make_demo(lambda prompt, steps: float(steps))
        with pytest.warns(UserWarning) as record:
            queueing.compute_eta_hint(demo.fns[0], ["a", "junk-123"])
        assert "junk-123" not in str(record[0].message)

    def test_running_events_use_their_own_hint_without_history(self):
        demo = self.make_demo(lambda prompt, steps: steps)
        fn = demo.fns[0]
        queue = demo._queue
        queue.create_event_queue_for_fn(fn)
        event_queue = queue.event_queue_per_concurrency_id[fn.concurrency_id]
        event_queue.concurrency_limit = 1
        event_queue.current_concurrency = 1
        start = time.time()
        event_queue.start_times_per_fn[fn].add(start)
        event_queue.eta_hints_per_start_time[start] = 10.0

        waiting = queueing.Event(None, fn, None, None)  # type: ignore
        waiting.eta_hint = 2.0
        event_queue.queue.append(waiting)

        sent = []
        with patch.object(queue, "send_message", lambda e, m: sent.append(m)):
            queue.broadcast_estimations(fn.concurrency_id)
        assert sent[0].rank_eta == pytest.approx(12.0, abs=0.5)

    def test_broadcast_uses_the_hint_of_each_queued_event(self):
        demo = self.make_demo(lambda prompt, steps: steps)
        fn = demo.fns[0]
        queue = demo._queue
        queue.create_event_queue_for_fn(fn)
        event_queue = queue.event_queue_per_concurrency_id[fn.concurrency_id]
        event_queue.concurrency_limit = 1
        for steps in (3, 5):
            event = queueing.Event(None, fn, None, None)  # type: ignore
            event.eta_hint = queueing.compute_eta_hint(fn, ["a", steps])
            event_queue.queue.append(event)

        sent = []
        with patch.object(queue, "send_message", lambda e, m: sent.append(m)):
            queue.broadcast_estimations(fn.concurrency_id)
        assert [m.rank_eta for m in sent] == [3.0, 8.0]
