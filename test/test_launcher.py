import httpx2
import pytest

import gradio as gr
from gradio.launcher import server_footer_links


def test_server_footer_links():
    links = ["api", "gradio", "settings", "runs", {"label": "x"}]
    assert server_footer_links(links, runs_page=True) == ["api", "gradio", "runs"]
    assert server_footer_links(links, runs_page=False) == ["api", "gradio"]
    assert server_footer_links(None, runs_page=True) == []


@pytest.mark.parametrize("visibility", ["public", "private", "undocumented"])
def test_nested_chat_launcher_uses_its_own_public_endpoint(visibility):
    def respond(message, history):
        return message

    with gr.Blocks() as demo:
        gr.ChatInterface(respond, api_name="chat")
        gr.ChatInterface(respond, api_name="chat", api_visibility=visibility)
    deps = {dep["id"]: dep for dep in demo.config["dependencies"]}
    mapped = [
        deps[dep["launcher_api"]] for dep in deps.values() if "launcher_api" in dep
    ]
    assert [dep["api_name"] for dep in mapped] == (
        ["chat", "chat_1"] if visibility == "public" else ["chat"]
    )
    assert all(dep["api_visibility"] == "public" for dep in mapped)


def test_blocks_page_has_no_launcher_script():
    """@gradio/client shows the launcher on the Blocks page: the page's HTML
    doesn't load it, and the config keeps every footer link."""
    with gr.Blocks() as demo:
        gr.Textbox()
    _, url, _ = demo.launch(
        prevent_thread_lock=True, ssr_mode=False, footer_position="bottom-left"
    )
    try:
        page = httpx2.get(url).text
        assert "launcher.js" not in page
        assert httpx2.get(url + "gradio_api/launcher.js").status_code == 404
        config = httpx2.get(url + "config").json()
        assert config["footer_position"] == "bottom-left"
        assert config["footer_links"] == [
            "api",
            "gradio",
            "settings",
            "runs",
        ]
    finally:
        demo.close()
