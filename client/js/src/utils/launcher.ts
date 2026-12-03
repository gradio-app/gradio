// The Gradio launcher is the tab in the bottom-right corner of an app's page
// that shows the page's running events and the code for the last run. The
// server adds it to the Blocks page. On a gr.Server's own page, the client
// loads it when it connects and reports each event to it, so the launcher
// doesn't have to watch the page's requests. A page opts out with
// `Client.connect(url, { launcher: false })`, and an app with
// `footer_links=[]`.

import type { Config } from "../types";

interface LauncherApi {
	join(root: string, body: unknown, event_id: string): void;
	message(msg: unknown): void;
	destroy(): void;
}

type LauncherWindow = Window & {
	__gradio_launcher?: LauncherApi;
	__gradio_launcher_queue?: [keyof LauncherApi, ...unknown[]][];
	__gradio_launcher_loaded?: boolean;
	__GRADIO_LAUNCHER__?: unknown;
	__GRADIO_LAUNCHER_DISABLED__?: boolean;
};

const LAUNCHER_LINKS = ["api", "gradio", "runs"];
// Events reported before the launcher loads wait for it, up to this many
const MAX_QUEUED = 500;

function launcher_window(): LauncherWindow | null {
	return typeof window === "undefined" || typeof document === "undefined"
		? null
		: (window as LauncherWindow);
}

function script_path(root: string): string {
	return `${root.replace(/\/+$/, "")}/gradio_api/launcher.js`;
}

/** Loads the launcher on a gr.Server app's own page, or removes it if
 * `enabled` is false. Blocks pages load it themselves, and a page on another
 * site that calls the app gets none. */
export function mount_launcher(config: Config, enabled = true): void {
	const w = launcher_window();
	if (!w) return;
	if (config.mode !== "server") return;
	let origin: string;
	try {
		origin = new URL(config.root).origin;
	} catch (e) {
		return;
	}
	if (origin !== w.location.origin) return;
	if (!enabled) {
		w.__GRADIO_LAUNCHER_DISABLED__ = true;
		delete w.__gradio_launcher_queue;
		w.__gradio_launcher?.destroy();
		return;
	}
	if (w.__GRADIO_LAUNCHER_DISABLED__) return;
	if (!config.footer_links?.some((link) => LAUNCHER_LINKS.includes(link)))
		return;
	w.__gradio_launcher_queue ??= [];
	if (w.__gradio_launcher_loaded || w.__GRADIO_LAUNCHER__) return;
	const src = script_path(config.root);
	if (document.querySelector(`script[src="${src}"]`)) return;
	const script = document.createElement("script");
	script.src = src;
	document.head.appendChild(script);
}

function report(kind: keyof LauncherApi, ...args: unknown[]): void {
	const w = launcher_window();
	if (!w || w.__GRADIO_LAUNCHER_DISABLED__) return;
	try {
		if (w.__gradio_launcher) {
			(w.__gradio_launcher[kind] as (...a: unknown[]) => void)(...args);
		} else if (w.__gradio_launcher_queue) {
			// Only once a launcher is on its way: see `mount_launcher`
			if (w.__gradio_launcher_queue.length < MAX_QUEUED)
				w.__gradio_launcher_queue.push([kind, ...args]);
		}
	} catch (e) {}
}

/** Tells the launcher that the page queued an event. */
export function report_launcher_join(
	root: string,
	body: { fn_index: number; data: unknown[]; session_hash: string },
	event_id: string
): void {
	report("join", root, body, event_id);
}

/** Passes one of the event's queue messages on to the launcher. */
export function report_launcher_message(msg: unknown): void {
	report("message", msg);
}
