import { afterEach, describe, expect, test, vi } from "vitest";

import type { Config } from "../types";
import {
	launcher_options,
	mount_launcher,
	report_launcher_join,
	report_launcher_message
} from "../utils/launcher";

const in_browser = typeof window !== "undefined";
type W = Record<string, any>;

function app_config(overrides: Partial<Config> = {}): Config {
	return {
		mode: "server",
		root: in_browser ? window.location.origin : "http://localhost:7860",
		footer_links: ["api", "gradio", "runs"],
		run_history: true,
		dependencies: [],
		components: [],
		...overrides
	} as unknown as Config;
}

describe("launcher_options", () => {
	test("shows the links the app's kind supports", () => {
		const links = ["api", "gradio", "settings", "runs"];
		expect(
			launcher_options(app_config({ mode: "blocks", footer_links: links }))
				?.links
		).toEqual(links);
		expect(
			launcher_options(app_config({ footer_links: links }))?.links
		).toEqual(["api", "gradio", "runs"]);
		expect(
			launcher_options(app_config({ footer_links: links, run_history: false }))
				?.links
		).toEqual(["api", "gradio"]);
	});

	test("is null when the app has no links for it", () => {
		expect(launcher_options(app_config({ footer_links: [] }))).toBeNull();
		expect(
			launcher_options(app_config({ footer_links: ["settings"] }))
		).toBeNull();
		expect(
			launcher_options(
				app_config({ footer_links: ["runs"], run_history: false })
			)
		).toBeNull();
	});
});

describe.skipIf(!in_browser)("launcher in a browser", () => {
	const launchers = (): NodeListOf<Element> =>
		document.querySelectorAll("gradio-launcher");
	const shown = (): Promise<void> =>
		vi.waitFor(() => expect(launchers()).toHaveLength(1));

	afterEach(() => {
		const w = window as unknown as W;
		w.__gradio_launcher?.launcher?.destroy();
		delete w.__gradio_launcher;
		launchers().forEach((el) => el.remove());
	});

	test("shows the launcher on a gr.Server or Blocks app's own page, without a <script> tag", async () => {
		const scripts = document.scripts.length;
		expect(mount_launcher(app_config())).toBe(true);
		expect(mount_launcher(app_config())).toBe(true);
		await shown();
		expect(document.scripts.length).toBe(scripts);

		(window as unknown as W).__gradio_launcher.launcher.destroy();
		delete (window as unknown as W).__gradio_launcher;
		expect(launchers()).toHaveLength(0);
		expect(mount_launcher(app_config({ mode: "blocks" }))).toBe(true);
		await shown();
	});

	test("leaves other sites and apps without links alone", async () => {
		expect(
			mount_launcher(app_config({ root: "https://someone-else.hf.space" }))
		).toBe(false);
		expect(mount_launcher(app_config({ footer_links: [] }))).toBe(false);
		expect(mount_launcher(app_config({ footer_links: ["settings"] }))).toBe(
			false
		);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		await new Promise((r) => setTimeout(r, 50));
		expect(launchers()).toHaveLength(0);
		expect((window as unknown as W).__gradio_launcher.queue).toEqual([]);
	});

	test("events reported while it loads reach it", async () => {
		mount_launcher(app_config());
		report_launcher_join(
			window.location.origin,
			{ fn_index: 0, data: ["hi"], session_hash: "s" },
			"a"
		);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		await shown();
		const tab = (): string | undefined =>
			launchers()[0].shadowRoot?.querySelector<HTMLElement>(".tab")?.title;
		await vi.waitFor(() => expect(tab()).toBe("1 event in progress"));
		report_launcher_message({
			msg: "process_completed",
			event_id: "a",
			success: true,
			output: { data: ["HI"] }
		});
		await vi.waitFor(() => expect(tab()).toBe("Gradio"));
	});

	test("launcher: false removes it and keeps it off the page", async () => {
		mount_launcher(app_config());
		await shown();
		expect(mount_launcher(app_config(), false)).toBe(false);
		expect(launchers()).toHaveLength(0);
		expect(mount_launcher(app_config())).toBe(false);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		await new Promise((r) => setTimeout(r, 50));
		expect(launchers()).toHaveLength(0);
	});

	test("launcher: false before it loads keeps it from appearing", async () => {
		mount_launcher(app_config());
		mount_launcher(app_config(), false);
		await new Promise((r) => setTimeout(r, 200));
		expect(launchers()).toHaveLength(0);
	});

	test("launcher: false for another site does not affect this page", async () => {
		mount_launcher(
			app_config({ root: "https://someone-else.hf.space" }),
			false
		);
		expect(mount_launcher(app_config())).toBe(true);
		await shown();
	});
});

describe.skipIf(in_browser)("launcher outside a browser", () => {
	test("does nothing", () => {
		expect(mount_launcher(app_config())).toBe(false);
		expect(() =>
			report_launcher_message({ msg: "process_starts", event_id: "a" })
		).not.toThrow();
	});
});
