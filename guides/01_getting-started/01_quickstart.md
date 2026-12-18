# Quickstart

Gradio is an open-source Python web framework for building any kind of web app, and it is built for AI apps in particular. Most web servers are optimized for quick requests that return in milliseconds. AI apps are different: their endpoints are heavy, long-running and hungry for memory and GPUs.

With **`gr.App`**, you get a backend made for that workload: a server that stays responsive while your model works, a queue that handles many users at once, and an API, clients and MCP server for every function. Use Gradio's UI components, or bring your own frontend in HTML/JS/CSS, React, Svelte or Vue. When you're ready to share it, `app.launch(share=True)` gives you a temporary public link in seconds, or you can host it permanently on [Hugging Face Spaces](https://huggingface.co/spaces).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://github.com/gradio-app/gradio/blob/7.0-dev/guides/assets/gr_app_quickstart_dark.gif?raw=true">
  <source media="(prefers-color-scheme: light)" srcset="https://github.com/gradio-app/gradio/blob/7.0-dev/guides/assets/gr_app_quickstart_light.gif?raw=true">
  <img src="https://github.com/gradio-app/gradio/blob/7.0-dev/guides/assets/gr_app_quickstart_light.gif?raw=true" alt="gr.App quickstart demo" style="padding-bottom: 10px">
</picture>

### Why Gradio?

- **No more UI freezes (>10x faster than FastAPI under load):** `gr.App` runs the web server in its own gateway process that never imports your code, so a function holding the GIL can't block a page load. With 50 concurrent CPU-heavy model calls, Gradio 7 stays interactive in **~0.15 s** vs **2.01 s** for plain FastAPI.
- **Autoscaling in one argument:** Pass `replicas="auto"` to `launch()` and Gradio starts more copies of your app while requests wait and memory allows, retiring copies that aren't needed.
- **A queue for every workload:** LLM token streaming (`yield` over SSE), batch jobs, and live audio/video over WebRTC (`transport="webrtc"`) all share the same omni-queue, each with a queue position, ETA, concurrency limit, and time limit, with no additional setup.
- **Sessions that survive anything:** Outputs, `gr.State`, and running jobs come back after a page refresh, a server restart, or a hop to another replica, with no sticky sessions required.
- **Your frontend, our backend, with a lightweight core:** `pip install gradio` installs just the core server, queue, API, `gr.App`, MCP, and client (UI components, numpy, pandas, and Pillow are optional in `gradio[components]`). Decorate a function with `@app.api` and keep full FastAPI compatibility underneath.
- **Every app is an agent tool:** One decorator gives you a REST/SSE API, Python and JavaScript clients, and an MCP server (`mcp_server=True`). Launch with `share=True` for an instant public URL and a link that opens your tools in HuggingChat.
- **Native ZeroGPU & Spaces:** Free dynamic GPU resources (including Nvidia RTX Pro 6000 Blackwell) with native ZeroGPU support on Hugging Face Spaces, built-in OAuth, and no monkey-patching, so progress bars, info, and warnings work directly from inside the GPU worker.

It just takes a few lines of Python to build your first app, so let's get started 💫


## Installation

**Prerequisite**: Gradio requires [Python 3.11 or higher](https://www.python.org/downloads/).


We recommend installing Gradio using `pip`, which is included by default in Python. Run this in your terminal or command prompt:

```bash
pip install --upgrade gradio
```

This installs core Gradio: `gr.App`, the queue, the API engine, and the Python client. If you also want Gradio's pre-built Python UI components (`gr.Blocks`, `gr.Interface`, `gr.ChatInterface`), install the `components` extra:

```bash
pip install "gradio[components]"
```

Tip: It is best to install Gradio in a virtual environment. Detailed installation instructions for all common operating systems <a href="https://www.gradio.app/main/guides/installing-gradio-in-a-virtual-environment">are provided here</a>.

## Building Your First App with `gr.App`

`gr.App` is the primary way to build Gradio apps. Register Python functions as queued API endpoints with `@app.api()`, mount your frontend as static files at `/`, and call `app.launch()`.

Create `app.py`:

```python
from fastapi.staticfiles import StaticFiles
import gradio as gr

app = gr.App()

@app.api(name="greet")
def greet(name: str, intensity: int = 1) -> str:
    return "Hello, " + name + "!" * int(intensity)

app.mount("/", StaticFiles(directory="static", html=True))

app.launch()
```

Tip: We shorten the imported name from <code>gradio</code> to <code>gr</code>. This is a widely adopted convention for better readability of code.

Next, create `static/index.html` to call your endpoint from the browser with the [Gradio JavaScript client](https://www.gradio.app/guides/getting-started-with-the-js-client):

```html
<!doctype html>
<html>
  <body>
    <input id="name" value="World" />
    <input id="intensity" type="range" min="1" max="5" value="2" />
    <button id="go">Greet</button>
    <p id="out"></p>
    <script type="module">
      import { Client } from "https://cdn.jsdelivr.net/npm/@gradio/client/dist/index.min.js";

      const client = await Client.connect(location.origin);
      document.getElementById("go").onclick = async () => {
        const result = await client.predict("/greet", {
          name: document.getElementById("name").value,
          intensity: Number(document.getElementById("intensity").value),
        });
        document.getElementById("out").textContent = result.data[0];
      };
    </script>
  </body>
</html>
```

Run your app with `python app.py` and open [http://localhost:7860](http://localhost:7860) in your browser. You get:

- Your custom frontend served at `/` by Gradio's gateway process (so the page stays fast even while models are running)
- A queued Gradio API endpoint at `/gradio_api/call/greet` with automatic SSE streaming for generator functions
- Programmatic access from both the Python client (`gradio_client`) and JavaScript client (`@gradio/client`)
- Full FastAPI compatibility (`@app.get()`, `@app.post()`, routers, dependency injection)
- Optional MCP tool exposure with `@app.mcp.tool()` and `app.launch(mcp_server=True)`

Tip: When developing locally, you can run your Gradio app in <strong>hot reload mode</strong>, which automatically reloads the Gradio app whenever you make changes to the file. To do this, simply type in <code>gradio</code> before the name of the file instead of <code>python</code>: `gradio app.py`. Learn more in the <a href="https://www.gradio.app/guides/developing-faster-with-reload-mode">Hot Reloading Guide</a>.

Read the full [Server mode guide](https://www.gradio.app/guides/server-mode) for custom routes, authentication, streaming, WebRTC, and MCP tools.

## Sharing Your App

Gradio lets you easily share your app without having to worry about hosting on a web server. Simply set `share=True` in `launch()`, and a publicly accessible URL will be created for your app:

```python
import gradio as gr

app = gr.App()

@app.api(name="greet")
def greet(name: str) -> str:
    return f"Hello, {name}!"

app.launch(share=True)  # Share your app with just 1 extra parameter 🚀
```

When you run this code, a public URL will be generated in a matter of seconds, something like:

👉 &nbsp; `https://a23dsf231adb.gradio.live`

Now, anyone around the world can try your Gradio app from their browser or query it via API, while your model and computation continue to run locally on your computer.

To learn more about sharing, read our dedicated guide on [sharing your Gradio application](https://www.gradio.app/guides/sharing-your-app).


## An Overview of Gradio

`gr.App` gives you complete frontend flexibility with Gradio's backend engine. If you prefer to build quick demos entirely in Python using pre-built UI components, install `pip install "gradio[components]"` to unlock Gradio's component-based APIs:

### Quick Demos with `gr.Interface`

`gr.Interface` wraps a Python function with pre-built input and output components (such as `gr.Textbox`, `gr.Image`, and `gr.Audio`) in just a few lines of Python:

$code_hello_world_4

Learn more in our guide on [the Interface class](https://www.gradio.app/guides/the-interface-class).

### Flexible Python Layouts with `gr.Blocks`

`gr.Blocks` offers a Python-only way to compose built-in components with custom layouts and multi-step event flows. Dive deeper in our series on [building with Blocks](https://www.gradio.app/guides/blocks-and-event-listeners).

### Chatbots with `gr.ChatInterface`

`gr.ChatInterface` is a high-level class specifically designed to create Chatbot UIs from a single Python function. See [our dedicated guide on `gr.ChatInterface`](https://www.gradio.app/guides/creating-a-chatbot-fast).

### The Gradio Python & JavaScript Ecosystem

Gradio is an entire ecosystem of Python and JavaScript libraries that let you build machine learning applications, or query them programmatically:

* [Server mode](https://www.gradio.app/guides/server-mode) (`gr.App`, formerly `gr.Server`): build web apps with any frontend powered by Gradio's backend, with queuing, streaming, WebRTC, MCP, ZeroGPU, and Spaces hosting included.
* [Gradio Python Client](https://www.gradio.app/guides/getting-started-with-the-python-client) (`gradio_client`): query any Gradio app programmatically in Python.
* [Gradio JavaScript Client](https://www.gradio.app/guides/getting-started-with-the-js-client) (`@gradio/client`): query any Gradio app programmatically in JavaScript.
* [Hugging Face Spaces](https://huggingface.co/spaces): the most popular place to host Gradio applications — for free!

## What's Next?

Start by exploring the [Server mode guide](https://www.gradio.app/guides/server-mode) to learn everything `gr.App` can do, or explore [the Interface class](https://www.gradio.app/guides/the-interface-class) and [Blocks](https://www.gradio.app/guides/blocks-and-event-listeners) if you want pre-built Python UI components.

Or, if you already know the basics and are looking for something specific, you can search the more [technical API documentation](https://www.gradio.app/docs/).
