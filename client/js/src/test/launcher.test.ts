import { afterEach, describe, expect, test, vi } from "vitest";

import locales from "../launcher/locales.json";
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

test("each launcher locale has the full set of strings and placeholders", () => {
	for (const strings of Object.values(locales)) {
		expect(Object.keys(strings).sort()).toEqual(Object.keys(locales.en).sort());
		expect(Object.values(strings).every((s) => s.trim())).toBe(true);
		expect(strings.peek.split("{endpoint}")).toHaveLength(2);
		expect(strings.selected.split("{selected}")).toHaveLength(2);
		expect(strings.selected.split("{total}")).toHaveLength(2);
		expect(strings.token.split("{token}")).toHaveLength(2);
	}
});

describe("launcher_options", () => {
	test("uses the same menu on server and Blocks pages", () => {
		const links = ["api", "gradio", "settings", "runs"];
		expect(
			launcher_options(app_config({ mode: "blocks", footer_links: links }))
				?.links
		).toEqual(links);
		expect(
			launcher_options(app_config({ footer_links: links }))?.links
		).toEqual(links);
		expect(
			launcher_options(app_config({ footer_links: links, run_history: false }))
				?.links
		).toEqual(["api", "gradio", "settings"]);
	});

	test("is null when the app has no links for it", () => {
		expect(launcher_options(app_config({ footer_links: [] }))).toBeNull();
		expect(
			launcher_options(app_config({ footer_links: ["unknown"] }))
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
		localStorage.removeItem("gradio:launcher-side:" + location.origin);
		localStorage.removeItem("gradio:launcher-language:" + location.origin);
		vi.restoreAllMocks();
	});

	test("shows the launcher on a gr.Server or Blocks app's own page, without a <script> tag", async () => {
		const scripts = document.scripts.length;
		expect(mount_launcher(app_config())).not.toBeNull();
		expect(mount_launcher(app_config())).not.toBeNull();
		await shown();
		expect(document.scripts.length).toBe(scripts);

		(window as unknown as W).__gradio_launcher.launcher.destroy();
		delete (window as unknown as W).__gradio_launcher;
		expect(launchers()).toHaveLength(0);
		expect(mount_launcher(app_config({ mode: "blocks" }))).not.toBeNull();
		await shown();
	});

	test("leaves other sites and apps without links alone", async () => {
		expect(
			mount_launcher(app_config({ root: "https://someone-else.hf.space" }))
		).toBeNull();
		expect(mount_launcher(app_config({ footer_links: [] }))).toBeNull();
		expect(
			mount_launcher(app_config({ footer_links: ["unknown"] }))
		).toBeNull();
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		await new Promise((r) => setTimeout(r, 50));
		expect(launchers()).toHaveLength(0);
		expect((window as unknown as W).__gradio_launcher.queue).toEqual([]);
	});

	test("events reported while it loads reach it", async () => {
		mount_launcher(
			app_config({
				dependencies: [
					{ id: 0, api_name: "greet", api_visibility: "public", targets: [] }
				] as any
			})
		);
		report_launcher_join(
			window.location.origin,
			{ fn_index: 0, data: ["hi"] },
			"a"
		);
		report_launcher_message({ msg: "process_starts", event_id: "a" });
		await shown();
		const tab = (): string | undefined =>
			launchers()[0].shadowRoot?.querySelector<HTMLElement>(".tab")?.title;
		await vi.waitFor(() => expect(tab()).toBe("Running · 1"));
		report_launcher_message({
			msg: "process_completed",
			event_id: "a",
			success: true,
			output: { data: ["HI"] }
		});
		await vi.waitFor(() => expect(tab()).toBe("Gradio launcher"));
	});

	test("ignores excluded server endpoints and events from a second app", async () => {
		const config = app_config({
			dependencies: [
				{ id: 0, api_name: "whoami", api_visibility: "public", targets: [] },
				{ id: 1, api_name: "greet", api_visibility: "public", targets: [] }
			] as any
		});
		mount_launcher(config, { exclude: ["/whoami"] });
		const other = location.origin + "/second";
		expect(mount_launcher({ ...config, root: other })).toBeNull();
		await shown();
		const shadow = launchers()[0].shadowRoot!;
		for (const [root, fn_index] of [
			[location.origin, 0],
			[other, 1]
		] as const) {
			report_launcher_join(root, { fn_index, data: [] }, root);
			report_launcher_message({
				msg: "process_completed",
				event_id: root,
				success: false
			});
		}
		await new Promise(requestAnimationFrame);
		expect(shadow.querySelector(".badge")).toBeNull();
		shadow.querySelector<HTMLButtonElement>(".tab")!.click();
		await vi.waitFor(() => expect(shadow.querySelector(".pop")).not.toBeNull());
		expect(shadow.querySelector(".ev")).toBeNull();
		report_launcher_join(location.origin, { fn_index: 1, data: [] }, "greet");
		await vi.waitFor(() =>
			expect(shadow.querySelector(".ev")?.textContent).toContain("/greet")
		);
	});

	test("a client opting out does not disable other clients, in either order", async () => {
		expect(mount_launcher(app_config(), false)).toBeNull();
		const ready = mount_launcher(app_config());
		expect(mount_launcher(app_config(), false)).toBeNull();
		await shown();
		expect(mount_launcher(app_config(), false)).toBeNull();
		expect(mount_launcher(app_config())).toBe(ready);
		expect(launchers()).toHaveLength(1);
	});

	test("launcher: false for another site does not affect this page", async () => {
		mount_launcher(
			app_config({ root: "https://someone-else.hf.space" }),
			false
		);
		expect(mount_launcher(app_config())).not.toBeNull();
		await shown();
	});

	test("only public endpoints are offered as code or slide out", async () => {
		mount_launcher(
			app_config({
				mode: "blocks",
				dependencies: [
					{
						id: 0,
						api_name: "lambda_1",
						api_visibility: "undocumented",
						inputs: [],
						outputs: [],
						targets: [[1, "click"]],
						show_progress: "full"
					},
					{
						id: 1,
						api_name: "secret_ep",
						api_visibility: "private",
						inputs: [],
						outputs: [],
						targets: [[2, "click"]],
						show_progress: "full"
					},
					{
						id: 2,
						api_name: "public_ep",
						api_visibility: "public",
						inputs: [],
						outputs: [],
						targets: [[3, "click"]],
						show_progress: "full"
					}
				] as any
			})
		);
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;

		for (const [id, fn_index] of [
			["u1", 0],
			["p1", 1]
		] as const) {
			report_launcher_join(window.location.origin, { fn_index, data: [] }, id);
			await vi.waitFor(() =>
				expect(shadow().querySelector("button")?.title).toBe("Running · 1")
			);
			report_launcher_message({
				msg: "process_completed",
				event_id: id,
				success: true,
				output: { data: [] }
			});
		}
		await new Promise(requestAnimationFrame);
		expect(shadow().querySelector(".badge")).toBeNull();
		expect(shadow().querySelector(".tab.peek")).toBeNull();

		// Open panel: neither undocumented nor private should have a Code button
		shadow().querySelector<HTMLButtonElement>(".tab")!.click();
		await vi.waitFor(() =>
			expect(shadow().querySelector(".pop")).not.toBeNull()
		);

		expect(shadow().querySelector("[data-code]")).toBeNull();
		expect(shadow().querySelectorAll(".ev")).toHaveLength(2);
		expect(shadow().textContent).not.toContain("secret_ep");
		expect(shadow().textContent).not.toContain("lambda_1");

		// Close panel, then run the public endpoint: it should slide out
		shadow().querySelector<HTMLButtonElement>(".tab")!.click();
		await vi.waitFor(() => expect(shadow().querySelector(".pop")).toBeNull());
		report_launcher_join(
			window.location.origin,
			{ fn_index: 2, data: [] },
			"pub1"
		);
		report_launcher_message({
			msg: "process_completed",
			event_id: "pub1",
			success: true,
			output: { data: [] }
		});
		await vi.waitFor(() =>
			expect(shadow().querySelector(".tab.peek")?.textContent).toContain(
				"/public_ep"
			)
		);
	});

	test.each([
		["/custom/api/", "/custom/api"],
		["", ""]
	])(
		"uses the configured API prefix %j under a mounted app",
		async (api_prefix, expected) => {
			const base = location.origin + "/mounted";
			const api = base + expected;
			const fetch = vi
				.spyOn(window, "fetch")
				.mockImplementation(async (url) => {
					if (String(url) === api + "/mcp/schema") {
						return Response.json([
							{
								name: "upload",
								meta: { mcp_type: "tool", endpoint_name: "upload" }
							}
						]);
					}
					return Response.json({
						named_endpoints: {
							"/upload": {
								parameters: [
									{
										parameter_name: "file",
										example_input: {
											path: "sample.txt",
											meta: { _type: "gradio.FileData" }
										}
									}
								]
							}
						}
					});
				});
			await mount_launcher(
				app_config({ root: base + "/", api_prefix, mcp_server: true })
			);
			const shadow = launchers()[0].shadowRoot!;
			const click = async (selector: string) => {
				await vi.waitFor(() =>
					expect(shadow.querySelector(selector)).not.toBeNull()
				);
				shadow.querySelector<HTMLButtonElement>(selector)!.click();
			};
			const code = () => shadow.querySelector("pre")?.textContent;
			await click(".tab");
			await vi.waitFor(() =>
				expect(shadow.querySelector("a.mi")?.getAttribute("href")).toBe(
					api + "/runs"
				)
			);
			await click('[data-act="api"]');
			await vi.waitFor(() =>
				expect(code()).toContain(api + "/file=sample.txt")
			);
			expect(fetch).toHaveBeenCalledWith(api + "/info", expect.anything());
			expect(fetch).toHaveBeenCalledWith(
				api + "/mcp/schema",
				expect.anything()
			);
			expect(code()).toContain(`Client("${base}")`);
			await click('[data-tab="curl"]');
			await vi.waitFor(() => expect(code()).toContain(api + "/call/v2/upload"));
			await click('[data-tab="mcp"]');
			await vi.waitFor(() => expect(code()).toContain(api + "/mcp/"));
		}
	);

	test("blanks password inputs and skips gr.State inputs in code snippets", async () => {
		const orig_fetch = window.fetch;
		vi.spyOn(window, "fetch").mockImplementation(async (input, init) => {
			const url = String(input);
			if (url.endsWith("/gradio_api/info")) {
				return new Response(
					JSON.stringify({
						named_endpoints: {
							"/with_state": {
								parameters: [
									{ parameter_name: "name", example_input: "Bob" },
									{ parameter_name: "pw", example_input: "" }
								]
							}
						}
					}),
					{ status: 200, headers: { "Content-Type": "application/json" } }
				);
			}
			return orig_fetch(input, init);
		});

		mount_launcher(
			app_config({
				mode: "blocks",
				components: [
					{ id: 10, type: "state", props: {} },
					{ id: 11, type: "textbox", props: { type: "text" } },
					{ id: 12, type: "textbox", props: { type: "password" } }
				] as any,
				dependencies: [
					{
						id: 0,
						api_name: "with_state",
						api_visibility: "public",
						inputs: [10, 11, 12],
						outputs: [],
						targets: [[13, "click"]],
						show_progress: "full"
					}
				] as any
			})
		);
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;

		report_launcher_join(
			window.location.origin,
			{
				fn_index: 0,
				data: [null, "Alice", "top-secret-pw"]
			},
			"ev1"
		);
		report_launcher_message({
			msg: "process_completed",
			event_id: "ev1",
			success: true,
			output: { data: [] }
		});
		await vi.waitFor(() =>
			expect(shadow().querySelector(".tab.peek")).not.toBeNull()
		);
		shadow().querySelector<HTMLButtonElement>(".tab.peek")!.click();

		await vi.waitFor(() => {
			const code = shadow().querySelector("pre")?.textContent || "";
			expect(shadow().querySelector(".source")?.textContent).toBe("Your run");
			expect(code).toContain('name="Alice"');
			expect(code).toContain("pw=None");
			expect(code).not.toContain("top-secret-pw");
		});

		// JS and cURL tabs also blank the password
		shadow().querySelector<HTMLButtonElement>('[data-tab="js"]')!.click();
		await vi.waitFor(() => {
			const code = shadow().querySelector("pre")?.textContent || "";
			expect(code).toContain('name: "Alice"');
			expect(code).toContain("pw: null");
			expect(code).not.toContain("top-secret-pw");
		});

		shadow().querySelector<HTMLButtonElement>('[data-tab="curl"]')!.click();
		await vi.waitFor(() => {
			const code = shadow().querySelector("pre")?.textContent || "";
			expect(code).toContain("/gradio_api/call/v2/with_state");
			expect(code).toContain("Accept: text/event-stream");
			expect(code).toContain('{"name":"Alice","pw":null}');
			expect(code).not.toContain("EVENT_ID");
			expect(code).not.toContain("top-secret-pw");
		});
	});

	test.each(["blocks", "server"] as const)(
		"shows inline controls and compact examples in %s mode",
		async (mode) => {
			vi.spyOn(window, "fetch").mockResolvedValue(
				Response.json({ named_endpoints: { "/hello": { parameters: [] } } })
			);
			await mount_launcher(
				app_config({
					mode,
					footer_links: ["api", "settings", "gradio", "runs"]
				})
			);
			const shadow = launchers()[0].shadowRoot!;
			const click = (selector: string) =>
				shadow.querySelector<HTMLButtonElement>(selector)!.click();
			await vi.waitFor(() =>
				expect(shadow.querySelector(".tab")).not.toBeNull()
			);
			click(".tab");
			await vi.waitFor(() =>
				expect(shadow.querySelector('[data-act="clear"]')?.textContent).toBe(
					"Clear session"
				)
			);
			expect(shadow.querySelector('[data-act="settings"]')).toBeNull();
			const select = shadow.querySelector("select")!;
			// Replacing the select after the first click dismisses the native picker.
			select.click();
			await new Promise(requestAnimationFrame);
			expect(select.isConnected).toBe(true);
			select.value = "es";
			select.dispatchEvent(new Event("change", { bubbles: true }));
			await vi.waitFor(() =>
				expect(shadow.querySelector('[data-act="clear"]')?.textContent).toBe(
					"Borrar sesión"
				)
			);
			click('[data-act="api"]');
			await vi.waitFor(() =>
				expect(shadow.querySelector("pre")?.textContent).toContain(
					'api_name="/hello"'
				)
			);
			expect(shadow.querySelector(".source")?.textContent).toBe("Ejemplo");
			expect(shadow.querySelector(".meta code")?.textContent).toBe("/hello");
			expect(
				shadow.querySelector(
					".meta select, .pf, [data-act=docs], [data-act=cli]"
				)
			).toBeNull();
			expect(
				Array.from(
					shadow.querySelectorAll(".tabs button"),
					(b) => b.textContent
				)
			).toEqual(["Python", "JavaScript", "cURL", "CLI"]);
			click('[data-tab="cli"]');
			await vi.waitFor(() =>
				expect(shadow.querySelector("pre")?.textContent).toContain(
					"hf-gradio predict"
				)
			);
		}
	);

	test("shows server notifications in the tab and keeps the full message in the launcher", async () => {
		const ui = await mount_launcher(app_config());
		const shadow = launchers()[0].shadowRoot!;
		const log = {
			event_id: "demo",
			msg: "log",
			level: "success" as const,
			log: "<b>Saved</b>",
			duration: null
		};
		ui!.message({ ...log, visible: false });
		await new Promise(requestAnimationFrame);
		expect(shadow.querySelector(".notice")).toBeNull();
		ui!.message({ ...log, visible: true });
		await vi.waitFor(() =>
			expect(shadow.querySelector(".tab.notice")?.textContent).toContain(
				"<b>Saved</b>"
			)
		);
		expect(shadow.querySelector(".notice b")).toBeNull();
		shadow.querySelector<HTMLButtonElement>(".notice .summary")!.click();
		await vi.waitFor(() =>
			expect(shadow.querySelector(".pop .notice")?.textContent).toContain(
				"Success"
			)
		);
		ui!.notify({ type: "warning", message: "Temporary", duration: 0.3 });
		await vi.waitFor(() =>
			expect(shadow.querySelectorAll(".notice")).toHaveLength(2)
		);
		await vi.waitFor(() =>
			expect(shadow.querySelectorAll(".notice")).toHaveLength(1)
		);
		shadow.querySelector<HTMLButtonElement>(".dismiss")!.click();
		await vi.waitFor(() => expect(shadow.querySelector(".notice")).toBeNull());
	});

	test("switches endpoints and replays public calls with one client", async () => {
		vi.spyOn(window, "fetch").mockResolvedValue(
			Response.json({
				named_endpoints: Object.fromEntries(
					["hello", "shout", "excluded"].map((name) => [
						"/" + name,
						{
							parameters: [
								{ parameter_name: "name", example_input: name },
								{ parameter_name: "pw" }
							]
						}
					])
				)
			})
		);
		await mount_launcher(
			app_config({
				components: [
					{ id: 1, type: "textbox", props: {} },
					{ id: 2, type: "textbox", props: { type: "password" } }
				] as any,
				dependencies: ["hello", "shout", "excluded"].map((api_name, id) => ({
					id,
					api_name,
					api_visibility: "public",
					inputs: [1, 2],
					targets: []
				})) as any
			}),
			{ exclude: ["excluded"] }
		);
		const shadow = launchers()[0].shadowRoot!;
		const click = async (selector: string) => {
			await vi.waitFor(() =>
				expect(shadow.querySelector(selector)).not.toBeNull()
			);
			shadow.querySelector<HTMLElement>(selector)!.click();
		};
		const code = () => shadow.querySelector("pre")?.textContent;
		await click(".tab");
		await click('[data-act="api"]');
		await vi.waitFor(() => expect(code()).toContain('name="hello"'));
		const select = shadow.querySelector("select")!;
		expect(Array.from(select.options, (o) => o.value)).toEqual([
			"/hello",
			"/shout"
		]);
		select.value = "/shout";
		select.dispatchEvent(new Event("change", { bubbles: true }));
		await vi.waitFor(() => expect(code()).toContain('name="shout"'));
		await click("summary");
		await click('[data-act="record"]');
		for (const [fn_index, name] of ["Ada", "Bea", "Excluded"].entries()) {
			report_launcher_join(
				location.origin,
				{ fn_index, data: [name, "secret"] },
				name
			);
			report_launcher_message({
				event_id: name,
				msg: "process_completed",
				success: true
			});
		}
		await click('[data-act="stop"]');
		await vi.waitFor(() => expect(code()).toContain('name="Bea"'));
		expect(shadow.querySelector("[data-act=details]")).toBeNull();
		expect(code()).toContain('name="Ada"');
		expect(code()).not.toMatch(/secret|Excluded/);
		expect(code()?.match(/client = Client/g)).toHaveLength(1);
		await click('[data-tab="js"]');
		await vi.waitFor(() => expect(code()).toContain("const result2"));
		expect(code()?.match(/Client.connect/g)).toHaveLength(1);
		expect(code()).not.toMatch(/secret|Excluded/);
	});

	test.each(["blocks", "server"] as const)(
		"shows contextual endpoint and MCP details in %s mode",
		async (mode) => {
			const tools = ["greet", "shout"].map((name) => ({
				name: "my_demo_" + name,
				description: "A <b>greeting</b>",
				meta: { mcp_type: "tool", endpoint_name: name },
				inputSchema: {
					properties: {
						name: { type: "string", default: "Ada" },
						level: { type: "number" }
					},
					required: ["level"]
				}
			}));
			vi.spyOn(window, "fetch").mockImplementation(async (url) =>
				Response.json(
					String(url).endsWith("/mcp/schema")
						? [
								...tools,
								{
									name: "manual",
									meta: { mcp_type: "resource", endpoint_name: "manual" }
								}
							]
						: {
								named_endpoints: {
									"/greet": {
										description: "Say <b>hello</b>",
										parameters: [
											{
												parameter_name: "name",
												parameter_has_default: true,
												parameter_default: "Ada",
												example_input: "Bob",
												python_type: { type: "str" },
												label: "Name",
												component: "Textbox"
											},
											{ parameter_name: "level", parameter_has_default: false }
										],
										returns: [
											{
												label: "Greeting",
												component: "Textbox",
												python_type: { type: "str" }
											}
										]
									}
								}
							}
				)
			);
			await mount_launcher(
				app_config({ mode, mcp_server: true, space_id: "demo/my-demo" })
			);
			const shadow = launchers()[0].shadowRoot!;
			const click = async (selector: string) => {
				await vi.waitFor(() =>
					expect(shadow.querySelector(selector)).not.toBeNull()
				);
				shadow.querySelector<HTMLElement>(selector)!.click();
				await new Promise(requestAnimationFrame);
			};
			await click(".tab");
			await click("[data-act=api]");
			await vi.waitFor(() =>
				expect(shadow.querySelector("pre")?.textContent).toContain("Bob")
			);
			await click("summary");
			expect(shadow.querySelector(".actions button")?.textContent).toBe(
				"View endpoint details"
			);
			await click("[data-act=details]");
			const info = () => shadow.querySelector(".info")?.textContent;
			expect(info()).toContain("Say <b>hello</b>");
			expect(shadow.querySelector(".info b")).toBeNull();
			expect(info()).toContain('Default "Ada"');
			expect(info()).toContain("Required");
			expect(info()).toContain("Greeting · Textbox");
			await click(".back");
			expect(shadow.querySelector("pre")?.textContent).toContain("Bob");
			await click("[data-tab=mcp]");
			await click("summary");
			expect(shadow.querySelector(".actions button")?.textContent).toBe(
				"View MCP tools"
			);
			await click("[data-act=details]");
			expect(info()).toContain("2 of 2 selected");
			expect(info()).not.toContain("manual");
			expect(shadow.querySelectorAll(".params")).toHaveLength(1);
			await click("[data-expand=my_demo_shout]");
			expect(shadow.querySelectorAll(".params")).toHaveLength(2);
			await click("[data-tool=my_demo_shout]");
			expect(info()).toContain("/gradio_api/mcp/?tools=greet");
			await click("[data-tool=my_demo_greet]");
			expect(shadow.querySelector("[data-act=url]:disabled")).not.toBeNull();
			await click("[data-tool=my_demo_greet]");
			await click(".back");
			expect(shadow.querySelector(".tabs .on")?.textContent).toBe("MCP");
			expect(shadow.querySelector("pre")?.textContent).toContain(
				"/gradio_api/mcp/?tools=greet"
			);
		}
	);

	test("MCP uses registered tool names and skips non-tools", async () => {
		// The browser test server has no Gradio API or MCP routes.
		vi.spyOn(window, "fetch").mockImplementation(async (url) =>
			Response.json(
				String(url).endsWith("/mcp/schema")
					? [
							{
								name: "slow_report",
								meta: { mcp_type: "tool", endpoint_name: "report" }
							},
							{
								name: "manual",
								meta: { mcp_type: "resource", endpoint_name: "docs" }
							}
						]
					: {
							named_endpoints: {
								"/report": { parameters: [] },
								"/docs": { parameters: [] }
							}
						}
			)
		);
		mount_launcher(
			app_config({
				mcp_server: true,
				dependencies: ["report", "docs"].map((api_name, id) => ({
					id,
					api_name,
					api_visibility: "public",
					inputs: [],
					targets: []
				})) as Config["dependencies"]
			})
		);
		await shown();
		const shadow = launchers()[0].shadowRoot!;
		for (const fn_index of [0, 1]) {
			const event_id = String(fn_index);
			report_launcher_join(location.origin, { fn_index, data: [] }, event_id);
			report_launcher_message({
				msg: "process_completed",
				event_id,
				success: true
			});
			await vi.waitFor(() =>
				expect(shadow.querySelector('[data-act="peek"]')).not.toBeNull()
			);
			shadow.querySelector<HTMLButtonElement>('[data-act="peek"]')!.click();
			await vi.waitFor(() =>
				expect(shadow.querySelector("pre")?.textContent).toContain(
					"client.predict"
				)
			);
			if (fn_index === 0) {
				await vi.waitFor(() =>
					expect(
						Array.from(
							shadow.querySelectorAll(".tabs button"),
							(b) => b.textContent
						)
					).toEqual(["Python", "JavaScript", "cURL", "CLI", "MCP"])
				);
				expect(shadow.querySelector(".tabs .on")?.textContent).toBe("Python");
				shadow.querySelector<HTMLButtonElement>('[data-tab="mcp"]')!.click();
				await vi.waitFor(() =>
					expect(shadow.querySelector("pre")?.textContent).toContain(
						"slow_report({})"
					)
				);
			} else {
				expect(shadow.querySelector('[data-tab="cli"]')).not.toBeNull();
				expect(shadow.querySelector('[data-tab="mcp"]')).toBeNull();
			}
			shadow.querySelector<HTMLButtonElement>('[data-act="close"]')!.click();
			await vi.waitFor(() => expect(shadow.querySelector("pre")).toBeNull());
		}
	});

	test("cancelled runs are not shown as successes", async () => {
		mount_launcher(
			app_config({
				mode: "blocks",
				dependencies: [
					{
						id: 0,
						api_name: "forever",
						api_visibility: "public",
						inputs: [],
						outputs: [],
						targets: [[1, "click"]],
						show_progress: "full"
					}
				] as any
			})
		);
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;

		report_launcher_join(
			window.location.origin,
			{ fn_index: 0, data: [] },
			"c1"
		);
		report_launcher_message({ msg: "process_starts", event_id: "c1" });
		await vi.waitFor(() =>
			expect(shadow().querySelector(".badge")?.textContent).toBe("1")
		);

		report_launcher_message({ msg: "cancelled", event_id: "c1" });
		report_launcher_message({
			msg: "process_completed",
			event_id: "c1",
			success: true,
			output: {}
		});
		await vi.waitFor(() => expect(shadow().querySelector(".badge")).toBeNull());
		expect(shadow().querySelector(".tab.peek")).toBeNull();

		shadow().querySelector<HTMLButtonElement>(".tab")!.click();
		await vi.waitFor(() =>
			expect(shadow().querySelector(".pop")).not.toBeNull()
		);

		expect(shadow().querySelector(".ev")).toBeNull();
	});

	test("automatic and hidden events do not trigger slide-out or progress badge", async () => {
		mount_launcher(
			app_config({
				mode: "blocks",
				dependencies: [
					{
						id: 0,
						api_name: "on_load",
						api_visibility: "public",
						inputs: [],
						outputs: [],
						targets: [[0, "load"]],
						show_progress: "full"
					},
					{
						id: 1,
						api_name: "hidden_tick",
						api_visibility: "public",
						inputs: [],
						outputs: [],
						targets: [[2, "tick"]],
						show_progress: "hidden"
					}
				] as any
			})
		);
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;

		// Hidden event shows no badge or progress bar while running
		report_launcher_join(
			window.location.origin,
			{ fn_index: 1, data: [], trigger_id: 2 },
			"h1"
		);
		report_launcher_message({ msg: "process_starts", event_id: "h1" });
		await new Promise((r) => setTimeout(r, 50));
		expect(shadow().querySelector(".badge")).toBeNull();
		expect(shadow().querySelector(".bar")).toBeNull();
		report_launcher_message({
			msg: "process_completed",
			event_id: "h1",
			success: true,
			output: { data: [] }
		});

		// Automatic demo.load event does not slide out or set done badge
		report_launcher_join(
			window.location.origin,
			{ fn_index: 0, data: [], trigger_id: 0 },
			"l1"
		);
		report_launcher_message({ msg: "process_starts", event_id: "l1" });
		await new Promise(requestAnimationFrame);
		expect(shadow().querySelector(".badge")).toBeNull();
		report_launcher_message({
			msg: "process_completed",
			event_id: "l1",
			success: true,
			output: { data: [] }
		});
		await new Promise((r) => setTimeout(r, 50));
		expect(shadow().querySelector(".tab.peek")).toBeNull();
		expect(shadow().querySelector(".badge.done")).toBeNull();
		shadow().querySelector<HTMLButtonElement>(".tab")!.click();
		await vi.waitFor(() =>
			expect(shadow().querySelector(".pop")).not.toBeNull()
		);
		expect(shadow().querySelector(".ev")).toBeNull();
	});

	test("gr.Server endpoints (which default to show_progress='hidden') still show in the launcher", async () => {
		mount_launcher(
			app_config({
				mode: "server",
				dependencies: [
					{
						id: 0,
						api_name: "greet",
						api_visibility: "public",
						inputs: [1],
						outputs: [2],
						targets: [],
						show_progress: "hidden"
					}
				] as any
			})
		);
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;

		report_launcher_join(
			window.location.origin,
			{ fn_index: 0, data: ["Gradio"] },
			"s1"
		);
		report_launcher_message({ msg: "process_starts", event_id: "s1" });
		await vi.waitFor(() =>
			expect(shadow().querySelector(".badge")?.textContent).toBe("1")
		);
		report_launcher_message({
			msg: "process_completed",
			event_id: "s1",
			success: true,
			output: { data: ["Hello, Gradio"] }
		});
		await vi.waitFor(() =>
			expect(shadow().querySelector(".tab.peek")?.textContent).toContain(
				"/greet"
			)
		);
	});

	test("the visitor's saved corner overrides the author's default on the next visit", async () => {
		mount_launcher(app_config(), {
			position: "bottom-left"
		});
		await shown();
		const shadow = (): ShadowRoot => launchers()[0].shadowRoot!;
		const tab = () => shadow().querySelector<HTMLButtonElement>(".tab")!;
		const move = () =>
			shadow().querySelector<HTMLButtonElement>('[data-act="move"]');

		await vi.waitFor(() => expect(tab().getBoundingClientRect().left).toBe(0));
		tab().click();
		await vi.waitFor(() => expect(move()?.textContent).toBe("Move to right"));
		move()!.click();
		await vi.waitFor(() => expect(move()?.textContent).toBe("Move to left"));
		expect(
			localStorage.getItem("gradio:launcher-side:" + location.origin)
		).toBe("right");
		(window as unknown as W).__gradio_launcher.launcher.destroy();
		delete (window as unknown as W).__gradio_launcher;
		mount_launcher(app_config(), {
			position: "bottom-left"
		});
		await shown();
		await vi.waitFor(() =>
			expect(tab().getBoundingClientRect().right).toBe(window.innerWidth)
		);
		tab().click();
		await vi.waitFor(() => expect(move()?.textContent).toBe("Move to left"));
		move()!.click();
		await vi.waitFor(() => expect(move()?.textContent).toBe("Move to right"));
	});
});

describe.skipIf(in_browser)("launcher outside a browser", () => {
	test("does nothing", () => {
		expect(mount_launcher(app_config())).toBeNull();
		expect(() =>
			report_launcher_message({ msg: "process_starts", event_id: "a" })
		).not.toThrow();
	});
});
