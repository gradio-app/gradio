"""Generates .agents/skills/gradio/ from Gradio's docstrings, guides, and demos.

Usage:
    python scripts/generate_skill.py          # regenerate
    python scripts/generate_skill.py --check  # CI: fail if output would change
"""

import argparse
import os
import shutil
import sys
import tempfile

DIR = os.path.dirname(__file__)
REPO_ROOT = os.path.abspath(os.path.join(DIR, ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "client", "python"))
sys.path.insert(0, REPO_ROOT)

from gradio_client.documentation import generate_documentation  # noqa: E402

import gradio  # noqa: E402, F401

DEMOS_DIR = os.path.join(REPO_ROOT, "demo")
SKILL_DIR = os.path.join(REPO_ROOT, ".agents", "skills", "gradio")

CURATED_GUIDES = [
    "quickstart",
    "server-mode",
    "the-interface-class",
    "blocks-and-event-listeners",
    "controlling-layout",
    "more-blocks-features",
    "custom-CSS-and-JS",
    "streaming-outputs",
    "streaming-inputs",
    "sharing-your-app",
    "custom-HTML-components",
    "workflows",
    "building-mcp-server-with-gradio",
    "getting-started-with-the-python-client",
    "getting-started-with-the-js-client",
]

IMPORTANT_DEMOS = [
    "blocks_essay_simple",
    "blocks_flipper",
    "blocks_form",
    "blocks_hello",
    "blocks_layout",
    "calculator",
    "chatbot_simple",
    "chatbot_streaming",
    "chatinterface_echo_multimodal",
    "custom_css",
    "fake_diffusion",
    "hello_world",
    "image_editor",
    "on_listener_decorator",
    "render_merge",
    "reverse_audio_2",
    "sepia_filter",
    "server_app",
    "sort_records",
    "star_rating_component",
    "streaming_simple",
    "tabbed_interface_lite",
    "tax_calculator",
    "timer_simple",
    "variable_outputs",
    "video_identity",
]

KEY_COMPONENTS = [
    "Textbox",
    "Number",
    "Slider",
    "Checkbox",
    "Dropdown",
    "Radio",
    "Image",
    "Audio",
    "Video",
    "File",
    "Chatbot",
    "DataFrame",
    "Button",
    "Markdown",
    "HTML",
]


def load_all_demo_code():
    demos = {}
    for demo_folder in os.listdir(DEMOS_DIR):
        runfile = os.path.join(DEMOS_DIR, demo_folder, "run.py")
        if not os.path.exists(runfile):
            continue
        with open(runfile) as f:
            code = f.read()
            code = code.replace("# type: ignore", "").replace(
                'if __name__ == "__main__":\n    demo.launch()', "demo.launch()"
            )
            demos[demo_folder] = code
    return demos


def build_signature(entry):
    params = ", ".join(
        p["name"]
        + ": "
        + str(p["annotation"])
        + (" = " + str(p["default"]) if "default" in p else "")
        for p in entry["parameters"]
    )
    return f"{entry['name']}({params})"


def organize_docs(raw_docs):
    organized = {
        "building": {},
        "components": {},
        "helpers": {},
        "modals": {},
        "routes": {},
        "chatinterface": {},
    }
    for mode in raw_docs:
        for c in raw_docs[mode]:
            for p in c.get("parameters", []):
                p["annotation"] = str(p["annotation"])
                if "default" in p:
                    p["default"] = str(p["default"])
            for fn in c["fns"]:
                for p in fn.get("parameters", []):
                    p["annotation"] = str(p["annotation"])
                    if "default" in p:
                        p["default"] = str(p["default"])
            if mode == "component":
                organized["components"][c["name"]] = c
            elif mode == "py-client":
                continue
            elif mode in organized:
                organized[mode][c["name"]] = c
            else:
                organized["building"][c["name"]] = c
    return organized


def build_events_matrix(organized):
    component_events = {}
    for name, comp in organized["components"].items():
        if hasattr(comp.get("class"), "EVENTS"):
            events = [
                fn["name"]
                for fn in comp["fns"]
                if fn["name"] in [str(e) for e in comp["class"].EVENTS]
            ]
            if events:
                component_events[name] = events
    return component_events


def generate_examples(all_demos):
    lines = ["# Gradio End-to-End Examples\n"]
    lines.append("Complete working Gradio apps for reference.\n")

    for demo_name in IMPORTANT_DEMOS:
        if demo_name not in all_demos:
            continue
        pretty = demo_name.replace("_", " ").title()
        code = all_demos[demo_name].strip()
        lines.append(f"## {pretty}\n")
        lines.append(f"```python\n{code}\n```\n")

    return "\n".join(lines)


def generate_api_signatures(organized):
    """Generate API signatures for commonly used components."""
    lines = ["# Component API Signatures\n"]
    lines.append("Quick reference for common Gradio component constructors.\n")

    for name in KEY_COMPONENTS:
        if name not in organized["components"]:
            continue
        entry = organized["components"][name]
        sig = build_signature(entry)
        desc = entry.get("description", "").replace("<br>", " ").strip()
        lines.append(f"## `{name}`\n")
        lines.append(f"```python\n{sig}\n```\n")
        if desc:
            lines.append(f"{desc}\n")
    return "\n".join(lines)


def generate_event_listeners(organized):
    """Generate event listener documentation."""
    events_matrix = build_events_matrix(organized)

    lines = ["# Event Listeners\n"]
    lines.append("Events supported by each component.\n\n")

    lines.append("## Event Listener Signature\n")
    lines.append("```python")
    lines.append("""component.event_name(
    fn: Callable | None | Literal["decorator"] = "decorator",
    inputs: Component | Sequence[Component] | set[Component] | None = None,
    outputs: Component | Sequence[Component] | set[Component] | None = None,
    api_name: str | None = None,
    api_description: str | None | Literal[False] = None,
    scroll_to_output: bool = False,
    show_progress: Literal["full", "minimal", "hidden"] = "full",
    show_progress_on: Component | Sequence[Component] | None = None,
    queue: bool = True,
    batch: bool = False,
    max_batch_size: int = 4,
    preprocess: bool = True,
    postprocess: bool = True,
    cancels: dict[str, Any] | list[dict[str, Any]] | None = None,
    trigger_mode: Literal["once", "multiple", "always_last"] | None = None,
    js: str | None = None,
    concurrency_limit: int | None | Literal["default"] = "default",
    concurrency_id: str | None = None,
    api_visibility: Literal["public", "private", "undocumented"] = "public",
    time_limit: int | None = None,
    on_time_limit: Literal["rejoin", "stop"] = "rejoin",
    stream_every: float | None = None,
    key: int | str | tuple[int | str, ...] | None = None,
    validator: Callable | None = None,
    transport: Literal["webrtc"] | WebRTCOptions | None = None,
) -> Dependency""")
    lines.append("```\n")

    lines.append("## Supported Events by Component\n")
    for comp, events in sorted(events_matrix.items()):
        lines.append(f"- **{comp}**: {', '.join(events)}\n")

    return "\n".join(lines)


def generate_skill_md(organized, guide_links):
    # Build list of key component names for main doc
    key_component_list = []
    for name in KEY_COMPONENTS:
        if name in organized["components"]:
            key_component_list.append(f"- `{name}`")

    guide_list = "\n".join(
        f"- [{title}](https://www.gradio.app/guides/{slug})"
        for title, slug in guide_links
    )

    skill_md = f"""---
name: gradio
description: Build Gradio web apps, APIs, and ML demos in Python with gr.App (primary, formerly gr.Server) or built-in UI components (gr.Blocks, gr.Interface). Use when creating, modifying, debugging, or answering questions about Gradio.
---

# Gradio

Gradio is a Python library for building web apps, APIs, and ML demos. **`gr.App`** (formerly `gr.Server`, which remains an alias) is the primary way to build Gradio apps — it is included in core `pip install gradio` and gives you a FastAPI server with Gradio's queue, SSE/WebRTC streaming, Python/JS clients, MCP tools, ZeroGPU, and Spaces hosting, paired with any frontend you want.

## Choosing the Right Approach

- **Default to `gr.App`** for custom apps, custom UIs, custom styling/layouts, full FastAPI control, APIs, or MCP services. Serve your frontend (plain HTML/JS/CSS, React, Svelte, Vue, etc.) as static files mounted at `/` and call `@app.api()` endpoints with `@gradio/client`.
- **Use `gr.Interface`, `gr.Blocks`, or `gr.ChatInterface`** (requires `pip install "gradio[components]"`) when the user specifically wants a quick Python-only demo built from Gradio's pre-built components.
- **Treat `gr.HTML` and custom CSS as escape hatches, not the default.** Do not reach for `gr.HTML` or heavy custom CSS overrides to build a custom UI inside `gr.Blocks` — use `gr.App` instead.

## References
- `references/examples.md` - Illustrative examples showcasing the core Gradio API.
- `references/api-signatures.md` - API signatures of commonly used components.
- `references/event-listeners.md` - API signatures of events supported by each component.

## Guides

Detailed guides on specific topics (read these when relevant):

{guide_list}

## Primary Pattern: `gr.App`

`gr.App` inherits from FastAPI and adds `@app.api()` (alias `@app.queue()`), `@app.mcp`, and `app.launch()`. Register compute functions with `@app.api()`, and serve the frontend as static files mounted at `/`:

```python
from fastapi.staticfiles import StaticFiles
import gradio as gr

app = gr.App()

@app.api(name="hello")
def hello(name: str) -> str:
    return f"Hello, {{name}}!"

app.mount("/", StaticFiles(directory="static", html=True))  # static/index.html is the page

app.launch()
```

In `static/index.html`, call the endpoint with the JavaScript client:

```html
<script type="module">
  import {{ Client }} from "https://cdn.jsdelivr.net/npm/@gradio/client/dist/index.min.js";
  const client = await Client.connect(location.origin);
  const result = await client.predict("/hello", {{ name: "World" }});
  console.log(result.data[0]);
</script>
```

Always prefer static files mounted at `/` (HTML, JS, CSS, images, or the build output of a React/Svelte/Vue app) over returning HTML from a Python route such as `@app.get("/")`. A Gradio app runs in two processes: static files are served by the gateway process, so the page loads instantly while the model is busy, whereas a Python route runs in the same process as the model and waits for it.

Key rules for `gr.App`:
- Don't put files or folders named `gradio_api`, `config`, `login`, `logout`, or `monitoring` at the top of the static folder: Gradio serves its API at those paths, and `launch()` raises an error.
- Use `@app.get()`/`@app.post()` only for light routes. If a Python route must stay responsive while functions run, define it on a FastAPI `APIRouter` in a separate module and pass it as `gr.App(gateway="web:router")`.
- Don't call `app.add_middleware()` with the default process executor; define a `middleware` list in the `gateway` module instead.
- Generator functions decorated with `@app.api()` automatically stream results over SSE.
- For low-latency webcam/microphone streaming, pass `transport="webrtc"` to `@app.api()` and annotate media with `gr.VideoFrame` / `gr.AudioChunk` (requires `pip install "gradio[webrtc]"`).
- On ZeroGPU Spaces, browser frontends must call `@app.api()` endpoints through `@gradio/client` so ZeroGPU quota headers are forwarded.

See the [Server Mode guide](https://www.gradio.app/guides/server-mode).

## Built-in UI Components (`gradio[components]`)

For quick Python-only prototypes using pre-built components, install `pip install "gradio[components]"`:

**Interface** (high-level): wraps a function with input/output components.

```python
import gradio as gr

def greet(name):
    return f"Hello {{name}}!"

gr.Interface(fn=greet, inputs="text", outputs="text").launch()
```

**Blocks** (low-level): flexible Python layout with explicit event wiring.

```python
import gradio as gr

with gr.Blocks() as demo:
    name = gr.Textbox(label="Name")
    output = gr.Textbox(label="Greeting")
    btn = gr.Button("Greet")
    btn.click(fn=lambda n: f"Hello {{n}}!", inputs=name, outputs=output)

demo.launch()
```

**ChatInterface**: high-level wrapper for chatbot UIs.

```python
import gradio as gr

def respond(message, history):
    return f"You said: {{message}}"

gr.ChatInterface(fn=respond).launch()
```

**Workflow**: builds a visual, node-based pipeline from Hugging Face Spaces,
models, datasets, and Python functions. `gr.Workflow` is a standalone app, so
do not create it inside a `gr.Blocks` context.

```python
import gradio as gr

def clean(text: str) -> str:
    return text.strip().lower()

def tag(text: str) -> str:
    return f"[processed] {{text}}"

gr.Workflow(
    bind={{"clean": clean, "tag": tag}},
    edges=[("clean", "tag")],
).launch()
```

The graph is saved to `workflow.json` next to the script (or the path passed as
`graph=`), and you can write or edit that file directly to build workflows
programmatically. It has `references` (inputs), `operators` (processing steps)
and `subjects` (outputs), connected by `edges` between typed ports (`image`,
`audio`, `video`, `text`, `number`, `boolean`, `gallery`, `file`, `json`,
`model3d`, `any`). Operator `kind` is one of:

- `"space"`: a Gradio Space, with `space_id` and `endpoint`
- `"model"`: a Hugging Face model via Inference Providers, with `model_id` and an `endpoint` such as `text_to_image`
- `"dataset"`: one row of a Hub dataset per run, with `dataset_id`, `dataset_config` and `dataset_split`
- `"fn"`: a Python function, whose `fn` value matches a key in `bind=`

`edges=` only wires bound Python functions, and is ignored once the workflow file
exists. See the [Workflows guide](https://www.gradio.app/guides/workflows) for
the full JSON format, deployment and ZeroGPU quotas.

## Escape Hatches: `gr.HTML` and Custom CSS

Prefer `gr.App` whenever a user asks for a custom UI, custom layout, or bespoke styling. Only reach for `gr.HTML` or custom CSS as escape hatches inside an existing `gr.Blocks` app:

- **`gr.HTML`**: Use when you already have a `gr.Blocks` app and need a single custom widget or display alongside standard Gradio components. It supports `html_template` (with `${{}}` JS expressions and `{{{{}}}}` Handlebars syntax), `css_template` for scoped styles, and `js_on_load` for interactivity (`props.value` updates the value, `trigger('event_name')` fires Gradio events). For reuse, subclass `gr.HTML` and define `api_info()` for API/MCP support. See the [Custom HTML Components guide](https://www.gradio.app/guides/custom-HTML-components).
- **Custom CSS (`css=` in `launch()`)**: Use only for minor styling tweaks to an existing `gr.Blocks` app. Prefer Gradio themes (`theme=`) over CSS overrides, and avoid brittle DOM selectors targeting Gradio's internal markup. If the styling needs are substantial, switch to `gr.App` with your own HTML/CSS. See the [Custom CSS and JS guide](https://www.gradio.app/guides/custom-CSS-and-JS).

## MCP Server

Any Gradio app — whether `gr.App` or `gr.Blocks` — can also be an MCP server: `app.launch(mcp_server=True)` (requires `pip install "gradio[mcp]"`). With `gr.App`, tag functions with `@app.mcp.tool()`. Each MCP tool is served at `/gradio_api/mcp/`, with the tool description and argument schema taken from the function's docstring and type hints, so write both carefully.

See the [full guide](https://www.gradio.app/guides/building-mcp-server-with-gradio).
"""
    return skill_md.strip() + "\n"


GUIDE_TITLES = {
    "quickstart": "Quickstart",
    "the-interface-class": "The Interface Class",
    "blocks-and-event-listeners": "Blocks and Event Listeners",
    "controlling-layout": "Controlling Layout",
    "more-blocks-features": "More Blocks Features",
    "custom-CSS-and-JS": "Custom CSS and JS",
    "streaming-outputs": "Streaming Outputs",
    "streaming-inputs": "Streaming Inputs",
    "sharing-your-app": "Sharing Your App",
    "custom-HTML-components": "Custom HTML Components",
    "workflows": "Workflows",
    "server-mode": "Server Mode",
    "building-mcp-server-with-gradio": "Building an MCP Server with Gradio",
    "getting-started-with-the-python-client": "Getting Started with the Python Client",
    "getting-started-with-the-js-client": "Getting Started with the JS Client",
}


def generate_to(output_dir):
    raw_docs = generate_documentation()
    organized = organize_docs(raw_docs)
    all_demos = load_all_demo_code()

    os.makedirs(output_dir, exist_ok=True)

    guide_links = []
    for guide_name in CURATED_GUIDES:
        title = GUIDE_TITLES.get(guide_name, guide_name.replace("-", " ").title())
        guide_links.append((title, guide_name))

    # Create references subdirectory
    references_dir = os.path.join(output_dir, "references")
    os.makedirs(references_dir, exist_ok=True)

    # Generate main skill file
    skill_md = generate_skill_md(organized, guide_links)
    with open(os.path.join(output_dir, "SKILL.md"), "w") as f:
        f.write(skill_md)

    # Generate reference files
    examples = generate_examples(all_demos)
    with open(os.path.join(references_dir, "examples.md"), "w") as f:
        f.write(examples)

    api_signatures = generate_api_signatures(organized)
    with open(os.path.join(references_dir, "api-signatures.md"), "w") as f:
        f.write(api_signatures)

    event_listeners = generate_event_listeners(organized)
    with open(os.path.join(references_dir, "event-listeners.md"), "w") as f:
        f.write(event_listeners)

    return skill_md


def files_equal(path1, path2):
    if not os.path.exists(path1) or not os.path.exists(path2):
        return False
    with open(path1) as f1, open(path2) as f2:
        return f1.read() == f2.read()


def check(output_dir):
    tmp = tempfile.mkdtemp()
    try:
        tmp_skill = os.path.join(tmp, "gradio")
        generate_to(tmp_skill)

        generated_files = [
            "SKILL.md",
            "references/examples.md",
            "references/api-signatures.md",
            "references/event-listeners.md",
        ]
        stale = []
        for fname in generated_files:
            existing = os.path.join(output_dir, fname)
            fresh = os.path.join(tmp_skill, fname)
            if not files_equal(existing, fresh):
                stale.append(fname)

        if stale:
            print("ERROR: Skill files are out of date. Stale files:")
            for f in stale:
                print(f"  {f}")
            print("\nRun `python scripts/generate_skill.py` to update.")
            sys.exit(1)

        print("OK: Skill files are up to date.")
    finally:
        shutil.rmtree(tmp)


def main():
    parser = argparse.ArgumentParser(description="Generate Gradio skill files.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check if files are up to date (for CI). Exits with code 1 if stale.",
    )
    args = parser.parse_args()

    if args.check:
        check(SKILL_DIR)
        return

    print("Generating Gradio skill...")

    if os.path.exists(SKILL_DIR):
        shutil.rmtree(SKILL_DIR)

    skill_md = generate_to(SKILL_DIR)
    skill_lines = len(skill_md.splitlines())

    for name in os.listdir(SKILL_DIR):
        path = os.path.join(SKILL_DIR, name)
        if os.path.isdir(path) and not os.path.islink(path):
            count = len(os.listdir(path))
            print(f"  {name}/: {count} files")
        elif os.path.isfile(path):
            with open(path) as f:
                lines = len(f.readlines())
            print(f"  {name}: {lines} lines")

    print(f"\nDone! Output in {SKILL_DIR}")
    if skill_lines > 500:
        print(f"  WARNING: SKILL.md is {skill_lines} lines (recommended <500)")


if __name__ == "__main__":
    main()
