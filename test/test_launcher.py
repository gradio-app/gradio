import httpx2

import gradio as gr
from gradio.launcher import server_footer_links


def test_server_footer_links():
    links = ["api", "gradio", "settings", "runs", {"label": "x"}]
    assert server_footer_links(links, runs_page=True) == ["api", "gradio", "runs"]
    assert server_footer_links(links, runs_page=False) == ["api", "gradio"]
    assert server_footer_links(None, runs_page=True) == []


def test_blocks_page_has_no_launcher_script():
    """@gradio/client shows the launcher on the Blocks page: the page's HTML
    doesn't load it, and the config keeps every footer link."""
    with gr.Blocks() as demo:
        gr.Textbox()
    _, url, _ = demo.launch(prevent_thread_lock=True, ssr_mode=False)
    try:
        page = httpx2.get(url).text
        assert "launcher.js" not in page
        assert httpx2.get(url + "gradio_api/launcher.js").status_code == 404
        assert httpx2.get(url + "config").json()["footer_links"] == [
            "api",
            "gradio",
            "settings",
            "runs",
        ]
    finally:
        demo.close()
