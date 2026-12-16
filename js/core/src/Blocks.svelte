<script lang="ts">
	import { tick, onMount, setContext, settled, untrack } from "svelte";
	import type { Component } from "svelte";
	import { _ } from "svelte-i18n";
	import {
		Client,
		on_run_history_change,
		read_run_history,
		run_history_url
	} from "@gradio/client";
	import { writable } from "svelte/store";

	import type {
		ComponentMeta,
		Dependency as IDependency,
		LayoutNode
	} from "./types";
	import type { ThemeMode, Payload } from "./types";
	import { LiveStatus, Toast } from "@gradio/statustracker";
	import type { LoadingStatusArgs, ToastMessage } from "@gradio/statustracker";
	import { type ShareData, GRADIO_ROOT, on_page_info } from "@gradio/utils";

	import MountComponents from "./MountComponents.svelte";
	import { prefix_css } from "./css";
	import { execute_custom_js } from "./custom_js";
	import { reactive_formatter } from "./gradio_helper";

	import logo from "./images/logo.svg";
	import api_logo from "./api_docs/img/api-logo.svg";
	import settings_logo from "./api_docs/img/settings-logo.svg";
	import history_logo from "./api_docs/img/history-logo.svg";
	import record_stop from "./api_docs/img/record-stop.svg";
	import { AppTree } from "./init.svelte";

	import * as screen_recorder from "./screen_recorder";

	import { DependencyManager } from "./dependency";
	import {
		create_resize_state,
		next_frame_height,
		reset_resize_growth,
		setup_iframe_resizer
	} from "./resize";
	type AddNewMessage = (
		title: string,
		message: string,
		fn_index: number,
		type: ToastMessage["type"],
		duration?: number | null,
		visible?: boolean
	) => void;

	let {
		root,
		components,
		layout,
		dependencies,
		title,
		target,
		autoscroll,
		footer_links,
		control_page_title,
		app_mode,
		theme_mode,
		app,
		space_id,
		version,
		js,
		fill_height,
		username,
		run_history = true,
		api_prefix,
		max_file_size,
		initial_layout,
		css,
		search_params,
		render_complete = $bindable(false),
		ready = $bindable(false),
		reload_count = $bindable(0),
		add_new_message = $bindable()
	}: {
		root: string;
		components: ComponentMeta[];
		layout: LayoutNode;
		dependencies: IDependency[];
		title: string;
		target: HTMLElement;
		autoscroll: boolean;
		footer_links: string[];
		control_page_title: boolean;
		app_mode: boolean;
		theme_mode: ThemeMode;
		app: Awaited<ReturnType<typeof Client.connect>>;
		space_id: string | null;
		version: string;
		js: string | null;
		fill_height: boolean;
		username: string | null;
		run_history?: boolean;
		api_prefix: string;
		max_file_size: number | undefined;
		initial_layout: ComponentMeta | undefined;
		css: string | null | undefined;
		search_params: URLSearchParams;
		render_complete: boolean;
		ready: boolean;
		reload_count: number;
		add_new_message: AddNewMessage;
	} = $props();

	components.forEach((comp) => {
		if (!comp.props.i18n) {
			comp.props.i18n = $reactive_formatter;
		}
		// Inject the live formatter store so components can re-translate their
		// props when the locale changes at runtime. This must come from core,
		// which owns the canonical svelte-i18n instance — @gradio/utils resolves
		// its own duplicate copy whose locale store is never updated.
		comp.props.i18n_store = reactive_formatter;
	});

	let messages: (ToastMessage & { fn_index: number })[] = $state([]);
	let reconnect_interval: ReturnType<typeof setInterval> | null = null;

	// prefix_css needs the browser's CSS parser, and hydration keeps the server's
	// {@html} as is, so SSR pages swap in the prefixed CSS once mounted.
	let mounted = $state(false);
	let custom_css = $derived(css && mounted ? prefix_css(css, version) : css);

	function gradio_event_dispatcher(
		id: number,
		event: string,
		data: unknown
	): void {
		if (event === "share") {
			const { title, description } = data as ShareData;
			// trigger_share(title, description);
			// TODO: lets combine all of the into a log type with levels
		} else if (event === "error") {
			new_message("Error", data as string, -1, event, 10, true);
		} else if (event === "warning") {
			new_message("Warning", data as string, -1, event, 10, true);
		} else if (event === "info") {
			new_message("Info", data as string, -1, event, 10, true);
		} else if (event === "gradio_expand" || event === "gradio_tab_select") {
			reset_resize_growth(resize_state);
			const id_ =
				event === "gradio_expand"
					? id
					: (data as { component_id: number }).component_id;
			app_tree.render_previously_invisible_children(id_);
		} else if (event == "clear_status") {
			app_tree.update_state(
				id,
				{
					loading_status: {}
				},
				false
			);
			dep_manager.clear_loading_status(id);
			// TODO: the loading_status store should handle this via a method
			// update_status(id, "complete", data);
		} else if (event == "close_stream") {
			dep_manager.close_stream(id);
		} else if (event === "custom_button_click") {
			const button_id = (data as { id: number }).id;
			dispatch_to_target(button_id, "click", null);
		} else {
			dep_manager.dispatch({
				type: "event",
				event_name: event,
				target_id: id,
				event_data: data
			});
		}
	}

	let app_tree = new AppTree(
		components,
		layout,
		dependencies,
		{
			root,
			theme: theme_mode,
			theme_mode,
			version,
			api_prefix,
			max_file_size,
			autoscroll,
			fill_height
		},
		app,
		$reactive_formatter,
		gradio_event_dispatcher
	);

	function dispatch_to_target(
		target_id: number,
		event: string,
		data: unknown
	): void {
		dep_manager.dispatch({
			type: "event",
			event_name: event,
			target_id: target_id,
			event_data: data
		});
	}

	let api_calls: Payload[] = $state([]);
	let last_api_call: Payload | null = $state(null);
	let live_loading_status = $state<LoadingStatusArgs | null>(null);
	// We need a callback to add to api_calls from the DependencyManager
	// We can't update a state variable from inside the DependencyManager because
	// svelte won't see it and won't update the UI.
	let add_to_api_calls = (payload: Payload): void => {
		last_api_call = payload;
		if (!api_recorder_visible) return;
		api_calls = [...api_calls, last_api_call];
	};

	let run_count = $state(0);

	function refresh_run_count(): void {
		run_count = read_run_history(app.config).length;
	}

	function handle_connection_lost(): void {
		messages = messages.filter((m) => m.type !== "error");

		++_error_id;
		messages.push({
			title: "Connection Lost",
			message: LOST_CONNECTION_MESSAGE,
			fn_index: -1,
			type: "error",
			id: _error_id,
			duration: null,
			visible: true
		});

		reconnect_interval = setInterval(async () => {
			try {
				const status = await app.reconnect();
				if (status === "connected" || status === "changed") {
					clearInterval(reconnect_interval!);
					reconnect_interval = null;
					window.location.reload();
				}
			} catch (e) {
				// server still unreachable
				console.debug(e);
			}
		}, 2000);
	}

	let dep_manager = new DependencyManager(
		dependencies,
		app,
		app_tree.update_state.bind(app_tree),
		app_tree.get_state.bind(app_tree),
		app_tree.rerender.bind(app_tree),
		new_message,
		add_to_api_calls,
		handle_connection_lost,
		(status) => {
			live_loading_status = status;
		}
	);

	$effect(() => {
		reload_count;
		untrack(() => {
			app_tree.reload(components, layout, dependencies, {
				root,
				theme: theme_mode,
				theme_mode,
				version,
				api_prefix,
				max_file_size,
				autoscroll,
				fill_height
			});
			dep_manager.reload(
				dependencies,
				app_tree.update_state.bind(app_tree),
				app_tree.get_state.bind(app_tree),
				app_tree.rerender.bind(app_tree),
				app
			);
		});
	});

	// export let
	let api_docs_visible = $derived(
		search_params.get("view") === "api" && footer_links.includes("api")
	);
	let settings_visible = $derived(search_params.get("view") === "settings");

	// The Gradio launcher, which @gradio/client shows when it connects from
	// the app's own page, takes the place of the footer: the footer then only
	// appears to stop a screen recording. The launcher opens the API docs and
	// settings with a "gradio:launcher" event. When rendering on the server,
	// the page will show it if the app has links for it.
	let launcher = $state(
		typeof window === "undefined"
			? footer_links.some((link) =>
					["api", "gradio", "settings", "runs"].includes(link)
				)
			: (app?.has_launcher ?? false)
	);
	let dock = $state<{ side: string; bottom: number }>();
	$effect(() => {
		const ready = app?.launcher;
		if (!ready) return;
		const labels = {
			settings: $reactive_formatter("common.settings"),
			api: $reactive_formatter(
				app.config?.mcp_server
					? "errors.use_via_api_or_mcp"
					: "errors.use_via_api"
			),
			runs: $reactive_formatter("common.runs"),
			gradio: $reactive_formatter("common.built_with_gradio"),
			code: $reactive_formatter("code.code")
		};
		let disposed = false;
		let unsubscribe: (() => void) | undefined;
		ready.then((ui) => {
			if (disposed) return;
			launcher = !!ui;
			ui?.set_labels(labels);
			unsubscribe = ui?.on_layout((side, bottom) => {
				dock = { side, bottom };
			});
		});
		return () => {
			disposed = true;
			unsubscribe?.();
		};
	});
	let footer_items = $derived(launcher ? [] : footer_links);
	let api_recorder_visible = $derived(
		search_params.get("view") === "api-recorder" && footer_links.includes("api")
	);
	let allow_zoom = true;
	let allow_video_trim = true;

	// Lazy component loading state
	let ApiDocs: Component<any> | null = null;
	let ApiRecorder: Component<any> | null = null;
	let Settings: Component<any> | null = null;

	async function loadApiDocs(): Promise<void> {
		if (!ApiDocs || !ApiRecorder) {
			const api_docs_module = await import("./api_docs/ApiDocs.svelte");
			const api_recorder_module = await import("./api_docs/ApiRecorder.svelte");
			if (!ApiDocs) ApiDocs = api_docs_module?.default;
			if (!ApiRecorder) ApiRecorder = api_recorder_module?.default;
		}
	}

	async function loadApiRecorder(): Promise<void> {
		if (!ApiRecorder) {
			const api_recorder_module = await import("./api_docs/ApiRecorder.svelte");
			ApiRecorder = api_recorder_module.default;
		}
	}

	async function loadSettings(): Promise<void> {
		if (!Settings) {
			const settings_module = await import("./api_docs/Settings.svelte");
			Settings = settings_module.default;
		}
	}

	async function set_api_docs_visible(visible: boolean): Promise<void> {
		api_recorder_visible = false;
		if (visible) {
			await loadApiDocs();
		}
		api_docs_visible = visible;
		let params = new URLSearchParams(window.location.search);
		if (visible) {
			params.set("view", "api");
		} else {
			params.delete("view");
		}
		history.replaceState(null, "", "?" + params.toString());
	}

	async function set_settings_visible(visible: boolean): Promise<void> {
		if (visible) {
			await loadSettings();
		}
		let params = new URLSearchParams(window.location.search);
		if (visible) {
			params.set("view", "settings");
		} else {
			params.delete("view");
		}
		history.replaceState(null, "", "?" + params.toString());
		settings_visible = !settings_visible;
	}

	let layout_creating = false;
	//

	function new_message(
		title: string,
		message: string,
		fn_index: number,
		type: ToastMessage["type"],
		duration: number | null = 10,
		visible = false
	): void {
		if (!visible) return;
		messages.push({
			title,
			message,
			fn_index,
			type,
			id: ++_error_id,
			duration,
			visible
		});
	}

	add_new_message = new_message;

	let _error_id = -1;

	const MESSAGE_QUOTE_RE = /^'([^]+)'$/;

	const DUPLICATE_MESSAGE = $reactive_formatter("blocks.long_requests_queue");
	const LOST_CONNECTION_MESSAGE =
		"Connection to the server was lost. Attempting reconnection...";
	const CHANGED_CONNECTION_MESSAGE =
		"Reconnected to server, but the server has changed. You may need to <a href=''>refresh the page</a>.";
	const RECONNECTION_MESSAGE = "Connection re-established.";
	const SESSION_NOT_FOUND_MESSAGE =
		"Session not found - this is likely because the machine you were connected to has changed. <a href=''>Refresh the page</a> to continue.";
	const WAITING_FOR_INPUTS_MESSAGE = $reactive_formatter(
		"blocks.waiting_for_inputs"
	);
	const SHOW_DUPLICATE_MESSAGE_ON_ETA = 15;
	let showed_duplicate_message = false;
	let inputs_waiting: number[] = [];

	// as state updates are not synchronous, we need to ensure updates are flushed before triggering any requests

	let is_screen_recording = writable(false);

	let footer_height = 0;
	let viewport_width = $state(0);
	let content_width = $state(0);
	// The tab fits in the margin when the centered app has 70px on each side.
	const reserve_corner = $derived(
		launcher && viewport_width - content_width < 140
	);

	let root_container: HTMLElement;

	function get_root_node(container: HTMLElement | null): HTMLElement | null {
		if (!container) return null;
		return container.children[container.children.length - 1] as HTMLElement;
	}

	const resize_state = create_resize_state();
	let mutation_observer: MutationObserver | null = null;

	// Drop the `fill_height` stretch for a single synchronous measurement. It is
	// restored before anything is painted, so the collapsed state is never shown.
	function measure_unstretched_bottom(el: HTMLElement): number {
		const previous = el.style.flexGrow;
		el.style.flexGrow = "0";
		const bottom = el.getBoundingClientRect().bottom;
		el.style.flexGrow = previous;
		// Drop the records for our own two style writes so they don't re-trigger us.
		mutation_observer?.takeRecords();
		return bottom;
	}

	// While a full-page overlay (the workflow canvas) sets this on <html>, fit
	// the frame to the parent's viewport rather than the hidden content under it.
	let stop_viewport_sizing: (() => void) | null = null;

	function handle_resize(): void {
		if (!("parentIFrame" in window)) return;
		const covered = "gradioCover" in document.documentElement.dataset;
		if (covered && !stop_viewport_sizing) {
			// Never taller than the parent's viewport, or scrolling a page with
			// content below the frame would keep growing it.
			stop_viewport_sizing = on_page_info((page) =>
				window.parentIFrame?.size(
					Math.max(
						Math.min(
							page.scrollTop + page.clientHeight - page.offsetTop,
							page.clientHeight
						),
						320
					)
				)
			);
		} else if (!covered && stop_viewport_sizing) {
			stop_viewport_sizing();
			stop_viewport_sizing = null;
			Object.assign(resize_state, create_resize_state());
		}
		if (covered) return;
		const el = root_container.children[0] as HTMLElement | undefined;
		if (!el) return;

		const next = next_frame_height(resize_state, {
			stretched_bottom: el.getBoundingClientRect().bottom,
			measure_unstretched_bottom: () => measure_unstretched_bottom(el),
			footer_height,
			document_height: document.documentElement.scrollHeight,
			viewport: window.innerHeight
		});

		if (next !== null) window.parentIFrame?.size(next);
	}

	function screen_recording(): void {
		if ($is_screen_recording) {
			screen_recorder.stopRecording();
		} else {
			screen_recorder.startRecording();
		}
	}

	onMount(() => {
		mounted = true;
		if ("parentIFrame" in window) {
			window.parentIFrame?.autoResize(false);
		}

		refresh_run_count();
		const unsubscribe_run_history = on_run_history_change(refresh_run_count);

		function on_launcher(event: Event): void {
			const panel = (event as CustomEvent<string>).detail;
			if (panel === "api" && footer_links.includes("api")) {
				loadApiRecorder();
				set_api_docs_visible(true);
			} else if (panel === "settings" && footer_links.includes("settings")) {
				if (!settings_visible) set_settings_visible(true);
			}
		}
		window.addEventListener("gradio:launcher", on_launcher);

		mutation_observer = new MutationObserver(handle_resize);
		const res = new ResizeObserver(handle_resize);

		mutation_observer.observe(root_container, {
			childList: true,
			subtree: true,
			attributes: true
		});
		mutation_observer.observe(document.documentElement, {
			attributeFilter: ["data-gradio-cover"]
		});
		res.observe(root_container.parentElement ?? root_container);
		const disconnect_iframe_resizer = setup_iframe_resizer(
			window,
			() => window.parentIFrame,
			handle_resize
		);

		app_tree.ready.then(() => {
			if (js) {
				void execute_custom_js(js).catch((e) => {
					console.error("Error executing custom JS:", e);
				});
			}

			ready = true;
			reset_resize_growth(resize_state);
			void settled().then(handle_resize);
			const resumable_events = dep_manager.get_resumable_events();
			const skipped_loads = new Set(
				resumable_events.map(({ fn_index }) => fn_index)
			);
			if (app.session_restored) {
				// These already ran for this session, whose outputs and state have
				// been restored. Render functions and client-side functions run
				// again, as what they build only exists in the page.
				for (const dep of dep_manager.dependencies_by_fn.values()) {
					if (dep.functions.backend && dep.render_id === null) {
						skipped_loads.add(dep.id);
					}
				}
			}
			dep_manager.dispatch_load_events(undefined, skipped_loads);
			if (resumable_events.length > 0) {
				void dep_manager.resume(resumable_events);
			}
		});

		return () => {
			disconnect_iframe_resizer();
			stop_viewport_sizing?.();
			mutation_observer?.disconnect();
			mutation_observer = null;
			res.disconnect();
			unsubscribe_run_history();
			window.removeEventListener("gradio:launcher", on_launcher);
			if (reconnect_interval) clearInterval(reconnect_interval);
		};
	});

	function handle_close(id: number): void {
		messages = messages.filter((m) => m.id !== id);
	}
</script>

<svelte:window bind:innerWidth={viewport_width} />

<svelte:head>
	{#if control_page_title}
		<title>{title}</title>
	{/if}
	{#if custom_css}
		{@html `\<style\>${custom_css}</style>`}
	{/if}
</svelte:head>

<div class="wrap" style:min-height={app_mode ? "100%" : "auto"}>
	<main
		class="contain"
		class:reserve_corner
		bind:clientWidth={content_width}
		style:flex-grow={app_mode ? "1" : "auto"}
		bind:this={root_container}
	>
		<MountComponents node={app_tree.root} />
	</main>
	<LiveStatus status={live_loading_status} i18n={$reactive_formatter} />

	{#if footer_items.length > 0 || (launcher && $is_screen_recording)}
		<footer
			bind:clientHeight={footer_height}
			aria-label="Gradio footer navigation"
		>
			{#if run_history && footer_items.includes("runs") && run_count > 0}
				<a
					href={run_history_url(root, api_prefix)}
					class="run-history"
					title={$reactive_formatter("common.runs_description")}
				>
					{$reactive_formatter("common.runs")}
					<img src={history_logo} alt={$reactive_formatter("common.runs")} />
				</a>
				<div class="divider">·</div>
			{/if}
			{#if footer_items.includes("api")}
				<button
					onclick={() => {
						set_api_docs_visible(!api_docs_visible);
					}}
					onmouseenter={() => {
						loadApiDocs();
						loadApiRecorder();
					}}
					class="show-api"
				>
					{#if app.config?.mcp_server}
						{$reactive_formatter("errors.use_via_api_or_mcp")}
					{:else}
						{$reactive_formatter("errors.use_via_api")}
					{/if}
					<img src={api_logo} alt={$reactive_formatter("common.logo")} />
				</button>
			{/if}
			{#if footer_items.includes("gradio")}
				<div class="divider show-api-divider">·</div>
				<a
					href="https://gradio.app"
					class="built-with"
					target="_blank"
					rel="noreferrer"
				>
					{$reactive_formatter("common.built_with_gradio")}
					<img src={logo} alt={$reactive_formatter("common.logo")} />
				</a>
			{/if}
			<button
				class:hidden={!$is_screen_recording}
				onclick={() => {
					screen_recording();
				}}
				class="record"
			>
				{$reactive_formatter("common.stop_recording")}
				<img
					src={record_stop}
					alt={$reactive_formatter("common.stop_recording")}
				/>
			</button>
			<div class="divider">·</div>
			{#if footer_items.includes("settings")}
				<div class="divider" class:hidden={!$is_screen_recording}>·</div>
				<button
					onclick={() => {
						set_settings_visible(!settings_visible);
					}}
					onmouseenter={() => {
						loadSettings();
					}}
					class="settings"
				>
					{$reactive_formatter("common.settings")}
					<img
						src={settings_logo}
						alt={$reactive_formatter("common.settings")}
					/>
				</button>
			{/if}
		</footer>
	{/if}
	{#if api_recorder_visible && ApiRecorder}
		<!-- TODO: fix -->
		<!-- svelte-ignore a11y-click-events-have-key-events-->
		<!-- svelte-ignore a11y-no-static-element-interactions-->
		<div
			id="api-recorder-container"
			onclick={() => {
				set_api_docs_visible(true);
				api_recorder_visible = false;
			}}
		>
			<ApiRecorder {api_calls} {dependencies} />
		</div>
	{/if}

	{#if api_docs_visible && app_tree.root && ApiDocs}
		<div
			class="api-docs"
			role="dialog"
			aria-modal="true"
			aria-label={$reactive_formatter("errors.use_via_api")}
		>
			<!-- TODO: fix -->
			<!-- svelte-ignore a11y-click-events-have-key-events-->
			<!-- svelte-ignore a11y-no-static-element-interactions-->
			<div
				class="backdrop"
				onclick={() => {
					set_api_docs_visible(false);
				}}
			/>
			<div class="api-docs-wrap" role="document">
				<ApiDocs
					root_node={app_tree.root}
					onclose={(detail?: { api_recorder_visible: boolean }) => {
						set_api_docs_visible(false);
						api_calls = [];
						api_recorder_visible = detail?.api_recorder_visible ?? false;
					}}
					{dependencies}
					{root}
					{app}
					{space_id}
					{api_calls}
					{username}
					{last_api_call}
				/>
			</div>
		</div>
	{/if}

	{#if settings_visible && app.config && app_tree.root && Settings}
		<div
			class="api-docs"
			role="dialog"
			aria-modal="true"
			aria-label={$reactive_formatter("common.settings")}
		>
			<!-- TODO: fix -->
			<!-- svelte-ignore a11y-click-events-have-key-events-->
			<!-- svelte-ignore a11y-no-static-element-interactions-->
			<div
				class="backdrop"
				onclick={() => {
					set_settings_visible(false);
				}}
			/>
			<div class="api-docs-wrap settings-panel" role="document">
				<Settings
					bind:allow_zoom
					bind:allow_video_trim
					onclose={() => {
						set_settings_visible(false);
					}}
					start_recording={() => {
						screen_recording();
					}}
					pwa_enabled={app.config.pwa}
					{root}
					run_history_scope={app.config}
					run_history_enabled={run_history}
					clear_session={app.options.resume_sessions
						? async () => {
								await app.clear_session();
								// Back to the app itself, rather than to these settings
								const url = new URL(window.location.href);
								url.searchParams.delete("view");
								window.location.replace(url.toString());
							}
						: null}
					{space_id}
					i18n={$reactive_formatter}
				/>
			</div>
		</div>
	{/if}
</div>

{#if messages}
	<Toast {messages} {dock} on_close={handle_close} />
{/if}

<style>
	.wrap {
		display: flex;
		flex-grow: 1;
		flex-direction: column;
		width: var(--size-full);
		font-weight: var(--body-text-weight);
		font-size: var(--body-text-size);
	}

	main.contain {
		display: flex;
		flex-direction: column;
	}

	main.reserve_corner {
		padding-bottom: 44px;
	}

	footer {
		display: flex;
		justify-content: center;
		margin-top: var(--size-4);
		color: var(--body-text-color-subdued);
	}
	.divider {
		margin-left: var(--size-1);
		margin-right: var(--size-2);
	}

	.show-api,
	.settings,
	.record,
	.run-history {
		display: flex;
		align-items: center;
	}
	.show-api:hover {
		color: var(--body-text-color);
	}

	.show-api img {
		margin-right: var(--size-1);
		margin-left: var(--size-2);
		width: var(--size-3);
	}

	.settings img,
	.run-history img {
		margin-right: var(--size-1);
		margin-left: var(--size-1);
		width: var(--size-4);
	}

	.record img {
		margin-right: var(--size-1);
		margin-left: var(--size-1);
		width: var(--size-3);
	}

	.built-with {
		display: flex;
		align-items: center;
	}

	.built-with:hover,
	.settings:hover,
	.record:hover,
	.run-history:hover {
		color: var(--body-text-color);
	}

	.built-with img {
		margin-right: var(--size-1);
		margin-left: var(--size-1);
		margin-bottom: 1px;
		width: var(--size-4);
	}

	.api-docs {
		display: flex;
		position: fixed;
		top: 0;
		right: 0;
		z-index: var(--layer-top);
		background: rgba(0, 0, 0, 0.5);
		width: var(--size-screen);
		height: var(--size-screen-h);
	}

	.backdrop {
		flex: 1 1 0%;
		-webkit-backdrop-filter: blur(4px);
		backdrop-filter: blur(4px);
	}

	.api-docs-wrap {
		box-shadow: var(--shadow-drop-lg);
		background: var(--background-fill-primary);
		overflow-x: hidden;
		overflow-y: auto;
	}

	@media (--screen-md) {
		.api-docs-wrap {
			border-top-left-radius: var(--radius-lg);
			border-bottom-left-radius: var(--radius-lg);
			width: 950px;
		}
	}

	@media (--screen-xxl) {
		.api-docs-wrap {
			width: 1150px;
		}
	}

	.api-docs-wrap.settings-panel {
		width: min(100%, 540px);
		font:
			14px/1.4 "Source Sans Pro",
			ui-sans-serif,
			system-ui,
			sans-serif;
	}

	#api-recorder-container {
		position: fixed;
		left: 10px;
		bottom: 10px;
		z-index: 1000;
	}

	.show-api {
		display: flex;
		align-items: center;
	}

	@media (max-width: 640px) {
		.show-api,
		.show-api-divider {
			display: none;
		}
	}

	.show-api:hover {
		color: var(--body-text-color);
	}

	.hidden {
		display: none;
	}
</style>
