// The Gradio launcher is the tab in the bottom-right corner of an app's page
// that shows the page's running events and the code for the last run, in
// place of the footer. It ships with the client: when the client connects to
// an app from the app's own page (the Blocks page, or a gr.Server app's own
// frontend), it loads the launcher (../launcher/ui.ts) and reports each event
// to it. Nothing is added to the page's HTML.
//
// An app turns it off with `footer_links=[]`, and a client with
// `Client.connect(url, { launcher: false })`.

import type { ClientOptions, Config } from "../types";
import { is_automatic_run } from "./run_history";
import type {
	Launcher,
	LauncherOptions,
	LauncherMessage
} from "../launcher/ui";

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
	config?: Config;
	ready?: Promise<Launcher | null>;
	queue: ((launcher: Launcher) => void)[];
}

type LauncherWindow = Window & { __gradio_launcher?: LauncherState };

function launcher_state(): LauncherState | null {
	if (typeof window === "undefined" || typeof document === "undefined")
		return null;
	const w = window as LauncherWindow;
	return (w.__gradio_launcher ??= {
		launcher: null,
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
	return links.length ? { links, root: config.root, mode } : null;
}

/** A null return opts this client out. If the chunk fails, the promise
 * resolves to null so Blocks can restore its footer. */
export function mount_launcher(
	config: Config,
	enabled: ClientOptions["launcher"] = true
): Promise<Launcher | null> | null {
	if (!enabled) return null;
	const state = launcher_state();
	if (!state || !is_own_page(config)) return null;
	const options = launcher_options(config);
	if (!options) return null;
	if (state.ready)
		return state.config?.root === config.root ? state.ready : null;
	state.config = config;
	if (typeof enabled === "object") {
		options.position = enabled.position;
		options.exclude = enabled.exclude?.map(
			(name) => "/" + name.replace(/^\//, "")
		);
	}
	state.ready = import("../launcher/ui")
		.then(({ create_launcher }) => {
			state.launcher = create_launcher(options, config);
			for (const send of state.queue.splice(0)) send(state.launcher);
			return state.launcher;
		})
		.catch(() => {
			state.ready = undefined;
			state.config = undefined;
			state.launcher?.destroy();
			state.launcher = null;
			state.queue = [];
			return null;
		});
	return state.ready;
}

function report(send: (launcher: Launcher) => void): void {
	const state = launcher_state();
	if (!state) return;
	try {
		if (state.launcher) {
			send(state.launcher);
		} else if (state.ready && state.queue.length < MAX_QUEUED) {
			state.queue.push(send);
		}
	} catch (e) {}
}

/** Tells the launcher that the page queued an event. */
export function report_launcher_join(
	root: string,
	body: {
		fn_index: number;
		data?: unknown[];
		trigger_id?: number | null;
	},
	event_id: string
): void {
	const config = launcher_state()?.config;
	if (!config || config.root !== root) return;
	const dep = config.dependencies.find((d) => d.id === body.fn_index);
	if (
		!dep ||
		(config.mode !== "server" && dep.show_progress === "hidden") ||
		is_automatic_run(config.dependencies, dep, body.trigger_id)
	)
		return;
	const endpoint =
		dep.launcher_api === undefined
			? dep
			: config.dependencies.find((d) => d.id === dep.launcher_api);
	const name = endpoint?.api_visibility === "public" ? endpoint.api_name : null;
	// Keep private inputs, password values and State references out of the
	// launcher, including the buffer used while its chunk is loading.
	const data =
		name && endpoint
			? body.data?.flatMap((value, i) => {
					const component = config.components.find(
						(c) => c.id === endpoint.inputs?.[i]
					);
					if (component?.type === "state") return [];
					return [
						component?.type === "textbox" && component.props.type === "password"
							? null
							: value
					];
				})
			: undefined;
	report((ui) => ui.join(event_id, name, data));
}

/** Passes one of the event's queue messages on to the launcher. */
export function report_launcher_message(msg: LauncherMessage): void {
	report((ui) => ui.message(msg));
}
