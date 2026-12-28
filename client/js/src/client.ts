import type {
	ApiData,
	ApiInfo,
	ClientOptions,
	Config,
	DuplicateOptions,
	EndpointInfo,
	JsApiData,
	PredictReturn,
	SpaceStatus,
	Status,
	UploadResponse,
	client_return,
	SubmitIterable,
	GradioEvent
} from "./types";
import { mount_launcher } from "./utils/launcher";
import { view_api } from "./utils/view_api";
import { upload_files } from "./utils/upload_files";
import { upload, FileData } from "./upload";
import { handle_blob } from "./utils/handle_blob";
import { post_data } from "./utils/post_data";
import { predict } from "./utils/predict";
import { duplicate } from "./utils/duplicate";
import { submit } from "./utils/submit";
import {
	forget_session,
	session_user,
	get_resumable_events,
	get_resumable_session_hash,
	has_session,
	has_shown_page,
	page_shown,
	set_session_in_use,
	track_session,
	type ResumableJob
} from "./utils/session";
import { RE_SPACE_NAME, process_endpoint } from "./helpers/api_info";
import {
	map_names_to_ids,
	normalise_token_option,
	resolve_cookies,
	resolve_config,
	get_jwt,
	parse_and_set_cookies
} from "./helpers/init_helpers";
import { check_and_wake_space, check_space_status } from "./helpers/spaces";
import {
	get_zerogpu_headers,
	initialize_zerogpu_handshake,
	with_timeout,
	ZEROGPU_HEADERS_TIMEOUT_MS
} from "./helpers/zerogpu";
import { initialize_console_forwarding_for_app } from "./helpers/console_forward";
import { open_stream, readable_stream, close_stream } from "./utils/stream";
import { clear_run_history, load_run_history } from "./utils/run_history";
import { SessionStore } from "./utils/session_store";
import { sign_config_file_urls, sign_file_urls } from "./helpers/data";
import {
	API_INFO_ERROR_MSG,
	APP_ID_URL,
	CLOSE_URL,
	CONFIG_ERROR_MSG,
	HEARTBEAT_URL,
	COMPONENT_SERVER_URL
} from "./constants";
declare const BROWSER_BUILD: boolean;

export class Client {
	app_reference: string;
	options: ClientOptions;
	deep_link: string | null = null;
	page: string | null = null;

	config: Config | undefined;
	/** Whether this page shows the Gradio launcher, the tab in the
	 * bottom-right corner that takes the place of the footer. */
	launcher: ReturnType<typeof mount_launcher> = null;
	get has_launcher(): boolean {
		return this.launcher !== null;
	}
	api_prefix = "";
	api_info: ApiInfo<JsApiData> | undefined;
	api_map: Record<string, number> = {};
	session_hash: string = Math.random().toString(36).substring(2);
	jwt: string | false = false;
	last_status: Record<string, Status["stage"]> = {};
	/** The `gr.State` values the server keeps in this client. */
	session_store: SessionStore = new SessionStore();

	private cookies: string | null = null;
	// Whether this tab resumed a session it had shown this page in, and so the
	// outputs and state it saved carry over rather than starting afresh.
	session_restored = false;
	// The `gr.render` blocks whose saved values have been put back after a reload
	restored_renders: Set<number> = new Set();

	// streaming
	stream_status = { open: false };
	closed = false;
	pending_stream_messages: Record<string, any[]> = {};
	pending_diff_streams: Record<string, any[][]> = {};
	event_callbacks: Record<string, (data?: unknown) => Promise<void>> = {};
	unclosed_events: Set<string> = new Set();
	// Acknowledged events, whose late messages (e.g. a stopped stream's completion) are dropped
	acknowledged_events: Set<string> = new Set();
	events_to_resume: Set<string> = new Set();
	stream_reconnect_attempts = 0;
	stream_reconnect_timer: ReturnType<typeof setTimeout> | null = null;
	heartbeat_event: EventSource | null = null;
	heartbeat_controller: AbortController | null = null;
	heartbeat_attempts = 0;
	heartbeat_retry_timer: ReturnType<typeof setTimeout> | null = null;
	// Outside a browser (e.g. Node, or SSR) a client is often connected only to
	// read its config, so the heartbeat waits for the first submit.
	heartbeat_wanted =
		typeof window !== "undefined" && typeof document !== "undefined";
	abort_controller: AbortController | null = null;
	stream_instance: EventSource | null = null;
	own_stream_controllers: Set<AbortController> = new Set();
	own_stream_handovers: Set<(since?: number) => void> = new Set();
	private wake_timer: ReturnType<typeof setInterval> | null = null;
	shared_stream_activity = 0;
	private heartbeat_activity = 0;
	received_generations = new Map<string, number>();
	private lifecycle_cleanups: (() => void)[] = [];
	current_payload: any;

	get_url_config(url: string | null = null): Config {
		if (!this.config) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		if (url === null) {
			url = window.location.href;
		}
		const stripSlashes = (str: string): string => str.replace(/^\/+|\/+$/g, "");
		let root_path = stripSlashes(new URL(this.config.root).pathname);
		let url_path = stripSlashes(new URL(url).pathname);
		let page: string;
		if (!url_path.startsWith(root_path)) {
			page = "";
		} else {
			page = stripSlashes(url_path.substring(root_path.length));
		}
		return this.get_page_config(page);
	}
	get_page_config(page: string): Config {
		if (!this.config) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		let config = this.config;
		if (!(page in config.page)) {
			page = "";
		}
		return {
			...config,
			current_page: page,
			layout: config.page[page].layout,
			components: config.components.filter((c) =>
				config.page[page].components.includes(c.id)
			),
			dependencies: this.config.dependencies.filter((d) =>
				config.page[page].dependencies.includes(d.id)
			)
		};
	}

	fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
		const headers = new Headers(init?.headers || {});
		if (this && this.cookies) {
			headers.append("Cookie", this.cookies);
		}
		if (this && this.options.headers) {
			let additional_headers = new Headers(this.options.headers);

			additional_headers.forEach((value, name) => {
				headers.append(name, value);
			});
		}

		return fetch(input, { ...init, headers });
	}

	stream(
		url: URL,
		abort_controller?: AbortController,
		on_close?: (error?: unknown) => void
	): EventSource {
		const headers = new Headers();
		if (this && this.cookies) {
			headers.append("Cookie", this.cookies);
		}
		if (this && this.options.headers) {
			let additional_headers = new Headers(this.options.headers);

			additional_headers.forEach((value, name) => {
				headers.append(name, value);
			});
		}
		if (this && this.options.token) {
			headers.append("Authorization", `Bearer ${this.options.token}`);
		}

		// A stream with its own controller (the heartbeat) is not the client's
		// main stream, so it leaves abort_controller and stream_instance alone.
		const own_controller = !!abort_controller;
		if (!abort_controller) {
			abort_controller = new AbortController();
			this.abort_controller = abort_controller;
		}

		const instance = readable_stream(
			url.toString(),
			{
				credentials: this.options.credentials ?? "same-origin",
				headers: headers,
				signal: abort_controller.signal
			},
			on_close
		);
		if (!own_controller) {
			this.stream_instance = instance;
		}

		return instance;
	}

	view_api: () => Promise<ApiInfo<JsApiData>>;
	upload_files: (
		root_url: string,
		files: (Blob | File)[],
		upload_id?: string
	) => Promise<UploadResponse>;
	upload: (
		file_data: FileData[],
		root_url: string,
		upload_id?: string,
		max_file_size?: number
	) => Promise<(FileData | null)[] | null>;
	handle_blob: (
		endpoint: string,
		data: unknown[],
		endpoint_info: EndpointInfo<ApiData | JsApiData>
	) => Promise<unknown[]>;
	post_data: (
		url: string,
		body: unknown,
		additional_headers?: any,
		keepalive?: boolean,
		signal?: AbortSignal
	) => Promise<unknown[]>;
	submit: (
		endpoint: string | number,
		data: unknown[] | Record<string, unknown> | undefined,
		event_data?: unknown,
		trigger_id?: number | null,
		all_events?: boolean,
		additional_headers?: Record<string, string>
	) => SubmitIterable<GradioEvent>;
	resume_jobs: (jobs?: ResumableJob[]) => SubmitIterable<GradioEvent>[];
	predict: <T = unknown>(
		endpoint: string | number,
		data: unknown[] | Record<string, unknown> | undefined,
		event_data?: unknown
	) => Promise<PredictReturn<T>>;
	open_stream: () => Promise<void>;
	private resolve_config: (
		endpoint: string,
		strip_current_page?: boolean
	) => Promise<Config | undefined>;
	private resolve_cookies: () => Promise<void>;
	constructor(
		app_reference: string,
		options: ClientOptions = { events: ["data"] }
	) {
		this.app_reference = app_reference;
		this.deep_link = options.query_params?.deep_link || null;
		this.page = options.query_params?.page ?? null;
		if (!options.events) {
			options.events = ["data"];
		}
		normalise_token_option(options);

		this.options = options;
		this.current_payload = {};

		if (options.cookies) {
			this.cookies = options.cookies;
		}

		this.view_api = view_api.bind(this);
		this.upload_files = upload_files.bind(this);
		this.handle_blob = handle_blob.bind(this);
		this.post_data = post_data.bind(this);
		this.submit = submit.bind(this);
		this.resume_jobs = (jobs = this.get_resumable_events()) => {
			this.options.resume_sessions = true;
			return jobs.map(({ fn_index, event_id }) =>
				submit.call(
					this,
					fn_index,
					{},
					undefined,
					undefined,
					undefined,
					undefined,
					event_id
				)
			);
		};
		this.predict = predict.bind(this) as typeof this.predict;
		this.open_stream = open_stream.bind(this);
		this.resolve_config = resolve_config.bind(this);
		this.resolve_cookies = resolve_cookies.bind(this);
		this.upload = upload.bind(this);
		this.fetch = this.fetch.bind(this);
		this.handle_space_success = this.handle_space_success.bind(this);
		this.stream = this.stream.bind(this);
	}

	private async init(): Promise<void> {
		initialize_zerogpu_handshake();
		initialize_console_forwarding_for_app(this.app_reference);

		if (this.options.auth) {
			await this.resolve_cookies();
		}

		const resolved = (await this._resolve_config()) as
			| { config: Config }
			| undefined;
		if (resolved?.config) {
			const config = resolved.config;
			const launcher = mount_launcher(config, this.options.launcher, () =>
				this.clear_session()
			);
			this.launcher = launcher;
			launcher?.then((ui) => {
				if (!ui && this.launcher === launcher) this.launcher = null;
			});
			if (config.resume_sessions === false && this.options.resume_sessions) {
				// The app turned resuming off (`launch(resume_sessions=False)`), so
				// every page load starts a new session, as before Gradio 7
				this.options.resume_sessions = false;
				forget_session();
			}
			const resumable =
				this.options.resume_sessions && typeof sessionStorage !== "undefined"
					? await this.resume_session(config)
					: false;
			await Promise.all([
				// Without resuming nothing needs to outlive the page, so the
				// session's state is only held in memory
				this.options.resume_sessions
					? this.session_store.attach(
							config.root,
							config.app_key,
							this.session_hash,
							session_user(config)
						)
					: Promise.resolve(),
				// So that the first submission knows where its run is recorded
				load_run_history(config)
			]);
			// Put back what the session's components were showing, so the page
			// comes back as it was rather than from the app's initial values.
			// The page's load events are skipped as well, unless the server no
			// longer has the session (it restarted, or this is another replica):
			// then what they set up on the server is gone, so they run again.
			if (resumable && this.session_store.found) {
				const status = await this.session_status(config);
				if (!status.known && !status.state_persists) {
					// The server restarted (or this is another replica) without a
					// shared GRADIO_SECRET_KEY, so it can read neither the session
					// nor its gr.State: start a new session rather than show values
					// that the next event would silently reset.
					await this.session_store.forget();
					this.session_hash = Math.random().toString(36).substring(2);
					track_session(config, this.session_hash);
					await this.session_store.attach(
						config.root,
						config.app_key,
						this.session_hash,
						session_user(config)
					);
				} else {
					this.session_store.restore_into(config.components);
					this.session_restored = status.known;
				}
			}
			await this._resolve_heartbeat(config);
			this.attach_lifecycle_listeners();
		}

		try {
			this.api_info = await this.view_api();
		} catch (e) {
			// A failure to fetch API info should not prevent the client from
			// connecting: otherwise the SSR server renders a spurious login
			// page whenever the /info endpoint is unreachable.
			console.error((e as Error).message);
		}
		this.api_map = map_names_to_ids(this.config?.dependencies || []);
	}

	/**
	 * Whether the server still has this session, and whether it can read
	 * gr.State that another process sealed (it shares GRADIO_SECRET_KEY).
	 */
	private async session_status(
		config: Config
	): Promise<{ known: boolean; state_persists: boolean }> {
		try {
			const url = new URL(
				`${config.root}${config.api_prefix ?? ""}/session_status`
			);
			url.searchParams.set("session_hash", this.session_hash);
			const response = await this.fetch(url, {
				headers: this.options.token
					? { Authorization: `Bearer ${this.options.token}` }
					: {},
				credentials: this.options.credentials ?? "same-origin"
			});
			if (!response.ok) return { known: false, state_persists: true };
			const status = (await response.json()) as {
				known?: boolean;
				state_persists?: boolean;
			};
			return {
				known: Boolean(status.known),
				// Servers that do not say keep what the browser saved
				state_persists: status.state_persists !== false
			};
		} catch {
			return { known: false, state_persists: true };
		}
	}

	/**
	 * Carry on with the session this tab was using before it was reloaded.
	 * Returns whether this tab has shown this page in that session before, so
	 * that what the session saved for it can be restored.
	 */
	private async resume_session(config: Config): Promise<boolean> {
		await page_shown();
		const session_hash = this.options.session_hash
			? null
			: get_resumable_session_hash();
		let resumable = false;
		if (session_hash && has_session(config, session_hash)) {
			this.session_hash = session_hash;
			// A page shown for the first time in the session still loads.
			resumable = has_shown_page(config, session_hash);
		}
		track_session(config, this.session_hash);
		return resumable;
	}

	/**
	 * Keeps the session and active event streams alive across mobile app
	 * switches, screen locks, bfcache restores, and WiFi/cellular handoffs.
	 */
	private attach_lifecycle_listeners(): void {
		if (this.lifecycle_cleanups.length > 0) return;

		if (typeof document !== "undefined") {
			const on_visibility_change = (): void => {
				if (document.visibilityState === "hidden") {
					if (this.wake_timer) clearInterval(this.wake_timer);
					this.wake_timer = null;
					if (this.options.resume_sessions) {
						set_session_in_use(false);
						void this.session_store.flush();
					}
					return;
				}
				if (this.options.resume_sessions) {
					set_session_in_use(true);
				}
				this.recover_connections();
				// A buffered heartbeat can arrive just after wake even on a dead
				// connection. Keep checking for activity while the page is visible.
				const interval = 2 * (this.config?.heartbeat_interval ?? 15) * 1000;
				if (this.wake_timer) clearInterval(this.wake_timer);
				this.wake_timer = setInterval(() => {
					this.recover_connections(true, Date.now() - interval);
				}, interval);
			};
			document.addEventListener("visibilitychange", on_visibility_change);
			this.lifecycle_cleanups.push(() =>
				document.removeEventListener("visibilitychange", on_visibility_change)
			);
		}

		if (typeof window !== "undefined") {
			const on_pageshow = (event: PageTransitionEvent): void => {
				if (!event.persisted) return;
				if (this.options.resume_sessions) {
					set_session_in_use(true);
				}
				this.recover_connections(true);
			};
			const on_online = (): void => {
				this.recover_connections(true);
			};
			window.addEventListener("pageshow", on_pageshow);
			window.addEventListener("online", on_online);
			this.lifecycle_cleanups.push(() => {
				window.removeEventListener("pageshow", on_pageshow);
				window.removeEventListener("online", on_online);
			});
		}
	}

	/**
	 * Immediately reconnects any backing-off heartbeat or SSE stream, and when
	 * `force_reopen` is true (e.g. after returning from background/sleep or
	 * coming back online), reattaches active streams so half-open mobile sockets
	 * deliver progress or completed outputs right away.
	 */
	recover_connections(force_reopen = false, inactive_since?: number): void {
		if (this.closed || !this.config) return;

		if (this.heartbeat_wanted) {
			if (this.heartbeat_retry_timer && inactive_since === undefined) {
				clearTimeout(this.heartbeat_retry_timer);
				this.heartbeat_retry_timer = null;
			}
			if (
				force_reopen &&
				(inactive_since === undefined ||
					this.heartbeat_activity < inactive_since) &&
				this.heartbeat_event
			) {
				this.heartbeat_controller?.abort();
				this.heartbeat_controller = null;
				this.heartbeat_event = null;
			}
			if (!this.heartbeat_event && !this.heartbeat_retry_timer) {
				this.heartbeat_attempts = 0;
				this.open_heartbeat();
			}
		}

		if (!this.options.resume_sessions) return;
		if ((this.config.queue_resume_ttl ?? 1) <= 0) force_reopen = false;

		if (force_reopen && this.own_stream_handovers.size > 0) {
			const handovers = [...this.own_stream_handovers];
			handovers.forEach((handover) => handover(inactive_since));
		}

		const has_active_events =
			this.unclosed_events.size > 0 ||
			Object.keys(this.event_callbacks).length > 0;
		if (!has_active_events) return;

		if (this.stream_reconnect_timer) {
			if (inactive_since !== undefined) return;
			clearTimeout(this.stream_reconnect_timer);
			this.stream_reconnect_timer = null;
			this.stream_reconnect_attempts = 0;
			void this.open_stream();
		} else if (
			force_reopen &&
			this.stream_status.open &&
			(inactive_since === undefined ||
				this.shared_stream_activity < inactive_since)
		) {
			close_stream(this.stream_status, this.abort_controller);
			this.unclosed_events.forEach((event_id) => {
				this.events_to_resume.add(event_id);
			});
			this.stream_reconnect_attempts = 0;
			void this.open_stream();
		} else if (!this.stream_status.open) {
			this.stream_reconnect_attempts = 0;
			void this.open_stream();
		}
	}

	async _resolve_heartbeat(_config: Config): Promise<void> {
		this.config = _config;
		this.api_prefix = _config.api_prefix || "";
		// covers apps referenced by space id whose url is only known now
		initialize_console_forwarding_for_app(_config.root, _config.version);

		if (_config.space_id && this.options.token) {
			this.jwt = await get_jwt(
				_config.space_id,
				this.options.token,
				this.cookies
			);
		}

		sign_config_file_urls(this.config, this.jwt);

		if (this.heartbeat_wanted) {
			this.open_heartbeat();
		}
	}

	open_heartbeat(): void {
		this.heartbeat_wanted = true;
		if (
			!this.config?.connect_heartbeat ||
			this.heartbeat_event ||
			this.heartbeat_retry_timer ||
			this.closed
		) {
			return;
		}
		const heartbeat_url = new URL(
			`${this.config.root}${this.api_prefix}/${HEARTBEAT_URL}/${this.session_hash}`
		);

		if (this.jwt) {
			heartbeat_url.searchParams.set("__sign", this.jwt);
		}

		// Its own controller, so that close() still reaches it after other
		// streams have been opened. The response is not parsed. Ref: https://github.com/gradio-app/gradio/pull/7974#discussion_r1557717540
		const controller = new AbortController();
		const opened_at = Date.now();
		this.heartbeat_activity = opened_at;
		this.heartbeat_controller = controller;
		this.heartbeat_event = this.stream(heartbeat_url, controller, (error) =>
			this.heartbeat_closed(controller, opened_at, error)
		);
		this.heartbeat_event.onmessage = () => {
			this.heartbeat_activity = Date.now();
		};
	}

	// Backoff as in the Python client's heartbeat (#13928), but the first
	// retries stay under the server's 5 s grace period, after which it unloads.
	heartbeat_closed(
		controller: AbortController,
		opened_at: number,
		error: unknown
	): void {
		if (
			this.closed ||
			controller.signal.aborted ||
			controller !== this.heartbeat_controller
		) {
			return;
		}
		// A 4xx (e.g. an app without the heartbeat route) won't change on retry.
		if (
			error instanceof Response &&
			error.status >= 400 &&
			error.status < 500 &&
			error.status !== 429
		) {
			return;
		}
		this.heartbeat_event = null;
		this.heartbeat_controller = null;
		// Back off on streams that end right away (e.g. cut by a proxy).
		if (Date.now() - opened_at >= 5_000) {
			this.heartbeat_attempts = 0;
		}
		const delay = Math.min(
			1000 * 2 ** Math.max(0, this.heartbeat_attempts - 2),
			60_000
		);
		this.heartbeat_attempts += 1;
		this.heartbeat_retry_timer = setTimeout(() => {
			this.heartbeat_retry_timer = null;
			this.open_heartbeat();
		}, delay);
		// In Node, let a script that never calls close() exit while it waits.
		(this.heartbeat_retry_timer as { unref?: () => void }).unref?.();
	}

	static async connect(
		app_reference: string,
		options: ClientOptions = {
			events: ["data"]
		}
	): Promise<Client> {
		const client = new this(app_reference, options); // this refers to the class itself, not the instance
		if (options.session_hash) {
			client.session_hash = options.session_hash;
		}
		await client.init();
		return client;
	}

	get_resumable_events(): ResumableJob[] {
		if (!this.options.resume_sessions || !this.config) return [];
		return get_resumable_events(this.config, this.session_hash);
	}

	async reconnect(): Promise<"connected" | "broken" | "changed"> {
		const app_id_url = new URL(
			`${this.config!.root}${this.api_prefix}/${APP_ID_URL}`
		);
		let app_id: string;
		try {
			const response = await this.fetch(app_id_url);
			if (!response.ok) {
				throw new Error();
			}
			app_id = ((await response.json()) as any).app_id;
		} catch (e) {
			return "broken";
		}
		if (app_id !== this.config!.app_id) {
			return "changed";
		}
		return "connected";
	}

	/**
	 * Clears this tab's session: the outputs and `gr.State` it saved in the
	 * browser, and the pointer that a reload would resume. The page should be
	 * reloaded afterwards, which then starts a new session from the app's
	 * initial values. The server lets the old session go as it does for a
	 * closed tab.
	 */
	async clear_session(): Promise<void> {
		await this.session_store.forget();
		forget_session();
	}

	close(): void {
		if (
			!this.closed &&
			this.options.resume_sessions &&
			this.config &&
			typeof window !== "undefined"
		) {
			const headers: Record<string, string> = {
				"Content-Type": "application/json"
			};
			if (this.options.token) {
				headers.Authorization = `Bearer ${this.options.token}`;
			}
			void this.fetch(`${this.config.root}${this.api_prefix}/${CLOSE_URL}`, {
				method: "POST",
				headers,
				body: JSON.stringify({ session_hash: this.session_hash }),
				credentials: this.options.credentials ?? "same-origin",
				keepalive: true
			}).catch(() => {});
			set_session_in_use(false);
			void this.session_store.flush();
		}
		this.closed = true;
		this.lifecycle_cleanups.forEach((cleanup) => cleanup());
		this.lifecycle_cleanups = [];
		this.own_stream_handovers.clear();
		if (this.wake_timer) clearInterval(this.wake_timer);
		this.received_generations.clear();
		if (this.stream_reconnect_timer) {
			clearTimeout(this.stream_reconnect_timer);
			this.stream_reconnect_timer = null;
		}
		close_stream(this.stream_status, this.abort_controller);
		this.own_stream_controllers.forEach((controller) => controller.abort());
		this.own_stream_controllers.clear();
		if (this.heartbeat_retry_timer) {
			clearTimeout(this.heartbeat_retry_timer);
			this.heartbeat_retry_timer = null;
		}
		this.heartbeat_controller?.abort();
		this.heartbeat_controller = null;
		this.heartbeat_event = null;
	}

	/**
	 * Re-fetch the app config without closing the SSE stream.
	 * Used by hot-reload so in-flight generators keep delivering updates.
	 */
	async refresh(): Promise<Config> {
		if (!this.config) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		// config.root is already the app root. resolve_config normally strips the
		// current page from its endpoint, which would strip one path segment too
		// many when refreshing from a subpage.
		const config = await this.resolve_config(this.config.root, false);
		if (!config) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		this.config = config;
		this.api_prefix = config.api_prefix || "";
		this.api_map = map_names_to_ids(config.dependencies || []);
		sign_config_file_urls(this.config, this.jwt);
		try {
			this.api_info = await this.view_api();
		} catch (e) {
			console.error(API_INFO_ERROR_MSG + (e as Error).message);
		}
		return this.get_url_config();
	}

	set_current_payload(payload: any): void {
		this.current_payload = payload;
	}

	static async duplicate(
		app_reference: string,
		options: DuplicateOptions = {
			events: ["data"]
		}
	): Promise<Client> {
		return duplicate(app_reference, options);
	}

	private async _resolve_config(): Promise<any> {
		const { http_protocol, host, space_id } = await process_endpoint(
			this.app_reference,
			this.options.token
		);

		const { status_callback } = this.options;

		if (space_id && status_callback) {
			await check_and_wake_space(space_id, status_callback);
		}

		let config: Config | undefined;

		try {
			// Create base URL
			let configUrl = `${http_protocol}//${host}`;
			config = await this.resolve_config(configUrl);

			if (!config) {
				throw new Error(CONFIG_ERROR_MSG);
			}

			return this.config_success(config);
		} catch (e: any) {
			if (space_id && status_callback) {
				check_space_status(
					space_id,
					RE_SPACE_NAME.test(space_id) ? "space_name" : "subdomain",
					this.handle_space_success
				);
			} else {
				if (status_callback)
					status_callback({
						status: "error",
						message: "Could not load this space.",
						load_status: "error",
						detail: "NOT_FOUND"
					});
				throw e instanceof Error ? e : new Error(String(e));
			}
		}
	}

	private async config_success(
		_config: Config
	): Promise<Config | client_return> {
		this.config = _config;
		this.api_prefix = _config.api_prefix || "";

		// Opting out also purges, so an app that turns the feature off does not
		// leave behind what it stored while it was on.
		if (_config.run_history === false) {
			clear_run_history(_config);
		}

		if (this.config.auth_required) {
			return this.prepare_return_obj();
		}

		try {
			this.api_info = await this.view_api();
		} catch (e) {
			console.error(API_INFO_ERROR_MSG + (e as Error).message);
		}

		return this.prepare_return_obj();
	}

	async handle_space_success(status: SpaceStatus): Promise<Config | void> {
		if (!this) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		const { status_callback } = this.options;
		if (status_callback) status_callback(status);
		if (status.status === "running") {
			try {
				this.config = await this._resolve_config();
				this.api_prefix = this?.config?.api_prefix || "";

				if (!this.config) {
					throw new Error(CONFIG_ERROR_MSG);
				}

				const _config = await this.config_success(this.config);

				return _config as Config;
			} catch (e) {
				if (status_callback) {
					status_callback({
						status: "error",
						message: "Could not load this space.",
						load_status: "error",
						detail: "NOT_FOUND"
					});
				}
				throw e;
			}
		}
	}

	public async component_server(
		component_id: number,
		fn_name: string,
		data: unknown | { binary: boolean; data: Record<string, any> }
	): Promise<unknown> {
		if (!this.config) {
			throw new Error(CONFIG_ERROR_MSG);
		}

		const headers: {
			Authorization?: string;
			"Content-Type"?: "application/json";
		} = {};

		const { token } = this.options;
		const { session_hash } = this;

		if (token) {
			headers.Authorization = `Bearer ${this.options.token}`;
		}

		let root_url: string;
		let component = this.config.components.find(
			(comp) => comp.id === component_id
		);
		if (component?.props?.root_url) {
			root_url = component.props.root_url;
		} else {
			root_url = this.config.root;
		}

		let body: FormData | string;

		if (typeof data === "object" && data !== null && "binary" in data) {
			const _data = data as { binary: boolean; data: Record<string, any> };
			body = new FormData();
			for (const key in _data.data) {
				if (key === "binary") continue;
				body.append(key, _data.data[key]);
			}
			body.set("component_id", component_id.toString());
			body.set("fn_name", fn_name);
			body.set("session_hash", session_hash);
		} else {
			body = JSON.stringify({
				data: data,
				component_id,
				fn_name,
				session_hash
			});

			headers["Content-Type"] = "application/json";
		}

		if (token) {
			headers.Authorization = `Bearer ${token}`;
		}

		try {
			const response = await this.fetch(
				`${root_url}${this.api_prefix}/${COMPONENT_SERVER_URL}/`,
				{
					method: "POST",
					body: body,
					headers,
					credentials: this.options.credentials ?? "same-origin"
				}
			);

			if (!response.ok) {
				throw new Error(
					"Could not connect to component server: " + response.statusText
				);
			}

			const output = await response.json();
			sign_file_urls(
				output,
				this.config.root,
				this.config.api_prefix || "",
				this.jwt
			);
			return output;
		} catch (e) {
			console.warn(e);
		}
	}

	/**
	 * Sends a WebRTC stream's SDP offer or a trickled ICE candidate (`type: "ice-candidate"`).
	 * Resolves with the server's answer, or undefined if the request failed.
	 * @internal Used by `submit()` for endpoints with `transport="webrtc"`.
	 */
	public async webrtc_offer(
		body: Record<string, unknown>
	): Promise<Record<string, any> | undefined> {
		// The offer starts the handler, so it carries the visitor's ZeroGPU
		// headers, but goes out without them if the embedding page is slow.
		const headers =
			body.type === "offer"
				? ((await with_timeout(
						get_zerogpu_headers(),
						ZEROGPU_HEADERS_TIMEOUT_MS,
						null
					)) ?? {})
				: {};
		return this.post_webrtc("offer", body, headers);
	}

	/**
	 * ICE server configuration for a WebRTC stream whose queue turn has come;
	 * `{ error }` if it was not admitted, undefined if the request failed.
	 * @internal Used by `submit()` for endpoints with `transport="webrtc"`.
	 */
	public async webrtc_rtc_configuration(
		webrtc_id: string
	): Promise<Record<string, any> | undefined> {
		return this.post_webrtc("rtc_configuration", { webrtc_id }, {});
	}

	private async post_webrtc(
		route: "offer" | "rtc_configuration",
		body: Record<string, unknown>,
		extra_headers: Record<string, string>
	): Promise<Record<string, any> | undefined> {
		if (!this.config) {
			throw new Error(CONFIG_ERROR_MSG);
		}
		const [output, status] = await this.post_data(
			`${this.config.root}${this.api_prefix}/webrtc/${route}`,
			{ ...body, session_hash: this.session_hash },
			extra_headers
		);
		if (status !== 200) {
			console.warn(`Could not reach the WebRTC ${route} route`, output);
			return undefined;
		}
		return output as Record<string, any>;
	}

	public set_cookies(raw_cookies: string): void {
		this.cookies = parse_and_set_cookies(raw_cookies).join("; ");
	}

	private prepare_return_obj(): client_return {
		return {
			config: this.config,
			predict: this.predict,
			submit: this.submit,
			view_api: this.view_api,
			component_server: this.component_server
		};
	}
}

/**
 * @deprecated This method will be removed in v1.0. Use `Client.connect()` instead.
 * Creates a client instance for interacting with Gradio apps.
 *
 * @param {string} app_reference - The reference or URL to a Gradio space or app.
 * @param {ClientOptions} options - Configuration options for the client.
 * @returns {Promise<Client>} A promise that resolves to a `Client` instance.
 */
export async function client(
	app_reference: string,
	options: ClientOptions = {
		events: ["data"]
	}
): Promise<Client> {
	return await Client.connect(app_reference, options);
}

/**
 * @deprecated This method will be removed in v1.0. Use `Client.duplicate()` instead.
 * Creates a duplicate of a space and returns a client instance for the duplicated space.
 *
 * @param {string} app_reference - The reference or URL to a Gradio space or app to duplicate.
 * @param {DuplicateOptions} options - Configuration options for the client.
 * @returns {Promise<Client>} A promise that resolves to a `Client` instance.
 */
export async function duplicate_space(
	app_reference: string,
	options: DuplicateOptions
): Promise<Client> {
	return await Client.duplicate(app_reference, options);
}

export type ClientInstance = Client;
