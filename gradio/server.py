"""Gradio Server mode — a FastAPI-based server with Gradio's API engine."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import fastapi
from gradio_client.documentation import document

from gradio import mcp
from gradio.i18n import I18n
from gradio.routes import App
from gradio.themes import ThemeClass as Theme

if TYPE_CHECKING:
    from gradio.blocks import Blocks
    from gradio.streaming.handlers import StreamHandlerBase
    from gradio.webrtc.options import WebRTCOptions


class _MCPNamespace:
    """Namespace for MCP decorators: server.mcp.tool(), server.mcp.resource(), server.mcp.prompt()."""

    tool = staticmethod(mcp.tool)
    resource = staticmethod(mcp.resource)
    prompt = staticmethod(mcp.prompt)


def _takes_oauth(fn: Any) -> bool:
    """Whether `fn` (a function, a WebRTC handler class or instance, or a
    VideoOptions) takes a gr.OAuthProfile or gr.OAuthToken, as `special_args`
    fills them in."""
    from gradio.helpers import takes_oauth
    from gradio.streaming import ReplyOnPause

    if isinstance(fn, ReplyOnPause):
        # Its start_up fills them in for the function it wraps
        fn = fn.fn
    fn = getattr(fn, "callable", fn)
    # A handler class gets them in its start_up method
    fn = getattr(fn, "start_up", fn)
    return callable(fn) and takes_oauth(fn)


def import_gateway(path: str) -> tuple[fastapi.APIRouter, list]:
    """The router at `path` ("module:router"), and the `middleware` list of its
    module, if it has one."""
    import importlib

    module_name, attribute = path.split(":")
    module = importlib.import_module(module_name)
    router = getattr(module, attribute, None)
    if not isinstance(router, fastapi.APIRouter):
        raise ValueError(
            f"`gateway={path!r}` should name a FastAPI APIRouter, but "
            f"{module_name}.{attribute} is {type(router).__name__}."
        )
    return router, list(getattr(module, "middleware", None) or [])


@document("api", "launch")
class Server(App):
    """
    Server is the Gradio API engine exposed on a FastAPI application (Server mode),
    also available as `gr.App`. It inherits from FastAPI, so all standard FastAPI
    methods (.get(), .post(), .add_middleware(), .include_router(), etc.) work
    directly on this instance.

    New methods added on top of FastAPI:
        queue(): Decorator to register a Gradio API endpoint with queue,
            SSE streaming, and concurrency control. `api()` is the same.
        mcp: Namespace with .tool(), .resource(), and .prompt() decorators
            to tag functions with MCP metadata.
        launch(): Creates an internal Blocks, registers deferred API
            endpoints, and starts the server.

    To serve a frontend, mount its files at "/" with FastAPI's StaticFiles.
    Static files are served by the gateway process, so the page stays fast
    while your functions run. Gradio keeps the paths of its API (/gradio_api,
    /config, /login, /logout and /monitoring).

    Pages served by the app that connect to it with @gradio/client get the
    Gradio launcher: a tab docked in the bottom-right corner that shows the
    page's running events, the code for the last run, and the "api", "gradio",
    "settings" and "runs" items of `footer_links`. The "settings" item adds
    language and session controls. The client shows it; nothing is added
    to the page's HTML. Pass `footer_links=[]` to launch() to turn it off, or
    `Client.connect(url, { launcher: false })` to opt out for that client.

    Example:
        import gradio as gr
        from fastapi.staticfiles import StaticFiles

        app = gr.App()

        @app.queue(name="hello")
        def hello(name: str) -> str:
            return f"Hello {name}"

        app.mount("/", StaticFiles(directory="static", html=True))

        app.launch()
    Demos: server_app
    Guides: server-mode
    """

    def __init__(
        self,
        *,
        debug: bool = False,
        title: str = "FastAPI",
        summary: str | None = None,
        description: str = "",
        version: str = "0.1.0",
        openapi_url: str | None = "/openapi.json",
        openapi_tags: list[dict[str, Any]] | None = None,
        servers: list[dict[str, Any]] | None = None,
        dependencies: Any = None,
        default_response_class: Any = None,
        redirect_slashes: bool = True,
        docs_url: str | None = "/docs",
        redoc_url: str | None = "/redoc",
        middleware: Any = None,
        exception_handlers: Any = None,
        on_startup: Any = None,
        on_shutdown: Any = None,
        lifespan: Any = None,
        terms_of_service: str | None = None,
        contact: dict[str, Any] | None = None,
        license_info: dict[str, Any] | None = None,
        root_path: str = "",
        root_path_in_servers: bool = True,
        responses: dict[int | str, dict[str, Any]] | None = None,
        callbacks: Any = None,
        webhooks: Any = None,
        deprecated: bool | None = None,
        include_in_schema: bool = True,
        generate_unique_id_function: Any = None,
        separate_input_output_schemas: bool = True,
        gateway: str | Sequence[str] | None = None,
        **extra: Any,
    ):
        """
        Parameters:
            debug: Enable debug mode for detailed error tracebacks.
            title: The title of the API, shown in the OpenAPI docs.
            summary: A short summary of the API.
            description: A longer description of the API. Supports Markdown.
            version: The version of the API.
            openapi_url: The URL path for the OpenAPI schema. Set to None to disable.
            openapi_tags: Tags for organizing endpoints in the OpenAPI docs.
            servers: Server URLs for the OpenAPI schema.
            dependencies: Global dependencies applied to all routes.
            default_response_class: The default response class for routes.
            redirect_slashes: Whether to redirect trailing slashes.
            docs_url: The URL path for the Swagger UI docs. Set to None to disable.
            redoc_url: The URL path for the ReDoc docs. Set to None to disable.
            middleware: List of middleware to add to the server.
            exception_handlers: Custom exception handlers.
            on_startup: List of startup event handlers. Prefer lifespan instead.
            on_shutdown: List of shutdown event handlers. Prefer lifespan instead.
            lifespan: An async context manager for startup/shutdown lifecycle.
            terms_of_service: URL to the terms of service.
            contact: Contact information dict for the API.
            license_info: License information dict for the API.
            root_path: A path prefix for the app when behind a proxy.
            root_path_in_servers: Whether to include root_path in the OpenAPI servers field.
            responses: Additional responses for the OpenAPI schema.
            callbacks: OpenAPI callback definitions.
            webhooks: OpenAPI webhook definitions.
            deprecated: Mark all routes as deprecated.
            include_in_schema: Whether to include all routes in the OpenAPI schema.
            generate_unique_id_function: Custom function to generate unique operation IDs.
            separate_input_output_schemas: Whether to generate separate input/output schemas.
            gateway: Routers to serve from the gateway process, by import path ("module:router", or a list of them), such as "web:router" for `router` in web.py. With executor="process", the gateway imports that module, and never this script, so those routes stay responsive while queued functions run; keep models out of it. Middleware the module defines in a `middleware` list wraps every route, Gradio's included. With executor="thread", the routers and middleware are added to this app. Where the gateway's file sandbox is on (Linux and macOS, see GRADIO_GATEWAY_SANDBOX), this code can read only the app's public directories and sees only the environment variables Gradio needs: name others in GRADIO_GATEWAY_ENV, and other paths in GRADIO_GATEWAY_READ_PATHS or GRADIO_GATEWAY_WRITE_PATHS.
        """
        init_kwargs: dict[str, Any] = {
            "debug": debug,
            "title": title,
            "summary": summary,
            "description": description,
            "version": version,
            "openapi_url": openapi_url,
            "openapi_tags": openapi_tags,
            "servers": servers,
            "redirect_slashes": redirect_slashes,
            "docs_url": docs_url,
            "redoc_url": redoc_url,
            "terms_of_service": terms_of_service,
            "contact": contact,
            "license_info": license_info,
            "root_path": root_path,
            "root_path_in_servers": root_path_in_servers,
            "responses": responses,
            "deprecated": deprecated,
            "include_in_schema": include_in_schema,
            "separate_input_output_schemas": separate_input_output_schemas,
            **extra,
        }
        if dependencies is not None:
            init_kwargs["dependencies"] = dependencies
        if default_response_class is not None:
            init_kwargs["default_response_class"] = default_response_class
        if middleware is not None:
            init_kwargs["middleware"] = middleware
        if exception_handlers is not None:
            init_kwargs["exception_handlers"] = exception_handlers
        if on_startup is not None:
            init_kwargs["on_startup"] = on_startup
        if on_shutdown is not None:
            init_kwargs["on_shutdown"] = on_shutdown
        if lifespan is not None:
            init_kwargs["lifespan"] = lifespan
        if callbacks is not None:
            init_kwargs["callbacks"] = callbacks
        if webhooks is not None:
            init_kwargs["webhooks"] = webhooks
        if generate_unique_id_function is not None:
            init_kwargs["generate_unique_id_function"] = generate_unique_id_function
        super().__init__(**init_kwargs)
        # FastAPI's documentation handlers close over this instance.
        self._docs_start = len(extra.get("routes") or [])
        self._docs_routes = self.router.routes[self._docs_start :]
        self._deferred_apis: list[tuple[Callable, dict[str, Any]]] = []
        self.gateway = [gateway] if isinstance(gateway, str) else list(gateway or [])
        for path in self.gateway:
            if path.count(":") != 1:
                raise ValueError(
                    f"`gateway` takes import paths like 'web:router', not {path!r}."
                )
        self._mcp = _MCPNamespace()

    @property
    def mcp(self) -> _MCPNamespace:
        """MCP decorator namespace: server.mcp.tool(), server.mcp.resource(), server.mcp.prompt()."""
        return self._mcp

    def queue(
        self,
        fn: Callable | StreamHandlerBase | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        concurrency_limit: int | None | Literal["default"] = "default",
        concurrency_id: str | None = None,
        queue: bool = True,
        batch: bool = False,
        max_batch_size: int = 4,
        api_visibility: Literal["public", "private", "undocumented"] = "public",
        time_limit: int | None = None,
        stream_every: float | None = None,
        transport: Literal["webrtc"] | WebRTCOptions | None = None,
        on_time_limit: Literal["rejoin", "stop"] = "rejoin",
    ):
        """Decorator to register a function as a Gradio API endpoint.

        Goes through Gradio's queue with concurrency control and SSE streaming.
        `api()` is the same decorator.

        With `transport="webrtc"` (or a `gr.WebRTCOptions`), the endpoint streams
        media over WebRTC: the `gr.VideoFrame` or `gr.AudioChunk` type hint marks
        the media among the function's parameters (sent by the client) and its
        return values (sent back), and the function is called with each frame
        (or chunk of audio). In the browser, call it with `client.submit()` of
        `@gradio/client`, passing a MediaStream for the media parameter. Each
        stream waits its turn in the queue like any call. `on_time_limit` is
        what happens when it reaches `time_limit`: with "rejoin" (default), it
        waits its turn again if others wait, or goes on if nobody does; with
        "stop", it ends. `stream_every` is the shortest interval between calls
        (unset: every frame, up to 30 a second, for a `gr.VideoFrame` function;
        0.5 s of audio per call for a `gr.AudioChunk` one).
        Instead of a function, such an endpoint can take a handler class from
        `gradio.streaming` or an instance of one, such as `ReplyOnPause(fn)`.
        """
        if transport is not None and (batch or not queue):
            raise ValueError(
                "An endpoint with transport= runs in the queue and does not batch."
            )
        if transport is None and on_time_limit != "rejoin":
            raise ValueError(
                "on_time_limit= only applies to an endpoint with transport=."
            )
        if transport is not None and api_visibility != "public":
            raise ValueError(
                "An endpoint with transport= is called by name from the browser, "
                "so it does not support api_visibility."
            )
        kwargs = {
            "api_name": name,
            "api_description": description,
            "concurrency_limit": concurrency_limit,
            "concurrency_id": concurrency_id,
            "queue": queue,
            "batch": batch,
            "max_batch_size": max_batch_size,
            "api_visibility": api_visibility,
            "time_limit": time_limit,
            "stream_every": stream_every,
            "transport": transport,
            "on_time_limit": on_time_limit,
        }

        def wrapper(func):
            from gradio.utils import check_transport

            check_transport(func, transport)
            self._deferred_apis.append((func, kwargs))
            return func

        if fn is not None:
            return wrapper(fn)
        return wrapper

    api = queue

    def launch(
        self,
        inline: bool | None = None,
        inbrowser: bool = False,
        share: bool | None = None,
        debug: bool = False,
        max_threads: int = 40,
        auth: (
            Callable[[str, str], bool] | tuple[str, str] | list[tuple[str, str]] | None
        ) = None,
        auth_message: str | None = None,
        prevent_thread_lock: bool = False,
        show_error: bool = False,
        server_name: str | None = None,
        server_port: int | None = None,
        *,
        height: int = 500,
        width: int | str = "100%",
        favicon_path: str | Path | None = None,
        ssl_keyfile: str | None = None,
        ssl_certfile: str | None = None,
        ssl_keyfile_password: str | None = None,
        ssl_verify: bool = True,
        quiet: bool = False,
        footer_links: list[
            Literal["api", "gradio", "settings", "runs"] | dict[str, str]
        ]
        | None = None,
        run_history: bool | None = None,
        allowed_paths: list[str] | None = None,
        blocked_paths: list[str] | None = None,
        root_path: str | None = None,
        app_kwargs: dict[str, Any] | None = None,
        state_session_capacity: int = 10000,
        share_server_address: str | None = None,
        share_server_protocol: Literal["http", "https"] | None = None,
        share_server_tls_certificate: str | None = None,
        auth_dependency: Callable[[fastapi.Request], str | None | Awaitable[str | None]]
        | None = None,
        max_file_size: str | int | None = None,
        enable_monitoring: bool | None = None,
        strict_cors: bool = True,
        node_server_name: str | None = None,
        node_port: int | None = None,
        ssr_mode: bool | None = None,
        pwa: bool | None = None,
        mcp_server: bool | None = None,
        _frontend: bool = True,
        i18n: I18n | None = None,
        theme: Theme | str | None = None,
        css: str | None = None,
        css_paths: str | Path | Sequence[str | Path] | None = None,
        js: str | None = None,
        head: str | None = None,
        head_paths: str | Path | Sequence[str | Path] | None = None,
        num_workers: int | None = None,
        resume_sessions: bool | None = None,
        executor: Literal["thread", "process"] | None = None,
        replicas: int | Literal["auto"] | None = None,
    ) -> tuple[App, str, str]:
        """Launch the Gradio API server (Server mode).

        Parameters match ``Blocks.launch()``; see that method for full descriptions.

        Returns:
            Tuple of (fastapi_app, local_url, share_url).
        """
        from gradio.blocks import Blocks

        self._check_static_mounts()
        if Blocks._resolve_executor(executor) == "process":
            self._check_process_executor()
        elif self.gateway and not getattr(self, "_gateway_added", False):
            for router, middleware in map(import_gateway, self.gateway):
                self.include_router(router)
                self.user_middleware[0:0] = middleware
            self._gateway_added = True

        blocks = self._build_blocks()
        self.blocks = blocks

        os.environ["GRADIO_SERVER_MODE_ENABLED"] = "1"

        return blocks.launch(
            _app=self,
            inline=inline,
            inbrowser=inbrowser,
            share=share,
            debug=debug,
            max_threads=max_threads,
            auth=auth,
            auth_message=auth_message,
            prevent_thread_lock=prevent_thread_lock,
            show_error=show_error,
            server_name=server_name,
            server_port=server_port,
            height=height,
            width=width,
            favicon_path=favicon_path,
            ssl_keyfile=ssl_keyfile,
            ssl_certfile=ssl_certfile,
            ssl_keyfile_password=ssl_keyfile_password,
            ssl_verify=ssl_verify,
            quiet=quiet,
            footer_links=footer_links,
            run_history=run_history,
            allowed_paths=allowed_paths,
            blocked_paths=blocked_paths,
            root_path=root_path,
            app_kwargs=app_kwargs,
            state_session_capacity=state_session_capacity,
            share_server_address=share_server_address,
            share_server_protocol=share_server_protocol,
            share_server_tls_certificate=share_server_tls_certificate,
            auth_dependency=auth_dependency,
            max_file_size=max_file_size,
            enable_monitoring=enable_monitoring,
            strict_cors=strict_cors,
            node_server_name=node_server_name,
            node_port=node_port,
            ssr_mode=ssr_mode,
            pwa=pwa,
            mcp_server=mcp_server,
            _frontend=_frontend,
            i18n=i18n,
            theme=theme,
            css=css,
            css_paths=css_paths,
            js=js,
            head=head,
            head_paths=head_paths,
            num_workers=num_workers,
            resume_sessions=resume_sessions,
            executor=executor,
            replicas=replicas,
        )

    def _build_blocks(self) -> Blocks:
        from gradio.blocks import Blocks
        from gradio.events import api as gr_api

        with Blocks(mode="server") as blocks:
            for fn, api_kwargs in self._deferred_apis:
                kwargs = dict(api_kwargs)
                transport = kwargs.pop("transport", None)
                on_time_limit = kwargs.pop("on_time_limit", "rejoin")
                if transport is None:
                    if kwargs["stream_every"] is None:
                        kwargs["stream_every"] = 0.5
                    gr_api(fn=fn, **kwargs)
                    continue
                from gradio.webrtc import require_webrtc

                require_webrtc()
                from gradio.webrtc.transport import api_stream

                api_stream(
                    fn,
                    transport=transport,
                    api_name=kwargs["api_name"],
                    api_description=kwargs["api_description"],
                    time_limit=kwargs["time_limit"],
                    on_time_limit=on_time_limit,
                    stream_every=kwargs["stream_every"],
                    concurrency_limit=kwargs["concurrency_limit"],
                    concurrency_id=kwargs["concurrency_id"],
                )
        if any(map(_takes_oauth, self._oauth_candidates())):
            blocks._expects_oauth = True
        return blocks

    def _oauth_candidates(self) -> list[Any]:
        """The functions of `api(transport=...)` endpoints (and their TURN
        configuration functions), whose OAuth hints add the login routes: a page
        streams to them with the visitor's session. A plain `api()` hint does
        not: its callers pass their own token, so such an app must be able to
        start without `gradio[oauth]`, `hf_oauth`, or an HF login."""
        candidates: list[Any] = []
        for fn, api_kwargs in self._deferred_apis:
            transport = api_kwargs.get("transport")
            if transport is None:
                continue
            from gradio.webrtc.options import WebRTCOptions

            candidates.append(fn)
            if isinstance(transport, WebRTCOptions):
                candidates.append(transport.rtc_configuration)
        return candidates

    def _check_static_mounts(self) -> None:
        """Lets `app.mount("/", StaticFiles(...))` serve the app's frontend
        without taking the paths of Gradio's API, and raises an error for
        static files that would be served at those paths, and for any other
        app mounted at "/", which would take every path."""
        from starlette.routing import Mount
        from starlette.staticfiles import StaticFiles

        from gradio.route_utils import RESERVED_PATHS, RootStaticMount

        for i, route in enumerate(self.router.routes):
            if not isinstance(route, Mount):
                continue
            if not isinstance(route.app, StaticFiles):
                if not route.path:
                    raise ValueError(
                        "An app mounted at '/' receives every request, so Gradio's "
                        "own routes would not be reachable. Mount it at another "
                        "path, such as '/app'. Only static files "
                        "(fastapi.staticfiles.StaticFiles) can be mounted at '/'."
                    )
                continue
            if route.path.lstrip("/").split("/")[0] in RESERVED_PATHS:
                raise ValueError(
                    f"Static files can't be mounted at {route.path!r}, because "
                    f"Gradio serves its own routes there. Mount them at another path."
                )
            if route.path:
                continue
            taken = [
                name
                for name in RESERVED_PATHS
                if any(
                    (Path(directory) / name).exists()
                    for directory in route.app.all_directories
                )
            ]
            if taken:
                raise ValueError(
                    f"The static files mounted at '/' include {', '.join(map(repr, taken))}, "
                    f"but Gradio serves its own routes at those paths "
                    f"({', '.join('/' + name for name in RESERVED_PATHS)}). Rename "
                    f"them, or mount the folder at another path."
                )
            if not isinstance(route, RootStaticMount):
                self.router.routes[i] = RootStaticMount(
                    "", app=route.app, name=route.name
                )

    def _check_process_executor(self) -> None:
        """With executor="process" the gateway serves Gradio's routes, so
        middleware added to this app would not wrap them, as it does with
        threads. The gateway runs the middleware of `gateway` modules."""
        if self.user_middleware:
            raise ValueError(
                "With executor='process', a gr.App's middleware has to run in the "
                "gateway process, which serves Gradio's routes. Define it in a "
                "`middleware` list in a module passed as gr.App(gateway=...) "
                "instead of calling add_middleware(), or use executor='thread'."
            )
