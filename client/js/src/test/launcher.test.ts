import { afterEach, describe, expect, test, vi } from "vitest";

import type { Config } from "../types";
import {
	mount_launcher,
	report_launcher_join,
	report_launcher_message
} from "../utils/launcher";

const in_browser = typeof window !== "undefined";
type W = Record<string, any>;

function server_config(overrides: Partial<Config> = {}): Config {
	return {
		mode: "server",
		root: in_browser ? window.location.origin : "http://localhost:7860",
		footer_links: ["api", "gradio", "settings", "runs"],
		...overrides
	} as Config;
}

function launcher_scripts(): HTMLScriptElement[] {
	return [...document.querySelectorAll("script")].filter((s) =>
		s.src.endsWith("/gradio_api/launcher.js")
	);
}

describe.skipIf(!in_browser)("launcher in a browser", () => {
	afterEach(() => {
		const w = window as unknown as W;
		launcher_scripts().forEach((s) => s.remove());
		for (const key of [
			"__gradio_launcher",
			"__gradio_launcher_queue",
			"__gradio_launcher_loaded",
			"__GRADIO_LAUNCHER__",
			"__GRADIO_LAUNCHER_DISABLED__"
		])
			delete w[key];
	});

	test("loads the launcher on a gr.Server app's own page", () => {
		mount_launcher(server_config());
		expect(launcher_scripts()).toHaveLength(1);
		mount_launcher(server_config());
		expect(launcher_scripts()).toHaveLength(1);
	});

	test("leaves Blocks pages, other sites and apps without a launcher alone", () => {
		mount_launcher(server_config({ mode: "blocks" }));
		mount_launcher(server_config({ root: "https://someone-else.hf.space" }));
		mount_launcher(server_config({ footer_links: [] }));
		mount_launcher(server_config({ footer_links: ["settings"] }));
		expect(launcher_scripts()).toHaveLength(0);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		expect((window as unknown as W).__gradio_launcher_queue).toBeUndefined();
	});

	test("queues events until the launcher loads, then reports them directly", () => {
		const w = window as unknown as W;
		mount_launcher(server_config());
		const body = { fn_index: 0, data: ["hi"], session_hash: "s" };
		report_launcher_join("http://app/", body, "a");
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		expect(w.__gradio_launcher_queue).toEqual([
			["join", "http://app/", body, "a"],
			["message", { msg: "process_starts", event_id: "a" }]
		]);

		const launcher = { join: vi.fn(), message: vi.fn(), destroy: vi.fn() };
		w.__gradio_launcher = launcher;
		report_launcher_message({ msg: "process_completed", event_id: "a" });
		expect(launcher.message).toHaveBeenCalledWith({
			msg: "process_completed",
			event_id: "a"
		});
	});

	test("launcher: false removes a launcher the server added", () => {
		const w = window as unknown as W;
		const launcher = { join: vi.fn(), message: vi.fn(), destroy: vi.fn() };
		w.__gradio_launcher = launcher;
		mount_launcher(server_config(), false);
		expect(launcher.destroy).toHaveBeenCalled();
		expect(w.__GRADIO_LAUNCHER_DISABLED__).toBe(true);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		expect(launcher.message).not.toHaveBeenCalled();
		delete w.__GRADIO_LAUNCHER_DISABLED__;
		delete w.__gradio_launcher;
		mount_launcher(server_config(), false);
		mount_launcher(server_config());
		expect(launcher_scripts()).toHaveLength(0);
	});

	test("launcher: false does not remove an unrelated launcher", () => {
		const w = window as unknown as W;
		const launcher = { join: vi.fn(), message: vi.fn(), destroy: vi.fn() };
		w.__gradio_launcher = launcher;

		mount_launcher(server_config({ mode: "blocks" }), false);
		mount_launcher(
			server_config({ root: "https://someone-else.hf.space" }),
			false
		);

		expect(launcher.destroy).not.toHaveBeenCalled();
		expect(w.__GRADIO_LAUNCHER_DISABLED__).toBeUndefined();
	});
});

describe.skipIf(in_browser)("launcher outside a browser", () => {
	test("does nothing", () => {
		expect(() => {
			mount_launcher(server_config());
			report_launcher_message({ msg: "process_starts", event_id: "a" });
		}).not.toThrow();
	});
});
