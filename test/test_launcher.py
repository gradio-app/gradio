import httpx2
import pytest

import gradio as gr


def test_server_footer_links_without_runs_page():
    app = gr.Blocks(mode="server")
    app.footer_links = ["api", "gradio", "settings", "runs"]
    app.run_history = False
    assert app.get_config_file()["footer_links"] == ["api", "gradio", "settings"]


@pytest.mark.parametrize("visibility", ["public", "private", "undocumented"])
def test_nested_chat_launcher_maps_model_calls_to_their_own_endpoint(visibility):
    def respond(message, history):
        return message

    with gr.Blocks() as demo:
        gr.ChatInterface(respond, api_name="chat")
        gr.ChatInterface(
            respond, api_name="chat", api_visibility=visibility, editable=True
        )
    deps = {dep["id"]: dep for dep in demo.config["dependencies"]}
    mapped = [
        deps[dep["launcher_api"]] for dep in deps.values() if "launcher_api" in dep
    ]
    assert [dep["api_name"] for dep in mapped] == ["chat"] * 3 + ["chat_1"] * 4
    assert all(dep["api_visibility"] == visibility for dep in mapped[3:])
    assert all(
        dep.get("launcher_hidden")
        for dep in deps.values()
        if "launcher_message_output" in dep
    )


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
        config = httpx2.get(url + "config").json()
        assert config["footer_links"] == [
            "api",
            "gradio",
            "settings",
            "runs",
        ]
    finally:
        demo.close()
