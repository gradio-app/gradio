"""TEMPORARY: why streams do not wait for a worker on Windows."""

import threading
import time

import gradio_client as grc
import httpx2

import gradio as gr
from gradio.route_utils import API_PREFIX


def test_diag():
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
    t0 = time.monotonic()
    log: list = []
    try:
        with httpx2.Client(timeout=10) as http:

            def keep_sending(session_hash):
                r = http.post(
                    f"{api}/queue/join",
                    json={"data": ["x"], "fn_index": 0, "session_hash": session_hash},
                )
                log.append(
                    (
                        round(time.monotonic() - t0, 2),
                        session_hash,
                        "join",
                        r.status_code,
                        r.text[:200],
                    )
                )
                event_id = r.json()["event_id"]
                while not done.wait(0.05):
                    s = time.monotonic()
                    r = http.post(
                        f"{api}/stream/{event_id}",
                        json={
                            "data": ["x"],
                            "fn_index": 0,
                            "session_hash": session_hash,
                        },
                    )
                    log.append(
                        (
                            round(time.monotonic() - t0, 2),
                            session_hash,
                            "chunk",
                            r.status_code,
                            round(time.monotonic() - s, 3),
                            r.text[:120],
                        )
                    )

            senders = [
                threading.Thread(target=keep_sending, args=(s,)) for s in ("a", "b")
            ]
            for sender in senders:
                sender.start()
            q = demo._queue
            end = time.monotonic() + 15
            seen = 0
            while time.monotonic() < end:
                seen = max(seen, q.streams_waiting_for_worker)
                log.append(
                    (
                        round(time.monotonic() - t0, 2),
                        "state",
                        q.streams_waiting_for_worker,
                        [bool(j) for j in q.active_jobs],
                        [
                            (round(e.run_time, 2), e.out_of_time, e.called_once)
                            for e in list(q.event_ids_to_events.values())
                        ],
                    )
                )
                time.sleep(0.05)
            done.set()
            for sender in senders:
                sender.join()
    finally:
        done.set()
        client.close()
        demo.close()
    print("\n".join(map(str, log[:900])))
    assert seen > 0, "never waited"
