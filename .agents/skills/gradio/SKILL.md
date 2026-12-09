---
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

- [Quickstart](https://www.gradio.app/guides/quickstart)
- [Server Mode](https://www.gradio.app/guides/server-mode)
- [The Interface Class](https://www.gradio.app/guides/the-interface-class)
- [Blocks and Event Listeners](https://www.gradio.app/guides/blocks-and-event-listeners)
- [Controlling Layout](https://www.gradio.app/guides/controlling-layout)
- [More Blocks Features](https://www.gradio.app/guides/more-blocks-features)
- [Custom CSS and JS](https://www.gradio.app/guides/custom-CSS-and-JS)
- [Streaming Outputs](https://www.gradio.app/guides/streaming-outputs)
- [Streaming Inputs](https://www.gradio.app/guides/streaming-inputs)
- [Sharing Your App](https://www.gradio.app/guides/sharing-your-app)
- [Custom HTML Components](https://www.gradio.app/guides/custom-HTML-components)
- [Workflows](https://www.gradio.app/guides/workflows)
- [Building an MCP Server with Gradio](https://www.gradio.app/guides/building-mcp-server-with-gradio)
- [Getting Started with the Python Client](https://www.gradio.app/guides/getting-started-with-the-python-client)
- [Getting Started with the JS Client](https://www.gradio.app/guides/getting-started-with-the-js-client)

## Primary Pattern: `gr.App`

`gr.App` inherits from FastAPI and adds `@app.api()` (alias `@app.queue()`), `@app.mcp`, and `app.launch()`. Register compute functions with `@app.api()`, and serve the frontend as static files mounted at `/`:

```python
from fastapi.staticfiles import StaticFiles
import gradio as gr

app = gr.App()

@app.api(name="hello")
def hello(name: str) -> str:
    return f"Hello, {name}!"

app.mount("/", StaticFiles(directory="static", html=True))  # static/index.html is the page

app.launch()
```

In `static/index.html`, call the endpoint with the JavaScript client:

```html
<script type="module">
  import { Client } from "https://cdn.jsdelivr.net/npm/@gradio/client/dist/index.min.js";
  const client = await Client.connect(location.origin);
  const result = await client.predict("/hello", { name: "World" });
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
    return f"Hello {name}!"

gr.Interface(fn=greet, inputs="text", outputs="text").launch()
```

**Blocks** (low-level): flexible Python layout with explicit event wiring.

```python
import gradio as gr

with gr.Blocks() as demo:
    name = gr.Textbox(label="Name")
    output = gr.Textbox(label="Greeting")
    btn = gr.Button("Greet")
    btn.click(fn=lambda n: f"Hello {n}!", inputs=name, outputs=output)

demo.launch()
```

**ChatInterface**: high-level wrapper for chatbot UIs.

```python
import gradio as gr

def respond(message, history):
    return f"You said: {message}"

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
    return f"[processed] {text}"

gr.Workflow(
    bind={"clean": clean, "tag": tag},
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

- **`gr.HTML`**: Use when you already have a `gr.Blocks` app and need a single custom widget or display alongside standard Gradio components. It supports `html_template` (with `${}` JS expressions and `{{}}` Handlebars syntax), `css_template` for scoped styles, and `js_on_load` for interactivity (`props.value` updates the value, `trigger('event_name')` fires Gradio events). For reuse, subclass `gr.HTML` and define `api_info()` for API/MCP support. See the [Custom HTML Components guide](https://www.gradio.app/guides/custom-HTML-components).
- **Custom CSS (`css=` in `launch()`)**: Use only for minor styling tweaks to an existing `gr.Blocks` app. Prefer Gradio themes (`theme=`) over CSS overrides, and avoid brittle DOM selectors targeting Gradio's internal markup. If the styling needs are substantial, switch to `gr.App` with your own HTML/CSS. See the [Custom CSS and JS guide](https://www.gradio.app/guides/custom-CSS-and-JS).

## MCP Server

Any Gradio app — whether `gr.App` or `gr.Blocks` — can also be an MCP server: `app.launch(mcp_server=True)` (requires `pip install "gradio[mcp]"`). With `gr.App`, tag functions with `@app.mcp.tool()`. Each MCP tool is served at `/gradio_api/mcp/`, with the tool description and argument schema taken from the function's docstring and type hints, so write both carefully.

See the [full guide](https://www.gradio.app/guides/building-mcp-server-with-gradio).
