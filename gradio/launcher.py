"""The Gradio launcher: a tab docked in the bottom-right corner of the page,
in place of the footer.

It shows the page's running and queued events, offers the call behind a run
as Python, JavaScript, cURL or an MCP tool call, and holds the footer's links.
It ships with @gradio/client, which shows it when it connects to the app from
the app's own page: the Blocks page, or a `gr.Server` app's own frontend.
Nothing is added to the app's HTML.

The app's config tells the client which links to show (`footer_links`). An
app turns the launcher off with `footer_links=[]`, and a page with
`Client.connect(url, { launcher: false })`.
"""

from __future__ import annotations

from typing import Any

SERVER_LINKS = ("api", "gradio", "runs")
"""The links a `gr.Server` app can show: the settings panel only exists in
the Blocks page."""


def server_footer_links(
    footer_links: list[Any] | None, *, runs_page: bool
) -> list[str | dict[str, str]]:
    """The items of a `gr.Server` app's `footer_links` that its launcher can
    show. "runs" needs the run history page, which is part of the Gradio UI
    (`gradio_components`)."""
    return [
        link
        for link in footer_links or []
        if link in SERVER_LINKS and (link != "runs" or runs_page)
    ]
