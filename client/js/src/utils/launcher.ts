// The Gradio launcher is the tab in the bottom-right corner of an app's page
// that shows the page's running events and the code for the last run, in
// place of the footer. It ships with the client: when the client connects to
// an app from the app's own page (the Blocks page, or a gr.Server app's own
// frontend), it loads the launcher (../launcher/ui.ts) and reports each event
// to it. Nothing is added to the page's HTML.
//
// An app turns it off with `footer_links=[]`, and a page with
// `Client.connect(url, { launcher: false })`.

import type { ClientOptions, Config } from "../types";
import type { Launcher, LauncherOptions } from "../launcher/ui";

const LINKS: Record<LauncherOptions["mode"], string[]> = {
	blocks: ["api", "gradio", "settings", "runs"],
	server: ["api", "gradio", "runs"]
};
// Events reported while the launcher loads wait for it, up to this many
const MAX_QUEUED = 500;

// Shared through `window`, so that every copy of the client on a page (the
// Blocks page's and the page's own, say) uses the same launcher.
interface LauncherState {
	launcher: Launcher | null;
	root?: string;
	loading: boolean;
	disabled: boolean;
	queue: [keyof Launcher, ...unknown[]][];
}

type LauncherWindow = Window & { __gradio_launcher?: LauncherState };

function launcher_state(): LauncherState | null {
	if (typeof window === "undefined" || typeof document === "undefined")
		return null;
	const w = window as LauncherWindow;
	return (w.__gradio_launcher ??= {
		launcher: null,
		loading: false,
		disabled: false,
		queue: []
	});
}

function is_own_page(config: Config): boolean {
	try {
		return new URL(config.root).origin === window.location.origin;
	} catch (e) {
		return false;
	}
}

/** What the launcher shows for this app, or null if the app has nothing for
 * it to show. */
export function launcher_options(config: Config): LauncherOptions | null {
	const mode = config.mode === "server" ? "server" : "blocks";
	const links = (config.footer_links || []).filter(
		(link) =>
			typeof link === "string" &&
			LINKS[mode].includes(link) &&
			(link !== "runs" || config.run_history !== false)
	);
	return links.length
		? { links, root: config.root, mode, position: config.footer_position }
		: null;
}

/** Shows the launcher if the page is the app's own and the app has links for
 * it, or removes it from the page if `enabled` is false. Returns whether the
 * page shows the launcher, so that the Blocks page can leave out its footer. */
export function mount_launcher(
	config: Config,
	enabled: ClientOptions["launcher"] = true
): boolean {
	const state = launcher_state();
	// In Node, or a page on another site that calls the app
	if (!state || !is_own_page(config)) return false;
	if (!enabled) {
		state.disabled = true;
		state.queue = [];
		state.launcher?.destroy();
		state.launcher = null;
		return false;
	}
	if (state.disabled) return false;
	const options = launcher_options(config);
	if (!options) return false;
	if (state.launcher || state.loading) return state.root === config.root;
	state.root = config.root;
	if (typeof enabled === "object") {
		options.position = enabled.position ?? options.position;
		options.exclude = enabled.exclude?.map(
			(name) => "/" + name.replace(/^\//, "")
		);
	}
	state.loading = true;
	import("../launcher/ui")
		.then(({ create_launcher }) => {
			state.loading = false;
			if (state.disabled) return;
			state.launcher = create_launcher(options, config);
			for (const [kind, ...args] of state.queue.splice(0))
				(state.launcher[kind] as (...a: unknown[]) => void)(...args);
		})
		.catch(() => {
			state.loading = false;
			state.queue = [];
		});
	return true;
}

function report(kind: keyof Launcher, ...args: unknown[]): void {
	const state = launcher_state();
	if (!state || state.disabled) return;
	try {
		if (state.launcher) {
			(state.launcher[kind] as (...a: unknown[]) => void)(...args);
		} else if (state.loading && state.queue.length < MAX_QUEUED) {
			state.queue.push([kind, ...args]);
		}
	} catch (e) {}
}

/** Tells the launcher that the page queued an event. */
export function report_launcher_join(
	root: string,
	body: {
		fn_index: number;
		data?: unknown[];
		session_hash?: string;
		trigger_id?: number | null;
	},
	event_id: string
): void {
	report("join", root, body, event_id);
}

/** Passes one of the event's queue messages on to the launcher. */
export function report_launcher_message(msg: unknown): void {
	report("message", msg);
}
