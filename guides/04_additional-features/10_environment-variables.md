# Environment Variables

Environment variables in Gradio provide a way to customize your applications and launch settings without changing the codebase. In this guide, we'll explore the key environment variables supported in Gradio and how to set them.

## Key Environment Variables

### 1. `GRADIO_SERVER_PORT`

- **Description**: Specifies the port on which the Gradio app will run.
- **Default**: `7860`
- **Example**:
  ```bash
  export GRADIO_SERVER_PORT=8000
  ```

### 2. `GRADIO_SERVER_NAME`

- **Description**: Defines the host name for the Gradio server. To make Gradio accessible from any IP address, set this to `"0.0.0.0"`
- **Default**: `"127.0.0.1"`
- **Example**:
  ```bash
  export GRADIO_SERVER_NAME="0.0.0.0"
  ```

### 3. `GRADIO_NUM_PORTS`

- **Description**: Defines the number of ports to try when starting the Gradio server.
- **Default**: `100`
- **Example**:
  ```bash
  export GRADIO_NUM_PORTS=200
  ```

### 4. `GRADIO_ANALYTICS_ENABLED`

- **Description**: Whether Gradio should provide
- **Default**: `"True"`
- **Options**: `"True"`, `"False"`
- **Example**:
  ```sh
  export GRADIO_ANALYTICS_ENABLED="True"
  ```

### 5. `GRADIO_DEBUG`

- **Description**: Enables or disables debug mode in Gradio. If debug mode is enabled, the main thread does not terminate allowing error messages to be printed in environments such as Google Colab.
- **Default**: `0`
- **Example**:
  ```sh
  export GRADIO_DEBUG=1
  ```

### 6. `GRADIO_FLAGGING_MODE`

- **Description**: Controls whether users can flag inputs/outputs in the Gradio interface. See [the Guide on flagging](/guides/using-flagging) for more details.
- **Default**: `"manual"`
- **Options**: `"never"`, `"manual"`, `"auto"`
- **Example**:
  ```sh
  export GRADIO_FLAGGING_MODE="never"
  ```

### 7. `GRADIO_TEMP_DIR`

- **Description**: Specifies the directory where temporary files created by Gradio are stored.
- **Default**: System default temporary directory
- **Example**:
  ```sh
  export GRADIO_TEMP_DIR="/path/to/temp"
  ```

### 8. `GRADIO_ROOT_PATH`

- **Description**: Sets the root path for the Gradio application. Useful if running Gradio [behind a reverse proxy](/guides/running-gradio-on-your-web-server-with-nginx).
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_ROOT_PATH="/myapp"
  ```

### 9. `GRADIO_SHARE`

- **Description**: Enables or disables sharing the Gradio app.
- **Default**: `"False"`
- **Options**: `"True"`, `"False"`
- **Example**:
  ```sh
  export GRADIO_SHARE="True"
  ```

### 10. `GRADIO_ALLOWED_PATHS`

- **Description**: Sets a list of complete filepaths or parent directories that gradio is allowed to serve. Must be absolute paths. Warning: if you provide directories, any files in these directories or their subdirectories are accessible to all users of your app. Multiple items can be specified by separating items with commas.
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_ALLOWED_PATHS="/mnt/sda1,/mnt/sda2"
  ```

### 11. `GRADIO_BLOCKED_PATHS`

- **Description**: Sets a list of complete filepaths or parent directories that gradio is not allowed to serve (i.e. users of your app are not allowed to access). Must be absolute paths. Warning: takes precedence over `allowed_paths` and all other directories exposed by Gradio by default. Multiple items can be specified by separating items with commas.
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_BLOCKED_PATHS="/users/x/gradio_app/admin,/users/x/gradio_app/keys"
  ```

### 12. `FORWARDED_ALLOW_IPS`

- **Description**: This is not a Gradio-specific environment variable, but rather one used in server configurations, specifically `uvicorn` which is used by Gradio internally. This environment variable is useful when deploying applications behind a reverse proxy. It defines a list of IP addresses that are trusted to forward traffic to your application. When set, the application will trust the `X-Forwarded-For` header from these IP addresses to determine the original IP address of the user making the request. This means that if you use the `gr.Request` [object's](https://www.gradio.app/docs/gradio/request) `client.host` property, it will correctly get the user's IP address instead of the IP address of the reverse proxy server. Note that only trusted IP addresses (i.e. the IP addresses of your reverse proxy servers) should be added, as any server with these IP addresses can modify the `X-Forwarded-For` header and spoof the client's IP address.
- **Default**: `"127.0.0.1"`
- **Example**:
  ```sh
  export FORWARDED_ALLOW_IPS="127.0.0.1,192.168.1.100"
  ```

### 13. `GRADIO_CACHE_EXAMPLES`

- **Description**: Whether or not to cache examples by default in `gr.Interface()`, `gr.ChatInterface()` or in `gr.Examples()` when no explicit argument is passed for the `cache_examples` parameter. You can set this environment variable to either the string "true" or "false".
- **Default**: `"false"`
- **Example**:
  ```sh
  export GRADIO_CACHE_EXAMPLES="true"
  ```

### 14. `GRADIO_CACHE_MODE`

- **Description**: How to cache examples. Only applies if `cache_examples` is set to `True` either via enviornment variable or by an explicit parameter, AND no no explicit argument is passed for the `cache_mode` parameter in `gr.Interface()`, `gr.ChatInterface()` or in `gr.Examples()`. Can be set to either the strings "lazy" or "eager." If "lazy", examples are cached after their first use for all users of the app. If "eager", all examples are cached at app launch.

- **Default**: `"eager"`
- **Example**:
  ```sh
  export GRADIO_CACHE_MODE="lazy"
  ```

### 15. `GRADIO_EXAMPLES_CACHE`

- **Description**: If you set `cache_examples=True` in `gr.Interface()`, `gr.ChatInterface()` or in `gr.Examples()`, Gradio will run your prediction function and save the results to disk. By default, this is in the `.gradio/cached_examples//` subdirectory within your app's working directory. You can customize the location of cached example files created by Gradio by setting the environment variable `GRADIO_EXAMPLES_CACHE` to an absolute path or a path relative to your working directory.
- **Default**: `".gradio/cached_examples/"`
- **Example**:
  ```sh
  export GRADIO_EXAMPLES_CACHE="custom_cached_examples/"
  ```

### 16. `GRADIO_SSR_MODE`

- **Description**: Controls whether server-side rendering (SSR) is enabled. When enabled, the initial HTML is rendered on the server rather than the client, which can improve initial page load performance and SEO.

- **Default**: Unset or empty, which means SSR is used whenever a Node release with the latest security fixes (22.23.4+, 24.22.1+ or 26.12.1+) is installed, and client-side rendering otherwise. (Apps mounted with `gr.mount_gradio_app` only use SSR when it is explicitly enabled.)
- **Options**: `"True"`, `"False"`
- **Example**:
  ```sh
  export GRADIO_SSR_MODE="True"
  ```

### 17. `GRADIO_NODE_SERVER_NAME`

- **Description**: Defines the host name for the Gradio node server. (Only applies if `ssr_mode` is set to `True`.)
- **Default**: `GRADIO_SERVER_NAME` if it is set, otherwise `"127.0.0.1"`
- **Example**:
  ```sh
  export GRADIO_NODE_SERVER_NAME="0.0.0.0"
  ```

### 18. `GRADIO_NODE_NUM_PORTS`

- **Description**: Defines the number of ports to try when starting the Gradio node server. (Only applies if `ssr_mode` is set to `True`.)
- **Default**: `100`
- **Example**:
  ```sh
  export GRADIO_NODE_NUM_PORTS=200
  ```

### 19. `GRADIO_RESET_EXAMPLES_CACHE`

- **Description**: If set to "True", Gradio will delete and recreate the examples cache directory when the app starts instead of reusing the cached example if they already exist.
- **Default**: `"False"`
- **Options**: `"True"`, `"False"`
- **Example**:
  ```sh
  export GRADIO_RESET_EXAMPLES_CACHE="True"
  ```

### 20. `GRADIO_CHAT_FLAGGING_MODE`

- **Description**: Controls whether users can flag messages in `gr.ChatInterface` applications. Similar to `GRADIO_FLAGGING_MODE` but specifically for chat interfaces.
- **Default**: `"never"`
- **Options**: `"never"`, `"manual"`
- **Example**:
  ```sh
  export GRADIO_CHAT_FLAGGING_MODE="manual"
  ```

### 21. `GRADIO_WATCH_DIRS`

- **Description**: Specifies directories to watch for file changes when running Gradio in development mode. When files in these directories change, the Gradio app will automatically reload. Multiple directories can be specified by separating them with commas. This is primarily used by the `gradio` CLI command for development workflows.
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_WATCH_DIRS="/path/to/src,/path/to/templates"
  ```

### 22. `GRADIO_MCP_SERVER`

- **Description**: Enables the MCP (Model Context Protocol) server functionality in Gradio. When enabled, the Gradio app will be set up as an MCP server and documented functions will be added as MCP tools that can be used by LLMs. This allows LLMs to interact with your Gradio app's functionality through the MCP protocol.
- **Default**: `"False"`
- **Options**: `"True"`, `"False"`
- **Example**:
  ```sh
  export GRADIO_MCP_SERVER="True"
  ```

### 23. `GRADIO_NUM_WORKERS`

- **Description**: Number of multiple workers to launch in the background to offload traffic for file I/O and static assets from the main Gradio server. Only works when SSR mode is set.
- **Default**: not set.
- **Options**: Any positive integer.
- **Example**:
  ```sh
  export GRADIO_NUM_WORKERS=4
  ```

### 24. `GRADIO_HEARTBEAT_INTERVAL`

- **Description**: Sets the interval, in seconds, between heartbeats that keep a client session alive. When a client disconnects, this heartbeat is used to trigger `unload` events and clean up session state. Lowering this value can help detect disconnections faster in environments such as Kubernetes, where the default interval can delay session cleanup.
- **Default**: `15`
- **Example**:
  ```sh
  export GRADIO_HEARTBEAT_INTERVAL=5
  ```

### 25. `GRADIO_QUEUE_SESSION_RESUME_TTL`

- **Description**: Sets how many seconds an active queued job remains available for reconnection after an unexpected connection loss. Set this to `0` to cancel disconnected jobs instead of allowing them to resume. Deliberately closing or navigating away from a page uses a shorter grace period (at most 5 seconds) so a refresh can reconnect without leaving abandoned jobs running. The same grace period applies to every session: a page that reconnects within it, as a refreshed page does, keeps its outputs and state, and `unload` events only run once it has passed.
- **Default**: `3600`
- **Example**:
  ```sh
  export GRADIO_QUEUE_SESSION_RESUME_TTL=60
  ```

### 26. `GRADIO_SECRET_KEY`

- **Description**: The secret used to sign the `gr.State` values that Gradio stores in users' browsers. Set it to the same long random string for every replica of an app, so that any replica can read the state a browser sends, and so that state survives a restart. If it is not set, each process generates its own random key, and a page refreshed after a restart (or that reaches another replica) starts a new session, since its state can't be read. Keep it secret: anyone who has it can forge state values.
- **Default**: A random key per process
- **Example**:
  ```sh
  export GRADIO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
  ```

### 27. `GRADIO_STATE_CACHE_SIZE_MB`

- **Description**: The amount of memory, in megabytes, each server process uses to cache recent `gr.State` values, so that browsers can send a short reference instead of the full value. When a value is not in the cache, the browser sends it in full, so a smaller cache only costs extra requests.
- **Default**: `256`
- **Example**:
  ```sh
  export GRADIO_STATE_CACHE_SIZE_MB=1024
  ```

### 28. `GRADIO_RESUME_SESSIONS`

- **Description**: Whether a page that is refreshed, or reloaded by the browser, picks up where it left off: its outputs and `gr.State` values (saved in the browser) come back and jobs that were still running are reattached. Set it to `False` for the behavior from before Gradio 7, where a refresh starts a new session from the app's initial values. The `resume_sessions` parameter of `launch()` takes precedence over it.
- **Default**: `True`
- **Example**:
  ```sh
  export GRADIO_RESUME_SESSIONS=False
  ```

### 29. `GRADIO_BROWSER_STREAMS`

- **Description**: How the browser receives the messages of queued events. With `per_event`, each event streams on the request that submits it, so it works behind a load balancer without session affinity. With `per_session`, all of a tab's events share one stream, which uses fewer connections. `auto` uses `per_event` when the browser speaks HTTP/2 or later to the app (which needs HTTPS), and `per_session` on HTTP/1.1, where browsers allow only six connections per origin. The Python client and the JavaScript client outside a browser always stream per event.
- **Default**: `auto`
- **Options**: `auto`, `per_event`, `per_session`
- **Example**:
  ```sh
  export GRADIO_BROWSER_STREAMS=per_event
  ```

### 30. `GRADIO_GATEWAY_SANDBOX`

- **Description**: With `executor="process"` (the default), whether the operating system confines the gateway process, which serves HTTP and files, to the app's public directories (the upload and cache folders, static paths, `allowed_paths` and static mounts) and what Gradio needs to run. `auto` turns it on where the system supports it: Linux with Landlock (kernel 5.13 or later) and macOS. Elsewhere (Windows, Linux without Landlock), `auto` falls back to a guard inside Python, an audit hook that refuses the same file operations but that the system does not enforce. `strict` refuses to launch unless the system enforces the sandbox. `system` uses the system's sandbox where there is one and leaves the guard off elsewhere, for apps that would rather not pay the guard's cost on each request (a few percent on small requests; the system's sandbox costs nothing). `python` uses only the guard. `off` turns both off, and also gives the gateway the app's whole environment. The launch message says which of these is in effect. See [File Access](/guides/file-access).
- **Default**: `auto`
- **Options**: `auto`, `off`, `strict`, `system`, `python`
- **Example**:
  ```sh
  export GRADIO_GATEWAY_SANDBOX=off
  ```

### 31. `GRADIO_GATEWAY_ENV`

- **Description**: Extra environment variables to pass to the gateway process, as a comma-separated list of names. The gateway gets only the variables that Gradio, Python and the system read, so that the app's tokens and keys stay in the app's process. Set this when a router or middleware of `gr.App(gateway=...)` reads a variable of its own.
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_GATEWAY_ENV="SESSION_SECRET,ADMIN_EMAIL"
  ```

### 32. `GRADIO_GATEWAY_READ_PATHS` and `GRADIO_GATEWAY_WRITE_PATHS`

- **Description**: Comma-separated files or directories that code in the gateway process (a router or middleware of `gr.App(gateway=...)`) may read, or read and write, when `GRADIO_GATEWAY_SANDBOX` is not `off`. Unlike `allowed_paths`, they are not served to users.
- **Default**: `""`
- **Example**:
  ```sh
  export GRADIO_GATEWAY_READ_PATHS="/app/templates"
  export GRADIO_GATEWAY_WRITE_PATHS="/data/sessions.db"
  ```

## How to Set Environment Variables

To set environment variables in your terminal, use the `export` command followed by the variable name and its value. For example:

```sh
export GRADIO_SERVER_PORT=8000
```

If you're using a `.env` file to manage your environment variables, you can add them like this:

```sh
GRADIO_SERVER_PORT=8000
GRADIO_SERVER_NAME="localhost"
```

Then, use a tool like `dotenv` to load these variables when running your application.
