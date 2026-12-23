/*
 * The Gradio launcher: a tab docked in the bottom-right corner of an app's
 * page, in place of the footer. It shows the page's running and queued
 * events, and after a run it offers the exact call as Python, JavaScript,
 * cURL or an MCP tool call, followed by the footer's links.
 *
 * @gradio/client creates it when it connects to the app from the app's own
 * page (see ../utils/launcher.ts), and reports each event's join and queue
 * messages to it. Nothing is added to the page's HTML, and the page's
 * requests are not watched.
 */

import locales from "./locales.json";
import { API_INFO_URL } from "../constants";
import { api_root_url } from "../helpers/api_url";
import { run_history_url } from "../utils/run_history";
import type { ApiData, ApiInfo, Config, Status, LogMessage } from "../types";

type Progress = NonNullable<Status["progress_data"]>[number];

export interface LauncherMessage {
	event_id: string;
	msg?: string;
	rank?: number;
	queue_size?: number;
	progress_data?: Progress[];
	success?: boolean;
	output?: {
		error?: unknown;
		data?: unknown[];
		visible?: boolean;
		title?: string;
		duration?: number | null;
	};
	log?: string;
	level?: LogMessage["level"];
	title?: string;
	visible?: boolean;
	duration?: number | null;
	message?: string;
}

interface Notice {
	type: LogMessage["level"];
	title?: string;
	// Blocks provides sanitized content. Standalone client messages are plain text.
	message: string | DocumentFragment;
	duration?: number | null;
	connectionLost?: boolean;
}

interface Run {
	id: string;
	api_name: string | null;
	data?: unknown[];
	status: "queued" | "running" | "done" | "failed" | "example";
	rank?: number;
	size?: number;
	progress?: Progress;
	error?: string;
}

interface Tool {
	name: string;
	description?: string;
	inputSchema?: {
		properties?: Record<
			string,
			{ type?: string; description?: string; default?: unknown }
		>;
		required?: string[];
	};
	meta: { mcp_type: string; endpoint_name: string };
}

type Labels = {
	locale: string;
	api: string;
	gradio: string;
	code: string;
};

export interface LauncherOptions {
	/** The footer_links items to show: "api", "gradio", "settings", "runs" */
	links: string[];
	/** The app's root URL */
	root: string;
	mode: "blocks" | "server";
	position?: "bottom-left" | "bottom-right";
	exclude?: string[];
}

export interface Launcher {
	join(id: string, name: string | null, data?: unknown[]): void;
	message(msg: LauncherMessage): void;
	set_labels(labels: Labels, change_locale: (locale: string) => void): void;
	notify(notice: Notice): void;
	destroy(): void;
}

export function create_launcher(
	OPTIONS: LauncherOptions,
	app_config: Config,
	clear_session?: () => Promise<void>
): Launcher {
	const LINKS = OPTIONS.links;
	// Everything the launcher listens to stops when it is destroyed
	const lifetime = new AbortController();
	const signal = lifetime.signal;
	const BLOCKS = OPTIONS.mode === "blocks";
	// Browsers partition IndexedDB by top-level site. A new tab would lose
	// access to the runs saved inside an embedded app (e.g. a Space).
	const runs_target = window.self === window.top ? "_blank" : "_self";

	const MAX_FINISHED = 5;
	const PEEK_MS = 7000;
	const base = OPTIONS.root.replace(/\/+$/, "");
	const api_root = api_root_url(base, app_config.api_prefix);
	const SIDE_KEY = "gradio:launcher-side:" + base;
	const LANGUAGE_KEY = "gradio:launcher-language:" + base;
	let saved_language: string | null = null;
	let initial_side = OPTIONS.position === "bottom-left" ? "left" : "right";
	try {
		if (LINKS.includes("settings"))
			saved_language = localStorage.getItem(LANGUAGE_KEY);
		const saved = localStorage.getItem(SIDE_KEY);
		if (saved === "left" || saved === "right") initial_side = saved;
	} catch (err) {}
	// The client also runs on custom pages without the Blocks i18n runtime.
	const translations: Record<string, typeof locales.en> = locales;
	const languages = Object.keys(translations);
	function resolve_language(code: string): string {
		const base = code.split("-")[0];
		if (languages.includes(code)) return code;
		if (base === "zh") return /Hant|HK|MO|TW/i.test(code) ? "zh-TW" : "zh-CN";
		return languages.includes(base) ? base : "en";
	}
	let language = resolve_language(saved_language ?? navigator.language);
	function menu_labels(code: string) {
		const strings = translations[code];
		return {
			...strings,
			api: app_config.mcp_server ? strings.mcp : strings.api
		};
	}
	let labels = menu_labels(language);
	let change_language: ((language: string) => void) | undefined;
	let clearing = false;
	let clear_failed = false;
	const state = {
		events: new Map<string, Run>(),
		info: null as ApiInfo<ApiData> | null,
		lastRun: null as Run | null,
		unseen: null as "done" | "err" | null,
		offline: !navigator.onLine,
		open: false,
		view: "list" as "list" | "code" | "setup" | "replay" | "details",
		recording: false,
		recorded: [] as Run[],
		codeEvent: null as Run | null,
		tab: "python",
		peek: false,
		peekPending: false,
		side: initial_side, // "right" | "left"
		runsUrl: LINKS.includes("runs")
			? run_history_url(base, app_config.api_prefix)
			: "",
		copied: false
	};

	const completed: Run[] = [];
	let peek_timer: ReturnType<typeof setTimeout> | undefined;

	let notice_id = 0;
	const notices = new Map<number, Notice>();
	const timers = new Map<number, ReturnType<typeof setTimeout>>();

	function dismiss(id: number) {
		clearTimeout(timers.get(id));
		timers.delete(id);
		notices.delete(id);
		render();
	}
	function notify(notice: Notice) {
		if (signal.aborted) return;
		const id = ++notice_id;
		notices.set(id, notice);
		announcement.lang = language;
		announcement.textContent = [notice_title(notice), notice_text(notice)]
			.filter(Boolean)
			.join(". ");
		const duration = notice.duration === undefined ? 10 : notice.duration;
		if (duration)
			timers.set(
				id,
				setTimeout(() => dismiss(id), duration * 1000)
			);
		render();
	}

	function on_join(id: string, api_name: string | null, data?: unknown[]) {
		if (
			state.events.has(id) ||
			(api_name && OPTIONS.exclude?.includes("/" + api_name))
		)
			return;
		state.peek = false;
		const run: Run = { id, api_name, data, status: "queued" };
		state.events.set(id, run);
		// Use only the public, redacted inputs supplied by the client.
		if (state.recording && api_name && data) state.recorded.push(run);
		render();
	}

	function on_message(msg: LauncherMessage) {
		if (!msg || !msg.event_id || !msg.msg) return;
		// Blocks forwards visible notices with sanitized HTML, including
		// component validation failures that have no corresponding run.
		if (!BLOCKS && msg.msg === "log" && msg.visible && msg.level && msg.log) {
			notify({
				type: msg.level,
				title: msg.title,
				message: msg.log,
				duration: msg.duration
			});
			return;
		}
		const ev = state.events.get(msg.event_id);
		if (!ev || ev.status === "done" || ev.status === "failed") return;
		switch (msg.msg) {
			case "cancelled":
				state.events.delete(ev.id);
				break;
			case "estimation":
				if (ev.status === "queued") {
					ev.rank = msg.rank;
					ev.size = msg.queue_size;
				}
				break;
			case "progress": {
				ev.status = "running";
				ev.progress = msg.progress_data?.find(Boolean);
				break;
			}
			case "process_starts":
			case "process_generating":
				ev.status = "running";
				break;
			case "process_completed": {
				const out = msg.output || {};
				if (msg.success === false || out.error) {
					ev.status = "failed";
					ev.error =
						out.visible !== false && out.error
							? String(out.error).replace(/^'([^]+)'$/, "$1")
							: undefined;
					if (!BLOCKS && out.visible && ev.error)
						notify({
							type: "error",
							message: ev.error,
							title: out.title,
							duration: out.duration
						});
					if (!state.open) state.unseen = "err";
				} else {
					ev.status = "done";
					if (ev.data) state.lastRun = ev;
					if (!state.open && ev.data) {
						state.peekPending = true;
						if (state.unseen !== "err") state.unseen = "done";
					}
				}
				break;
			}
			case "broken_connection":
			case "unexpected_error":
				ev.status = "failed";
				ev.error = msg.message;
				if (!state.open) state.unseen = "err";
				break;
			default:
				return;
		}
		if (ev.status === "done" || ev.status === "failed") {
			completed.unshift(ev);
			if (completed.length > MAX_FINISHED)
				state.events.delete(completed.pop()!.id);
		}
		if (state.peekPending && !active().length) {
			state.peekPending = false;
			state.peek = !state.open && state.unseen !== "err";
			clearTimeout(peek_timer);
			if (state.peek)
				peek_timer = setTimeout(() => {
					state.peek = false;
					render();
				}, PEEK_MS);
		}
		render();
	}

	addEventListener("online", () => ((state.offline = false), render()), {
		signal
	});
	addEventListener("offline", () => ((state.offline = true), render()), {
		signal
	});

	// ------------------------------------------------------------------
	// App config and API info
	// ------------------------------------------------------------------
	let info_promise: Promise<void> | undefined;
	const tools = new Map<string, Tool>();
	let has_excluded_tools = false;
	const selected_tools = new Set<string>();
	const expanded_tools = new Set<string>();
	let loading_tools = false;
	let loading = false;
	function load_info() {
		if (info_promise) return info_promise;
		loading = true;
		info_promise = fetch(`${api_root}/${API_INFO_URL}`, { signal })
			.then((r) => (r.ok ? r.json() : null))
			.then((info) => {
				state.info = info;
			})
			.catch(() => {})
			.finally(() => {
				loading = false;
				render();
			});
		if (app_config.mcp_server) {
			loading_tools = true;
			fetch(api_root + "/mcp/schema", { signal })
				.then((r) => (r.ok ? r.json() : []))
				.then((schema: Tool[]) => {
					for (const tool of schema) {
						if (tool.meta.mcp_type !== "tool") continue;
						if (OPTIONS.exclude?.includes("/" + tool.meta.endpoint_name)) {
							has_excluded_tools = true;
							continue;
						}
						tools.set(tool.meta.endpoint_name, tool);
						selected_tools.add(tool.name);
					}
				})
				.catch(() => {})
				.finally(() => {
					loading_tools = false;
					if (state.tab === "mcp" && state.codeEvent?.status === "example") {
						state.codeEvent = first_endpoint();
					}
					render();
				});
		}
		return info_promise;
	}
	function label(ev: Run) {
		return ev.api_name ? "/" + ev.api_name : labels.run;
	}

	// ------------------------------------------------------------------
	// Snippets for a run
	// ------------------------------------------------------------------
	type FileValue = { path: string; url?: string; meta?: { _type?: string } };
	function is_file(v: unknown): v is FileValue {
		if (!v || typeof v !== "object" || !("path" in v)) return false;
		return (
			(v as FileValue).meta?._type === "gradio.FileData" ||
			"url" in v ||
			"orig_name" in v
		);
	}
	const file_url = (v: FileValue) => v.url || api_root + "/file=" + v.path;
	function py(v: unknown): string {
		if (v === null || v === undefined) return "None";
		if (v === true) return "True";
		if (v === false) return "False";
		if (typeof v === "string") return JSON.stringify(v);
		if (typeof v === "number") return String(v);
		if (is_file(v)) return `handle_file(${JSON.stringify(file_url(v))})`;
		if (Array.isArray(v)) {
			const parts = v.map(py);
			return `[${parts.join(", ")}]`;
		}
		const flat = `{${Object.entries(v)
			.map(([k, x]) => `${JSON.stringify(k)}: ${py(x)}`)
			.join(", ")}}`;
		return flat;
	}
	function js(v: unknown): string {
		if (v === undefined) return "null";
		if (typeof v === "string") return JSON.stringify(v);
		if (is_file(v)) return `handle_file(${JSON.stringify(file_url(v))})`;
		if (Array.isArray(v)) return `[${v.map(js).join(", ")}]`;
		if (v && typeof v === "object")
			return `{ ${Object.entries(v)
				.map(([k, x]) => `${JSON.stringify(k)}: ${js(x)}`)
				.join(", ")} }`;
		return JSON.stringify(v);
	}
	function plain(v: unknown): unknown {
		if (typeof v === "string") return v;
		if (is_file(v))
			return { path: file_url(v), meta: { _type: "gradio.FileData" } };
		if (Array.isArray(v)) return v.map(plain);
		if (v && typeof v === "object")
			return Object.fromEntries(
				Object.entries(v).map(([k, x]) => [k, plain(x)])
			);
		return v;
	}

	function params(ev: Run): { name: string | null; value: unknown }[] {
		const ep = state.info?.named_endpoints[label(ev)];
		const values = ev.data ?? [];
		if (!ep) return [];
		const p = ep.parameters || [];
		let vals = values;
		if (values.length !== p.length)
			vals = values.filter((v) => v !== undefined).slice(0, p.length);
		return p.map((param, i) => ({
			name: param.parameter_name || null,
			value: i < vals.length ? vals[i] : (param.example_input ?? null)
		}));
	}
	const target = app_config.space_id || base;
	function mcp_url() {
		if (!selected_tools.size) return "";
		const url = api_root + "/mcp/";
		if (!has_excluded_tools && selected_tools.size === tools.size) return url;
		// The MCP server adds the sanitized Space prefix when reading ?tools=.
		const prefix = app_config.space_id
			? app_config.space_id
					.split("/")
					.pop()!
					.replace(/[^a-zA-Z0-9]/g, "_") + "_"
			: "";
		const names = Array.from(selected_tools, (name) =>
			encodeURIComponent(
				name.startsWith(prefix) ? name.slice(prefix.length) : name
			)
		);
		return url + "?tools=" + names.join(",");
	}
	function snippet(runs: Run[], tab: string) {
		if (
			!runs.length ||
			loading ||
			runs.some((ev) => !state.info?.named_endpoints[label(ev)])
		)
			return null;
		const calls = runs.map((ev) => ({ name: label(ev), ps: params(ev) }));
		const uses_file = calls.some(({ ps }) =>
			ps.some(
				(p) =>
					JSON.stringify(p.value || "").includes("gradio.FileData") ||
					is_file(p.value)
			)
		);
		const lines: string[] = [];
		if (tab === "python")
			lines.push(
				`from gradio_client import Client${uses_file ? ", handle_file" : ""}`,
				"",
				`client = Client(${JSON.stringify(target)})`
			);
		if (tab === "js")
			lines.push(
				`import { Client${uses_file ? ", handle_file" : ""} } from "@gradio/client";`,
				"",
				`const client = await Client.connect(${JSON.stringify(target)});`
			);
		for (const [i, { name, ps }] of calls.entries()) {
			if (i) lines.push("");
			const named = ps.every((p) => p.name);
			const result = calls.length > 1 ? `result${i + 1}` : "result";
			if (tab === "python") {
				lines.push(
					`${result} = client.predict(`,
					...ps.map((p) => `    ${named ? p.name + "=" : ""}${py(p.value)},`),
					`    api_name=${JSON.stringify(name)},`,
					")",
					`print(${result})`
				);
				continue;
			}
			if (tab === "js") {
				const body = named
					? `{\n${ps.map((p) => `  ${p.name}: ${js(p.value)},`).join("\n")}\n}`
					: `[${ps.map((p) => js(p.value)).join(", ")}]`;
				lines.push(
					`const ${result} = await client.predict(${JSON.stringify(name)}, ${body});`,
					`console.log(${result}.data);`
				);
				continue;
			}
			if (!named) return null;
			const args = Object.fromEntries(ps.map((p) => [p.name, plain(p.value)]));
			const quote = (s: string) => "'" + s.replace(/'/g, "'\\''") + "'";
			if (tab === "cli") {
				lines.push(
					`hf-gradio predict ${quote(target)} ${quote(name)} ${quote(JSON.stringify(args))}`
				);
				continue;
			}
			if (tab === "curl") {
				lines.push(
					`curl -s -N -X POST ${quote(api_root + "/call/v2/" + encodeURIComponent(name.slice(1)))} \\`,
					`  -H "Content-Type: application/json" \\`,
					`  -H "Accept: text/event-stream" -d ${quote(JSON.stringify(args))}`
				);
				continue;
			}
			const tool = tools.get(name.slice(1));
			const url = mcp_url();
			if (!tool || !url) return null;
			lines.push(
				`// ${labels.addMcp}`,
				JSON.stringify(
					{
						mcpServers: {
							[target.split("/").pop() || "gradio"]: {
								url
							}
						}
					},
					null,
					2
				)
			);
			if (selected_tools.has(tool.name))
				lines.push(
					"",
					`// ${labels.toolCall}`,
					`${tool.name}(${JSON.stringify(args, null, 2)})`
				);
		}
		return lines.join("\n");
	}

	// ------------------------------------------------------------------
	// UI
	// ------------------------------------------------------------------
	const I = {
		logo: `<svg class="logo" viewBox="0 0 576 576" fill="none"><defs><linearGradient id="la" x1="60" y1="341" x2="429.5" y2="344" gradientUnits="userSpaceOnUse"><stop stop-color="#F9D100"/><stop offset="1" stop-color="#F97700"/></linearGradient><linearGradient id="lb" x1="513.5" y1="231" x2="143.5" y2="231" gradientUnits="userSpaceOnUse"><stop stop-color="#F9D100"/><stop offset="1" stop-color="#F97700"/></linearGradient><linearGradient id="lc" x1="60" y1="344" x2="428.987" y2="341.811" gradientUnits="userSpaceOnUse"><stop stop-color="#F9D100"/><stop offset="1" stop-color="#F97700"/></linearGradient></defs><path d="M287.5 229L86 344.5L287.5 460L489 344.5L287.5 229Z" stroke="url(#la)" stroke-width="59" stroke-linejoin="round"/><path d="M287.5 116L86 231.5L287.5 347L489 231.5L287.5 116Z" stroke="url(#lb)" stroke-width="59" stroke-linejoin="round"/><path d="M86 344L288 229" stroke="url(#lc)" stroke-width="59" stroke-linejoin="bevel"/></svg>`,
		code: `<svg class="i" viewBox="0 0 24 24"><path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/></svg>`,
		history: `<svg class="i" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>`,
		language: `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><ellipse cx="12" cy="12" rx="4.5" ry="10"/><path d="M2 12h20"/></svg>`,
		clear: `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m3 14 10-11a2 2 0 0 1 3 0l5 5a2 2 0 0 1 0 3L11 21H8l-5-5a2 2 0 0 1 0-2ZM8 9l9 9M10 21h11"/></svg>`,
		check: `<svg class="i" viewBox="0 0 24 24" style="stroke-width:2.5"><path d="M20 6 9 17l-5-5"/></svg>`,
		bang: `<svg class="i" viewBox="0 0 24 24" style="stroke-width:3"><path d="M12 6v7"/><path d="M12 18h.01"/></svg>`,
		alert: `<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>`,
		clock: `<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>`,
		x: `<svg class="i" viewBox="0 0 24 24"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>`,
		back: `<svg class="i" viewBox="0 0 24 24"><path d="m15 18-6-6 6-6"/></svg>`,
		copy: `<svg class="i" viewBox="0 0 24 24"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`,
		arrow: `<svg class="i" viewBox="0 0 24 24"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>`,
		move: `<svg class="i move" viewBox="0 0 24 24" aria-hidden="true"><rect x="1.75" y="3.75" width="20.5" height="16.5" rx="2.5"/><rect x="15.4" y="12.25" width="4.6" height="5.5" rx="1" fill="currentColor" stroke="none"/><path d="M12.5 15H5m3-3-3 3 3 3"/></svg>`
	};

	const CSS = `
:host { all: initial; }
* { box-sizing: border-box; }
.root {
  --bg: #ffffff; --panel: #ffffff; --chip: #f4f4f5; --chip-hover: #e4e4e7; --hairline: #e4e4e7;
  --text: #27272a; --text-strong: #18181b; --subdued: #71717a; --faint: #a1a1aa;
  --accent: #f97316; --accent-strong: #ea580c; --accent-soft: #fff7ed; --accent-line: #ffddb3;
  --ok: #16a34a; --err: #dc2626; --code-bg: #fafafa; --code-text: #3f3f46;
  --shadow: 0 1px 2px rgba(0,0,0,.05), 0 10px 30px -8px rgba(24,24,27,.22);
  --scrim: rgba(24,24,27,.3);
  font: 14px/1.4 "Source Sans Pro", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  color: var(--text); -webkit-font-smoothing: antialiased;
}
.root.dark {
  --bg: #0f0f11; --panel: #18181b; --chip: #27272a; --chip-hover: #3f3f46; --hairline: #2e2e33;
  --text: #e4e4e7; --text-strong: #fafafa; --subdued: #a1a1aa; --faint: #71717a;
  --accent-strong: #fb923c; --accent-soft: rgba(249,115,22,.12); --accent-line: rgba(249,115,22,.35);
  --ok: #4ade80; --err: #f87171; --code-bg: #0f0f11; --code-text: #d4d4d8;
  --shadow: 0 1px 2px rgba(0,0,0,.3), 0 14px 36px -8px rgba(0,0,0,.7); --scrim: rgba(0,0,0,.5);
}
code, pre { font-family: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.i { width: 15px; height: 15px; flex: none; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.logo { width: 20px; height: 20px; flex: none; }
button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; }
a { color: inherit; text-decoration: none; }

.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
/* ---- the tab ---- */
.tab {
  position: fixed; right: 0; bottom: 0; z-index: var(--layer-5, 50);
  height: 50px; min-width: 62px; padding: 0 18px 0 19px;
  display: flex; align-items: center; justify-content: center; gap: 9px;
  background: var(--panel); color: var(--text);
  border: 1px solid var(--hairline); border-width: 1px 0 0 1px; border-radius: 12px 0 0 0;
  box-shadow: -6px -6px 18px -10px rgba(24,24,27,.28);
  transition: background .15s;
  white-space: nowrap; font-size: 13px;
}
.tab:hover { background: var(--chip); }
.tab.open { background: var(--chip); }
.tab .logo { width: 25px; height: 25px; }
.tab > .i { width: 18px; height: 18px; }
.tab.off .logo { filter: grayscale(1); opacity: .45; }
.tab.peek { background: var(--accent-soft); color: var(--accent-strong); font-weight: 600; border-color: var(--accent-line); }
.tab.peek code { font-size: 12px; font-weight: 400; }
.tab .sep { width: 1px; height: 18px; background: var(--accent-line); }
.tab .msg { white-space: normal; max-width: calc(100vw - 110px); overflow-wrap: anywhere; line-height: 1.15; }
.tab .msg .i { vertical-align: middle; }
.notice { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--hairline); font-size: 13px; }
.notice .detail { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.notice strong { display: block; font-weight: 600; color: var(--subdued); }
.notice.error strong { color: var(--err); }
.notice.success strong { color: var(--ok); }
.notice.warning strong { color: var(--accent-strong); }
.notice a { text-decoration: underline; }
.notice .dismiss { display: flex; padding: 4px; border-radius: 5px; color: var(--subdued); }
.notice .dismiss:hover { background: var(--chip-hover); color: var(--text); }
.tab.notice { align-items: center; padding: 0 8px 0 12px; border-bottom: 0; max-width: min(360px, calc(100vw - 8px)); }
.tab.notice:hover { background: var(--panel); }
.notice .summary { display: flex; align-items: center; gap: 10px; min-width: 0; text-align: start; height: 100%; }
.notice .summary strong, .notice .summary .detail span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.notice .summary strong { font-size: 12px; }
.bar { position: absolute; top: -1px; left: 11px; right: 0; height: 3px; border-radius: 0 0 2px 2px; background: var(--accent-line); overflow: hidden; }
.bar i { position: absolute; top: 0; bottom: 0; left: 0; background: var(--accent); transition: width .4s; }
.bar.indet i { width: 30%; animation: slide 1.3s ease-in-out infinite; }
.bar.off { background: var(--chip-hover); }
@keyframes slide { from { left: -30%; } to { left: 100%; } }
.badge {
  position: absolute; left: -8px; top: -8px; min-width: 19px; height: 19px; padding: 0 5px;
  border-radius: 10px; background: var(--accent); color: #fff;
  font: 700 11px/19px "Source Sans Pro", ui-sans-serif, system-ui, sans-serif; text-align: center;
  box-shadow: 0 0 0 2px var(--bg); display: flex; align-items: center; justify-content: center;
}
.badge .i { width: 11px; height: 11px; }
.badge.queued { background: var(--panel); color: var(--accent-strong); box-shadow: inset 0 0 0 1.5px var(--accent), 0 0 0 2px var(--bg); }
.badge.done { background: var(--ok); }
.root.dark .badge.done { color: #052e16; }
.badge.err { background: var(--err); }

/* ---- the panel ---- */
.scrim { position: fixed; inset: 0; background: var(--scrim); z-index: var(--layer-5, 50); display: none; }
.pop {
  position: fixed; right: 10px; bottom: 60px; z-index: var(--layer-5, 50);
  width: 316px; max-height: calc(100vh - 80px); overflow: auto;
  background: var(--panel); border: 1px solid var(--hairline); border-radius: 12px;
  box-shadow: var(--shadow); display: flex; flex-direction: column;
}
.pop.enter { animation: rise .16s ease-out; }
.pop.wide { width: 460px; }
@keyframes rise { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
.sec { padding: 10px 12px 6px; border-bottom: 1px solid var(--hairline); }
.sec-h { display: flex; align-items: center; gap: 6px; font: 600 11px/1 "IBM Plex Mono", ui-monospace, monospace; letter-spacing: .08em; text-transform: uppercase; color: var(--subdued); margin-bottom: 4px; }
.sec-h .n { font-family: "Source Sans Pro", ui-sans-serif, system-ui, sans-serif; letter-spacing: 0; min-width: 17px; height: 17px; border-radius: 9px; background: var(--accent); color: #fff; font-size: 11px; display: inline-flex; align-items: center; justify-content: center; padding: 0 5px; }
.sec-h { flex-wrap: wrap; }
.sec-h .all { margin-left: auto; text-transform: none; letter-spacing: 0; font-family: "Source Sans Pro", ui-sans-serif, system-ui, sans-serif; font-size: 12px; color: var(--subdued); }
.sec-h .all:hover { color: var(--text-strong); }
.ev { display: flex; gap: 9px; align-items: flex-start; padding: 6px 0; }
.ev .st { width: 15px; height: 20px; display: flex; align-items: center; color: var(--faint); flex: none; }
.ev .st.ok { color: var(--ok); }
.ev .st.err { color: var(--err); }
.ev .body { flex: 1; min-width: 0; }
.ev .l1 { display: flex; gap: 8px; align-items: baseline; }
.ev code { font-size: 12.5px; color: var(--text-strong); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ev .l2 { font-size: 12.5px; color: var(--subdued); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ev.failed .l2 { color: var(--err); }
.ev .go { font-size: 12.5px; font-weight: 600; color: var(--accent-strong); white-space: nowrap; align-self: center; }
.prog { margin-top: 5px; height: 3px; border-radius: 2px; background: var(--chip); overflow: hidden; position: relative; }
.prog i { position: absolute; inset: 0 auto 0 0; background: var(--accent); border-radius: 2px; transition: width .4s; }
.prog.indet i { width: 30%; animation: slide 1.3s ease-in-out infinite; }
.spin { width: 13px; height: 13px; border-radius: 50%; background: conic-gradient(var(--accent) 0 30%, var(--accent-line) 0); -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 2.5px), #000 calc(100% - 2px)); mask: radial-gradient(farthest-side, transparent calc(100% - 2.5px), #000 calc(100% - 2px)); animation: turn 1s linear infinite; }
@keyframes turn { to { transform: rotate(360deg); } }
.menu { padding: 4px 0; border-bottom: 1px solid var(--hairline); }
.mi { width: 100%; display: flex; align-items: center; gap: 10px; padding: 8px 14px; text-align: left; color: var(--text); }
.mi:hover { background: var(--chip); }
.mi .i { color: var(--subdued); }
.mi .move { width: 19px; height: 19px; margin-inline: -2px; stroke-width: 1.75; }
.language, .endpoint { position: relative; cursor: pointer; }
.language:focus-within, .endpoint:focus-within { outline: 2px solid var(--accent); outline-offset: -2px; }
.language .current { margin-left: auto; font-size: 12px; color: var(--subdued); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.language .current::after, .endpoint::after { content: ""; display: inline-block; width: 5px; height: 5px; margin: 0 2px 3px 8px; border: solid currentColor; border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); }
.language select, .endpoint select { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.root.dark select { color-scheme: dark; }
.mi:disabled { opacity: .6; cursor: wait; }
.foot { display: flex; align-items: center; gap: 7px; padding: 9px 14px; font-size: 12.5px; color: var(--subdued); background: var(--chip); }
.root.dark .foot { background: #141416; }
.foot .logo { width: 15px; height: 15px; }
.foot .r { margin-left: auto; }
.foot:hover { color: var(--text-strong); }
.empty { padding: 12px 14px 4px; font-size: 13px; color: var(--subdued); }

/* code view */
.head { display: flex; align-items: center; gap: 6px; padding: 12px 12px 0; font-weight: 700; color: var(--text-strong); }
.head .x, .head .back { color: var(--faint); display: flex; padding: 2px; border-radius: 5px; }
.head .x { margin-left: auto; }
.head .x:hover, .head .back:hover { color: var(--text-strong); background: var(--chip); }
.pad { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 10px; }
.meta { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--subdued); }
.meta code, .endpoint { display: flex; align-items: center; min-width: 0; color: var(--text-strong); background: var(--chip); padding: 2px 6px; border-radius: 5px; }
.meta code { display: block; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.endpoint code { padding: 0; background: none; }
.endpoint::after { flex: none; }
.endpoint:hover, .more summary:hover { background: var(--chip-hover); }
.source { font-size: 11.5px; overflow-wrap: anywhere; }
.more { position: relative; }
.more summary { display: flex; align-items: center; justify-content: center; list-style: none; cursor: pointer; width: 26px; height: 26px; border-radius: 6px; }
.more summary::-webkit-details-marker { display: none; }
.more .actions { position: absolute; right: 0; top: 100%; z-index: 1; width: max-content; max-width: min(300px, calc(100vw - 32px)); background: var(--panel); margin-top: 3px; padding: 4px; border-radius: 10px; border: 1px solid var(--hairline); box-shadow: var(--shadow); }
.more .mi .i { margin-left: auto; transform: rotate(180deg); }
.more .mi { font-size: 13px; border-radius: 6px; gap: 15px; padding: 8px 10px; }
.more[open] summary { background: var(--chip); color: var(--text-strong); }
.info { gap: 0; padding: 14px 15px 15px; overflow-wrap: anywhere; }
.info .meta { margin-bottom: 8px; }
.info .meta code { font-size: 13px; padding: 3px 7px; white-space: normal; }
.info .intro { margin: 0; color: var(--code-text); font-size: 13px; line-height: 1.5; }
.info .sec-h { margin: 0 0 3px; letter-spacing: .07em; }
.info .section, .tool + .tool { margin-top: 14px; border-top: 1px solid var(--hairline); padding-top: 15px; }
.field { display: flex; align-items: baseline; gap: 4px 9px; flex-wrap: wrap; padding: 9px 0 1px; font-size: 12px; color: var(--subdued); }
.field code, .toolsummary code { color: var(--text-strong); font-size: 12.5px; }
.field .val { margin-left: auto; }
.field .val code { margin-left: 4px; }
.field .typ { font-family: "IBM Plex Mono", ui-monospace, monospace; }
.info .description { font-size: 12.5px; color: var(--subdued); margin-top: 2px; }
.toolsummary { display: flex; align-items: center; gap: 9px; margin-bottom: 7px; }
.toolsummary button { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; text-align: start; }
.toolsummary code { font-weight: 550; }
.toolsummary input { width: 15px; height: 15px; flex: none; margin: 0; cursor: pointer; accent-color: var(--accent); }
.toolsummary .i { margin-left: auto; color: var(--subdued); transform: rotate(-90deg); }
.toolsummary [aria-expanded=false] .i { transform: rotate(180deg); }
.tools .intro { padding-left: 24px; }
.params { margin: 12px 0 0 24px; border-top: 1px solid var(--hairline); padding-top: 12px; }
.url { display: flex; gap: 5px; background: var(--code-bg); align-items: center; border: 1px solid var(--hairline); border-radius: 7px; padding: 7px 7px 7px 9px; font-size: 11.5px; margin-top: 7px; }
.url .copy { padding: 4px 5px; }
.copy:disabled { opacity: .5; cursor: default; }
.tools > .sec-h { justify-content: space-between; margin-bottom: 11px; }
.tools .count { font: 12px system-ui; color: var(--subdued); text-transform: none; letter-spacing: 0; }
.setup { display: grid; grid-template-columns: minmax(0, 1fr); gap: 5px; font-size: 12.5px; color: var(--subdued); }
.setup pre { padding: 6px 8px; margin-bottom: 4px; }
.recording::before { content: ""; width: 8px; height: 8px; background: var(--err); border-radius: 50%; }
.pad > pre { min-height: 100px; }
.tabs { display: flex; gap: 2px; padding: 3px; background: var(--chip); border-radius: 8px; }
.tabs button { flex: 1 1 auto; min-width: 0; display: flex; align-items: center; justify-content: center; gap: 5px; padding: 4px 6px; border-radius: 6px; font-size: 13px; color: var(--subdued); }
.tabs button.on { background: var(--panel); color: var(--text-strong); font-weight: 600; box-shadow: 0 1px 2px rgba(0,0,0,.08); }
.tabs button:hover:not(.on) { background: var(--chip-hover); color: var(--text); }
pre { margin: 0; padding: 12px 14px; max-height: 300px; overflow: auto; background: var(--code-bg); border: 1px solid var(--hairline); border-radius: 8px; font-size: 12px; line-height: 1.6; color: var(--code-text); white-space: pre-wrap; overflow-wrap: anywhere; }
.copy { flex: none; margin-left: auto; display: flex; align-items: center; gap: 4px; padding: 4px 8px; border-radius: 6px; background: var(--panel); border: 1px solid var(--hairline); font-size: 12px; font-weight: 600; color: var(--subdued); }
.copy:hover { color: var(--text-strong); }
.copy.done { color: var(--ok); }
.copy .i { width: 13px; height: 13px; }


/* bottom-left dock */
.root.left .tab { left: 0; right: auto; border-width: 1px 1px 0 0; border-radius: 0 12px 0 0; box-shadow: 6px -6px 18px -10px rgba(24,24,27,.28); }
.root.left .bar { left: 0; right: 11px; }
.root.left .badge { left: auto; right: -8px; }
.root.left .pop { left: 10px; right: auto; }
.root.left .move { transform: scaleX(-1); }

@media (max-width: 640px) {
  /* Blocks reserves room at the end of the page. Follow it when the page scrolls. */
  .root.blocks { position: relative; }
  .root.blocks .tab { position: absolute; bottom: env(safe-area-inset-bottom, 0px); }
  .scrim.show { display: block; }
  .tabs button { font-size: 12px; padding-inline: 3px; }
  .pop, .pop.wide, .root.left .pop, .root.left .pop.wide { left: 0; right: 0; bottom: 0; width: auto; border-radius: 16px 16px 0 0; border-width: 1px 0 0; max-height: 80vh; }
  .tab.open { display: none; }
}
`;

	const host = document.createElement("gradio-launcher");
	const shadow = host.attachShadow({ mode: "open" });
	shadow.innerHTML = `<style>${CSS}</style><div class="root"></div>`;
	// Keep the live region mounted across progress updates and panel changes.
	const announcement = document.createElement("div");
	announcement.className = "sr-only";
	announcement.setAttribute("role", "status");
	shadow.appendChild(announcement);
	const root_el = shadow.querySelector<HTMLElement>(".root")!;
	root_el.classList.toggle("blocks", BLOCKS);
	const mount = () => {
		if (!host.isConnected) document.body.appendChild(host);
		apply_theme();
		apply_side();
	};
	if (document.body) mount();
	else document.addEventListener("DOMContentLoaded", mount, { signal });

	function apply_side() {
		root_el.classList.toggle("left", state.side === "left");
	}

	function apply_theme() {
		const dark = BLOCKS
			? document.body.classList.contains("dark") ||
				document.documentElement.classList.contains("dark")
			: matchMedia("(prefers-color-scheme: dark)").matches;
		root_el.classList.toggle("dark", dark);
	}
	const theme_observer = new MutationObserver(apply_theme);
	theme_observer.observe(document.documentElement, {
		attributes: true,
		subtree: false
	});
	const watch_body = () => {
		theme_observer.observe(document.body, {
			attributes: true,
			attributeFilter: ["class"]
		});
		apply_theme();
	};
	if (document.body) watch_body();
	else document.addEventListener("DOMContentLoaded", watch_body, { signal });
	matchMedia("(prefers-color-scheme: dark)").addEventListener(
		"change",
		apply_theme,
		{ signal }
	);

	// ---- formatting ----
	const entities: Record<string, string> = {
		"&": "&amp;",
		"<": "&lt;",
		">": "&gt;",
		'"': "&quot;"
	};
	const esc = (s: unknown) => String(s).replace(/[&<>"]/g, (c) => entities[c]);
	function progress_text(p?: Progress) {
		if (!p) return null;
		if (p.length != null && p.index != null) {
			const unit = p.unit && p.unit !== "steps" ? ` ${p.unit}` : "";
			return `${p.desc ? p.desc + " · " : ""}${p.index}/${p.length}${unit}`;
		}
		if (p.progress != null)
			return `${p.desc ? p.desc + " · " : ""}${Math.round(p.progress * 100)}%`;
		return p.desc || null;
	}
	function fraction(p?: Progress) {
		if (!p) return null;
		if (p.length && p.index != null) return Math.min(1, p.index / p.length);
		if (p.progress != null) return Math.min(1, p.progress);
		return null;
	}

	const active = () =>
		[...state.events.values()].filter(
			(e) => e.status === "queued" || e.status === "running"
		);
	function notice_text(notice: Notice) {
		if (notice.connectionLost) return labels.lost;
		const text =
			typeof notice.message === "string"
				? notice.message
				: notice.message.textContent || "";
		if (
			text === "An error occurred" ||
			text === "Error raised." ||
			text === "Success." ||
			text === "Info issued." ||
			text === "Warning issued."
		)
			return "";
		return text;
	}

	function notice_title({ title, type, connectionLost }: Notice) {
		return !connectionLost && title && title.toLowerCase() !== type
			? title
			: labels[type];
	}

	function notice_view(id: number, notice: Notice, progress?: string) {
		const { type } = notice;
		const text = notice_text(notice);
		const body = `<strong>${esc(notice_title(notice))}</strong><span data-testid="toast-text" dir="auto">${esc(text)}</span>`;
		const close = `<button class="dismiss" data-testid="toast-close" data-dismiss="${id}" aria-label="${esc(labels.close)}">${I.x}</button>`;
		if (progress !== undefined) {
			return `<div class="tab notice ${esc(type)}" data-testid="toast-body"><button data-act="toggle" class="summary" aria-expanded="false" aria-describedby="notice-summary" aria-label="${esc(labels.launcher)}">${I.logo}<span class="detail" id="notice-summary">${body}</span>${notices.size > 1 ? `<span>+${notices.size - 1}</span>` : ""}</button>${close}${progress}</div>`;
		}
		return `<div class="notice ${esc(type)}" data-testid="toast-body" data-notice="${id}"><div class="detail">${body}</div>${close}</div>`;
	}

	function ev_row(e: Run) {
		if (e.status === "running") {
			const f = fraction(e.progress);
			const txt = progress_text(e.progress) || labels.running;
			return `<div class="ev"><span class="st"><span class="spin"></span></span><div class="body">
        <div class="l1"><code>${esc(label(e))}</code></div>
        <div class="l2">${esc(txt)}</div>
        <div class="prog${f == null ? " indet" : ""}"><i style="width:${f == null ? 30 : Math.round(f * 100)}%"></i></div></div></div>`;
		}
		if (e.status === "queued") {
			const pos =
				e.rank != null
					? `${labels.queued} · ${e.rank + 1}${e.size ? `/${e.size}` : ""}`
					: labels.waiting;
			return `<div class="ev"><span class="st">${I.clock}</span><div class="body">
        <div class="l1"><code>${esc(label(e))}</code></div>
        <div class="l2">${esc(pos)}</div></div></div>`;
		}
		if (e.status === "failed") {
			const reason =
				e.error && notice_text({ type: "error", message: e.error });
			const duplicate = Array.from(notices.values()).some(
				(n) => n.type === "error" && (!reason || notice_text(n) === reason)
			);
			return `<div class="ev failed"><span class="st err">${I.alert}</span><div class="body">
        <div class="l1"><code>${esc(label(e))}</code></div>
        ${duplicate ? "" : `<div class="l2" title="${esc(reason || labels.error)}">${esc(reason || labels.error)}</div>`}</div></div>`;
		}
		return `<div class="ev"><span class="st ok">${I.check}</span><div class="body">
      <div class="l1"><code>${esc(label(e))}</code></div></div>
      ${e.data && e.api_name ? `<button class="go" data-code="${esc(e.id)}">${esc(labels.code)}</button>` : ""}</div>`;
	}

	function list_view(alerts: string) {
		const run = active();
		let html = "";
		if (run.length) {
			html += `<div class="sec"><div class="sec-h">${esc(labels.running)}<span class="n">${run.length}</span></div>${run.map(ev_row).join("")}</div>`;
		}
		if (completed.length) {
			html += `<div class="sec"><div class="sec-h">${esc(labels.finished)}${state.runsUrl ? `<a class="all" href="${esc(state.runsUrl)}" target="${runs_target}">${esc(labels.allRuns)} →</a>` : ""}</div>${completed.map(ev_row).join("")}</div>`;
		}
		if (!html && !notices.size)
			html = `<div class="empty">${esc(labels.empty)}</div>`;
		const menu = [];
		if (LINKS.includes("api"))
			menu.push(
				`<button class="mi" data-act="api">${I.code}${esc(labels.api)}</button>`
			);
		if (state.runsUrl)
			menu.push(
				`<a class="mi" href="${esc(state.runsUrl)}" target="${runs_target}">${I.history}${esc(labels.runs)}</a>`
			);
		if (LINKS.includes("settings")) {
			const choices = Object.entries(translations)
				.map(
					([code, strings]) =>
						`<option value="${code}" lang="${code}"${language === code ? " selected" : ""}>${esc(strings.name)}</option>`
				)
				.join("");
			menu.push(
				`<label class="mi language">${I.language}${esc(labels.language)}<span class="current" aria-hidden="true">${esc(labels.name)}</span><select data-act="language" aria-label="${esc(labels.language)}">${choices}</select></label>`,
				`<button class="mi" data-act="clear" ${clearing ? "disabled" : ""}>${I.clear}${esc(labels.clear)}</button>`
			);
		}
		if (clear_failed)
			menu.push(
				`<div class="empty" role="alert">${esc(labels.clearFailed)}</div>`
			);
		menu.push(
			`<button class="mi" data-act="move">${I.move}${esc(state.side === "left" ? labels.right : labels.left)}</button>`
		);
		html += `<div class="menu">${menu.join("")}</div>`;
		if (LINKS.includes("gradio"))
			html += `<a class="foot" href="https://gradio.app" target="_blank" rel="noreferrer">${I.logo}${esc(labels.gradio)}<span class="r">gradio.app ↗</span></a>`;
		return `<div class="pop">${alerts}${html}</div>`;
	}

	function endpoints() {
		return Object.keys(state.info?.named_endpoints ?? {}).filter(
			(name) => !OPTIONS.exclude?.includes(name)
		);
	}

	function endpoint_view(ev: Run) {
		const names = endpoints();
		const name = label(ev);
		const code = `<code title="${esc(name)}">${esc(name)}</code>`;
		const picker =
			names.length > 1
				? `<label class="endpoint">${code}<select data-act="endpoint" aria-label="${esc(labels.endpoint)}">${names.map((n) => `<option${n === name ? " selected" : ""}>${esc(n)}</option>`).join("")}</select></label>`
				: code;
		return `${picker}<span class="source">${esc(ev.status === "example" ? labels.example : labels.yourRun)}</span>`;
	}

	function code_runs() {
		return state.view === "replay"
			? state.recorded
			: state.codeEvent
				? [state.codeEvent]
				: [];
	}

	function field(
		name: string,
		type: string,
		value: unknown,
		required: boolean,
		description?: string
	) {
		const hint =
			value !== undefined
				? `${esc(labels.defaultValue)} <code>${esc(JSON.stringify(value))}</code>`
				: required
					? esc(labels.required)
					: "";
		return `<div class="field"><code>${esc(name)}</code><span class="typ">${esc(type)}</span><span class="val">${hint}</span></div>
			${description ? `<div class="description">${esc(description)}</div>` : ""}`;
	}

	function endpoint_details(ev: Run) {
		const name = label(ev);
		const ep = state.info?.named_endpoints[name];
		if (!ep) return esc(labels.unavailable);
		const component = (p: ApiData) =>
			[p.label, p.component].filter(Boolean).join(" · ");
		const type = (p: ApiData) => p.python_type?.type || p.type?.type || "";
		const inputs = ep.parameters.map((p) =>
			field(
				p.parameter_name,
				type(p),
				p.parameter_has_default ? p.parameter_default : undefined,
				!p.parameter_has_default,
				component(p)
			)
		);
		const outputs = ep.returns?.map(
			(p) =>
				`<div class="field"><code>${esc(type(p))}</code><span>${esc(component(p))}</span></div>`
		);
		return `<div class="meta"><code>${esc(name)}</code></div>
			${ep.description ? `<p class="intro">${esc(ep.description)}</p>` : ""}
			<div class="section"><div class="sec-h">${esc(labels.inputs)}</div>${inputs.join("") || "—"}</div>
			<div class="section"><div class="sec-h">${esc(labels.returns)}</div>${outputs?.join("") || "—"}</div>`;
	}

	function tool_details(tool: Tool) {
		const { name, description, inputSchema } = tool;
		const expanded = expanded_tools.has(name);
		const inputs = expanded
			? Object.entries(inputSchema?.properties ?? {})
					.map(([key, param]) =>
						field(
							key,
							param.type ?? "",
							param.default,
							inputSchema?.required?.includes(key) ?? false,
							param.description
						)
					)
					.join("")
			: "";
		return `<div class="tool">
			<div class="toolsummary">
				<input type="checkbox" data-tool="${esc(name)}" aria-label="${esc(name)}" ${selected_tools.has(name) ? "checked" : ""}/>
				<button data-expand="${esc(name)}" aria-expanded="${expanded}"><code>${esc(name)}</code>${I.back}</button>
			</div>
			${description ? `<p class="intro">${esc(description)}</p>` : ""}
			${expanded ? `<div class="params"><div class="sec-h">${esc(labels.inputs)}</div>${inputs || "—"}</div>` : ""}
		</div>`;
	}

	function mcp_details() {
		const count = labels.selected
			.replace("{selected}", String(selected_tools.size))
			.replace("{total}", String(tools.size));
		const url = mcp_url();
		const copy = state.copied ? labels.copied : labels.copy;
		return `<div class="tools">
			<div class="sec-h">${esc(labels.availableTools)}<span class="count">${esc(count)}</span></div>
			${Array.from(tools.values(), tool_details).join("")}
		</div>
		<div class="section"><div class="sec-h">${esc(labels.serverUrl)}</div>
			<div class="url"><code>${esc(url || labels.selectTool)}</code>
			<button class="copy" data-act="url" aria-label="${esc(copy)}" title="${esc(copy)}" ${url ? "" : "disabled"}>${state.copied ? I.check : I.copy}</button></div>
		</div>`;
	}

	function code_view(alerts: string) {
		const setup = state.view === "setup";
		const replay = state.view === "replay";
		const details = state.view === "details";
		const ev = state.codeEvent;
		const has_tool = !replay && ev?.api_name && tools.has(ev.api_name);
		if (state.tab === "mcp" && !has_tool && !loading && !loading_tools)
			state.tab = "python";
		const mcp = state.tab === "mcp";
		const title = details
			? mcp
				? labels.mcpTools
				: labels.endpointDetails
			: setup
				? labels.setup
				: replay
					? labels.recorded
					: labels.codeTitle;
		const header = `<div class="head"><button class="back" data-act="back" title="${esc(labels.back)}">${I.back}</button>${esc(title)}<button class="x" data-act="close" title="${esc(labels.close)}">${I.x}</button></div>`;
		const panel = (body: string) =>
			`<div class="pop wide">${alerts}${header}<div class="pad${details ? " info" : ""}">${body}</div></div>`;
		if (setup) {
			const commands = [
				["Python", "pip install gradio_client"],
				["JavaScript", "npm install @gradio/client"],
				["CLI", "pip install hf-gradio"]
			];
			if (app_config.space_id)
				commands.push([
					`${labels.skill} (Codex)`,
					`gradio skills add ${app_config.space_id} --codex`
				]);
			return panel(`<div class="setup">${commands.map(([name, cmd]) => `<span>${name}</span><pre>${esc(cmd)}</pre>`).join("")}
			${app_config.space_id ? `<span>${esc(labels.token).replace("{token}", "<code>token</code>")}</span>` : ""}</div>`);
		}
		if (!replay && !ev)
			return panel(
				`<div role="status">${esc(loading ? labels.loading : state.info ? labels.noEndpoints : labels.unavailable)}</div>`
			);
		if (details && ev) return panel(mcp ? mcp_details() : endpoint_details(ev));
		const tabs = [
			["python", "Python"],
			["js", "JavaScript"],
			["curl", "cURL"],
			["cli", "CLI"]
		];
		if (has_tool) tabs.push(["mcp", "MCP"]);
		const runs = code_runs();
		const text = snippet(runs, state.tab);
		const meta = replay
			? `<span>${esc(labels.calls)} · ${runs.length}</span>`
			: endpoint_view(ev!);
		return panel(`<div class="meta">${meta}
			<button ${text ? "" : "disabled"} class="copy${state.copied ? " done" : ""}" data-act="copy">${state.copied ? I.check + esc(labels.copied) : I.copy + esc(labels.copy)}</button>
			<details class="more"><summary title="${esc(labels.more)}" aria-label="${esc(labels.more)}"><svg class="i" viewBox="0 0 24 24"><path stroke-width="4" d="M4 12h.01M12 12h.01M20 12h.01"/></svg></summary>
			<div class="actions">
				${!replay && ev && (!mcp || has_tool) && state.info?.named_endpoints[label(ev)] ? `<button class="mi" data-act="details">${esc(mcp ? labels.viewTools : labels.viewEndpoint)}${I.back}</button>` : ""}
				<button class="mi" data-act="setup">${esc(labels.setup)}</button>
				<button class="mi" data-act="markdown" ${text ? "" : "disabled"}>${esc(labels.markdown)}</button>
				${LINKS.includes("api") ? `<button class="mi" data-act="record">${esc(labels.record)}</button>` : ""}
			</div></details></div>
			<div class="tabs">
				${tabs.map(([k, l]) => `<button data-tab="${k}" class="${k === state.tab ? "on" : ""}" aria-pressed="${k === state.tab}">${l}</button>`).join("")}
			</div>
			<pre>${esc(text ?? (loading || (state.tab === "mcp" && loading_tools) ? labels.loading : mcp && !selected_tools.size ? labels.selectTool : labels.unavailable))}</pre>`);
	}

	function tab_html() {
		if (state.recording)
			return `<button class="tab recording" data-act="stop">${esc(labels.stop)} · ${state.recorded.length}</button>`;
		const run = active();
		const running = run.filter((e) => e.status === "running");
		const cls = ["tab"];
		if (state.open) cls.push("open");
		if (state.offline) cls.push("off");
		// The peek waits until nothing else is in progress, and gives way to a failure.
		const peek =
			!state.open &&
			!run.length &&
			!notices.size &&
			state.unseen !== "err" &&
			state.peek &&
			state.lastRun;
		let inner = state.open ? I.x : I.logo;
		if (peek) {
			cls.push("peek");
			const hint = esc(labels.peek).replace(
				"{endpoint}",
				() => `<code dir="ltr">${esc(label(peek))}</code>`
			);
			const message = `<span class="msg" id="peek" aria-hidden="true">${hint} ${I.arrow}</span>`;
			const sep = '<span class="sep"></span>';
			inner =
				state.side === "left" ? I.logo + sep + message : message + sep + I.logo;
		}
		let extra = "";
		if (state.offline) extra += `<span class="bar off"></span>`;
		else if (running.length && !peek) {
			const fs = running
				.map((e) => fraction(e.progress))
				.filter((f) => f != null);
			extra += fs.length
				? `<span class="bar"><i style="width:${Math.round(Math.min(...fs) * 100)}%"></i></span>`
				: `<span class="bar indet"><i></i></span>`;
		}
		if (!state.open && notices.size) {
			const [id, notice] = Array.from(notices).pop()!;
			return notice_view(id, notice, extra);
		}
		if (state.unseen === "err" && !state.open)
			extra += `<span class="badge err">${I.bang}</span>`;
		else if (run.length)
			extra += `<span aria-hidden="true" class="badge${running.length ? "" : " queued"}">${run.length}</span>`;
		else if (state.unseen === "done" && !state.open && !peek)
			extra += `<span class="badge done">${I.check}</span>`;
		const title = run.length
			? `${labels.running} · ${run.length}`
			: labels.launcher;
		return `<button class="${cls.join(" ")}" data-act="${peek ? "peek" : "toggle"}" title="${esc(title)}" ${peek ? 'aria-describedby="peek"' : ""} aria-expanded="${state.open}"><span class="sr-only">${esc(title)}</span>${inner}${extra}</button>`;
	}

	let scheduled = false;
	let last_html = "";
	function render() {
		if (scheduled || signal.aborted) return;
		scheduled = true;
		requestAnimationFrame(() => {
			scheduled = false;
			if (signal.aborted) return;
			const alerts = state.open
				? Array.from(notices, ([id, n]) => notice_view(id, n))
						.reverse()
						.join("")
				: "";
			const pop = state.open
				? state.view === "list"
					? list_view(alerts)
					: code_view(alerts)
				: "";
			root_el.lang = language;
			const html = `<div class="scrim${state.open ? " show" : ""}" data-act="close"></div>${pop}${tab_html()}`;
			if (html === last_html) return;
			last_html = html;
			// Keep the one-time animation out of the markup comparison.
			const opening = state.open && !root_el.querySelector(".pop");
			const focused = shadow.activeElement;
			const scroll =
				state.view === "details"
					? root_el.querySelector(".info")?.parentElement?.scrollTop
					: 0;
			root_el.innerHTML = html;
			// Clone sanitized nodes instead of interpolating app HTML into the controls.
			for (const el of root_el.querySelectorAll<HTMLElement>(
				".pop > [data-notice]"
			)) {
				const notice = notices.get(Number(el.dataset.notice));
				if (
					notice &&
					!notice.connectionLost &&
					typeof notice.message !== "string" &&
					notice_text(notice)
				) {
					el.querySelector('[data-testid="toast-text"]')?.replaceChildren(
						notice.message.cloneNode(true)
					);
				}
			}
			const panel = root_el.querySelector(".pop");
			if (opening) panel?.classList.add("enter");
			if (panel && scroll) panel.scrollTop = scroll;
			// Status updates replace the markup, including the focused control.
			if (focused) {
				const key = [
					"data-tab",
					"data-code",
					"data-act",
					"data-tool",
					"data-expand",
					"href"
				].find((attr) => focused.hasAttribute(attr));
				const selector =
					key &&
					`${focused.localName}[${key}="${window.CSS.escape(focused.getAttribute(key)!)}"]`;
				(
					(selector && root_el.querySelector<HTMLElement>(selector)) ||
					root_el.querySelector<HTMLElement>("button.tab, .tab .summary")
				)?.focus({ preventScroll: true });
			}
		});
	}

	function endpoint_event(name: string): Run | null {
		const endpoint = state.info?.named_endpoints[name];
		if (!endpoint) return null;
		const recent = completed.find(
			(run) => run.status === "done" && run.data && label(run) === name
		);
		return (
			recent ?? {
				id: "example",
				api_name: name.slice(1),
				data: endpoint.parameters.map((p) => p.example_input ?? null),
				status: "example"
			}
		);
	}

	function first_endpoint() {
		const names = endpoints();
		const name =
			state.tab === "mcp"
				? (names.find((name) => tools.has(name.slice(1))) ?? names[0])
				: names[0];
		return name ? endpoint_event(name) : null;
	}

	function open_code(ev: Run | null) {
		state.view = "code";
		state.open = true;
		state.peek = false;
		state.unseen = null;
		state.copied = false;
		state.codeEvent = ev;
		load_info().then(() => {
			if (
				state.open &&
				state.info &&
				(!state.codeEvent ||
					!state.info.named_endpoints[label(state.codeEvent)])
			) {
				state.codeEvent = first_endpoint();
				render();
			}
		});
		render();
	}

	function close_panel() {
		state.open = false;
		state.recorded = [];
		const url = new URL(location.href);
		if (LINKS.includes("api") && url.searchParams.get("view") === "api") {
			url.searchParams.delete("view");
			url.searchParams.delete("lang");
			history.replaceState(history.state, "", url);
		}
	}

	root_el.addEventListener("change", (e) => {
		const select = e.target;
		if (!(select instanceof HTMLElement) || select.closest("[data-notice]"))
			return;
		if (select instanceof HTMLInputElement && select.dataset.tool) {
			if (select.checked) selected_tools.add(select.dataset.tool);
			else selected_tools.delete(select.dataset.tool);
			state.copied = false;
			render();
			return;
		}
		if (!(select instanceof HTMLSelectElement)) return;
		if (select.dataset.act === "endpoint") {
			state.codeEvent = endpoint_event(select.value);
			state.copied = false;
			render();
			return;
		}
		if (select.dataset.act !== "language") return;
		language = resolve_language(select.value);
		labels = menu_labels(language);
		try {
			localStorage.setItem(LANGUAGE_KEY, language);
		} catch {}
		change_language?.(language);
		render();
	});
	root_el.addEventListener("click", async (e) => {
		if (!(e.target instanceof Element)) return;
		if (e.target.closest("[data-notice] .detail")) return;
		const el = e.target.closest<HTMLElement>(
			"[data-act], [data-tab], [data-code], [data-dismiss], [data-expand]"
		);
		const more = root_el.querySelector<HTMLDetailsElement>(".more[open]");
		if (more && !e.target.closest("summary")) more.open = false;
		// Native pickers only need a render on change.
		if (!el || el instanceof HTMLSelectElement) return;
		const act = el.dataset.act;
		if (el.dataset.dismiss) {
			dismiss(Number(el.dataset.dismiss));
		} else if (el.dataset.expand) {
			const name = el.dataset.expand;
			if (!expanded_tools.delete(name)) expanded_tools.add(name);
		} else if (el.dataset.code) {
			open_code(state.events.get(el.dataset.code) ?? null);
		} else if (el.dataset.tab) {
			state.tab = el.dataset.tab;
			state.copied = false;
		} else if (act === "toggle") {
			if (state.open) close_panel();
			else {
				state.open = true;
				state.view = "list";
				state.peek = false;
				state.unseen = null;
				state.peekPending = false;
			}
		} else if (act === "peek" || act === "api") {
			open_code(state.lastRun);
		} else if (act === "close") {
			close_panel();
		} else if (act === "back") {
			state.view =
				state.view === "setup" || state.view === "details"
					? state.recorded.length
						? "replay"
						: "code"
					: "list";
			state.copied = false;
			if (state.view === "list") state.recorded = [];
		} else if (act === "details") {
			state.copied = false;
			state.view = "details";
			expanded_tools.clear();
			const current = state.codeEvent?.api_name;
			const tool = current && tools.get(current);
			if (tool) expanded_tools.add(tool.name);
		} else if (act === "setup") {
			state.view = "setup";
		} else if (act === "record") {
			close_panel();
			state.recording = true;
		} else if (act === "stop") {
			state.recording = false;
			open_code(state.lastRun);
			if (state.recorded.length) state.view = "replay";
		} else if (act === "copy" || act === "markdown" || act === "url") {
			const text = act === "url" ? mcp_url() : snippet(code_runs(), state.tab);
			if (!text) return;
			const lang =
				state.tab === "curl" || state.tab === "cli"
					? "bash"
					: state.tab === "mcp"
						? ""
						: state.tab;
			try {
				await navigator.clipboard.writeText(
					act === "markdown" ? `\`\`\`${lang}\n${text}\n\`\`\`` : text
				);
			} catch (err) {
				return;
			}
			state.copied = true;
			setTimeout(() => ((state.copied = false), render()), 1600);
		} else if (act === "clear" && !clearing) {
			clearing = true;
			clear_failed = false;
			render();
			try {
				await clear_session?.();
				window.location.reload();
			} catch {
				clear_failed = true;
				clearing = false;
				render();
			}
		} else if (act === "move") {
			state.side = state.side === "left" ? "right" : "left";
			try {
				localStorage.setItem(SIDE_KEY, state.side);
			} catch (err) {}
			apply_side();
		}
		render();
	});
	document.addEventListener(
		"keydown",
		(e) => {
			if (e.key === "Escape" && state.open) {
				const more = root_el.querySelector<HTMLDetailsElement>(".more[open]");
				if (more) {
					more.open = false;
					more.querySelector("summary")?.focus();
					return;
				}
				close_panel();
				render();
			}
		},
		{ signal }
	);
	document.addEventListener(
		"click",
		(e) => {
			if (state.open && !e.composedPath().includes(host)) {
				close_panel();
				render();
			}
		},
		{ signal }
	);

	const query = new URLSearchParams(location.search);
	if (LINKS.includes("api") && query.get("view") === "api") {
		const lang = query.get("lang");
		if (lang === "javascript") state.tab = "js";
		if (lang === "bash") state.tab = "curl";
		if (lang === "mcp" || lang === "cli") state.tab = lang;
		open_code(null);
		if (lang === "skill") state.view = "setup";
	}
	render();

	return {
		join: on_join,
		notify,
		message: on_message,
		set_labels(next, on_change) {
			// Restore the saved choice once, then follow the app’s locale.
			if (!change_language && saved_language && language !== next.locale) {
				on_change(language);
			} else {
				language = resolve_language(next.locale);
				labels = {
					...menu_labels(language),
					api: next.api,
					code: next.code,
					gradio: next.gradio
				};
			}
			change_language = on_change;
			render();
		},
		destroy() {
			lifetime.abort();
			for (const timer of timers.values()) clearTimeout(timer);
			timers.clear();
			notices.clear();
			theme_observer.disconnect();
			clearTimeout(peek_timer);
			host.remove();
		}
	};
}
