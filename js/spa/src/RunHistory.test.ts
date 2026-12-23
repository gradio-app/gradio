import { afterEach, describe, expect, test, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import { get_zerogpu_origin } from "@gradio/client";
import RunHistory from "./RunHistory.svelte";

// The tests do not run on a Space's hostname.
vi.mock("@gradio/client", async (import_original) => ({
	...(await import_original<typeof import("@gradio/client")>()),
	get_zerogpu_origin: vi.fn()
}));

const HUB = "https://huggingface.co";
let page: Record<string, unknown>;

function leave_history_page(mode: string, hub_origin: string | null) {
	vi.mocked(get_zerogpu_origin).mockReturnValue(hub_origin);
	const calls: unknown[] = [];
	window.parentIFrame = {
		scrollTo: () => {},
		autoResize: () => {},
		getPageInfo: () => {},
		setTargetOrigin: (origin) => calls.push(["origin", origin]),
		size: (height) => calls.push(["size", height])
	};
	vi.spyOn(window.parent, "postMessage").mockImplementation(((
		message: unknown,
		origin: string
	) => calls.push([message, origin])) as typeof window.postMessage);

	page = mount(RunHistory, {
		target: document.body,
		props: {
			root: window.location.origin,
			scope: { mode, components: [], dependencies: [] }
		}
	});
	flushSync();
	expect(calls).toEqual([]);
	window.dispatchEvent(new PageTransitionEvent("pagehide"));
	return calls;
}

describe("leaving the run history in a frame", () => {
	afterEach(async () => {
		await unmount(page);
		vi.restoreAllMocks();
		delete window.parentIFrame;
	});

	test("gives a Space's frame back to a gr.Server page", () => {
		expect(leave_history_page("server", HUB)).toEqual([
			["origin", HUB],
			["size", 0],
			[{ type: "SET_SCROLLING", enabled: true }, HUB]
		]);
	});

	test.each([
		["a Blocks page, which sizes its own frame", "blocks", HUB],
		["a page that is not on a Space", "server", null]
	])("leaves the frame alone for %s", (_, mode, hub_origin) => {
		expect(leave_history_page(mode, hub_origin)).toEqual([]);
	});
});
