import { vi, type Mock } from "vitest";
import { Client } from "../client";
import { readable_stream } from "../utils/stream";
import { initialise_server } from "./server";
import { direct_space_url } from "./handlers.ts";

import {
	describe,
	it,
	expect,
	afterEach,
	beforeAll,
	afterAll,
	beforeEach
} from "vitest";

let server: Awaited<ReturnType<typeof initialise_server>>;

beforeAll(async () => {
	server = await initialise_server();
	await server.start({ quiet: true });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.stop());

describe("open_stream", () => {
	let app: Client;

	beforeEach(async () => {
		app = await Client.connect("hmb/hello_world");
		app.stream = vi.fn().mockImplementation(() => {
			app.stream_instance = readable_stream(
				new URL(`${direct_space_url}/queue/data`)
			);
			return app.stream_instance;
		});
	});

	afterEach(() => {
		vi.restoreAllMocks();
		vi.useRealTimers();
	});

	it("should throw an error if config is not defined", async () => {
		app.config = undefined;

		await expect(async () => {
			await app.open_stream();
		}).rejects.toThrow("Could not resolve app config");
	});

	it("should connect to the SSE endpoint and handle messages", async () => {
		await app.open_stream();

		const eventsource_mock_call = (app.stream as Mock).mock.calls[0][0];

		expect(eventsource_mock_call.href).toMatch(
			/https:\/\/hmb-hello-world\.hf\.space\/queue\/data\?session_hash/
		);

		expect(app.stream).toHaveBeenCalledTimes(1);

		if (!app.stream_instance?.onmessage || !app.stream_instance?.onerror) {
			throw new Error("stream instance is not defined");
		}
		const stream = app.stream_instance;
		const message = { msg: "hello jerry" };

		stream.onmessage({
			data: JSON.stringify(message)
		} as MessageEvent);
		expect(app.stream_status.open).toBe(true);

		expect(app.event_callbacks).toEqual({});
		expect(app.pending_stream_messages).toEqual({});

		const close_stream_message = { msg: "close_stream" };
		await stream.onmessage({
			data: JSON.stringify(close_stream_message)
		} as MessageEvent);
		expect(app.stream_status.open).toBe(false);
		expect(app.stream_instance).toBeNull();
		stream.onerror?.({
			data: JSON.stringify("closed stream")
		} as MessageEvent);
		expect(app.stream_status.open).toBe(false);
		expect(app.stream).toHaveBeenCalledTimes(1);
	});

	it("drops the late messages of an acknowledged event", async () => {
		await app.open_stream();
		const stream = app.stream_instance;
		if (!stream?.onmessage) throw new Error("stream instance is not defined");

		// e.g. the completion of a stream that the page stopped
		app.acknowledged_events.add("stopped");
		await stream.onmessage({
			data: JSON.stringify({ msg: "process_completed", event_id: "stopped" })
		} as MessageEvent);
		expect(app.pending_stream_messages).toEqual({});

		// An event whose callback is about to be registered still gets them
		await stream.onmessage({
			data: JSON.stringify({ msg: "estimation", event_id: "new" })
		} as MessageEvent);
		expect(app.pending_stream_messages["new"]).toHaveLength(1);
	});

	it("should open another stream when jobs remain after a normal close", async () => {
		const callback = vi.fn().mockResolvedValue(undefined);
		app.event_callbacks["event-1"] = callback;
		app.unclosed_events.add("event-1");

		await app.open_stream();

		const stream = app.stream_instance;
		if (!stream?.onmessage) {
			throw new Error("stream instance is not defined");
		}

		await stream.onmessage({
			data: JSON.stringify({ msg: "close_stream" })
		} as MessageEvent);

		expect(app.stream).toHaveBeenCalledTimes(2);
		expect(app.stream_status.open).toBe(true);

		stream.onerror?.({
			data: JSON.stringify("closed stream")
		} as MessageEvent);
		expect(app.stream).toHaveBeenCalledTimes(2);
	});

	it("tells a client that does not resume that its connection broke", async () => {
		vi.spyOn(console, "error").mockImplementation(() => {});
		const callback = vi.fn().mockResolvedValue(undefined);
		app.event_callbacks["event-1"] = callback;
		app.unclosed_events.add("event-1");

		await app.open_stream();
		await app.stream_instance!.onerror!({
			data: JSON.stringify("network error")
		} as MessageEvent);

		expect(callback).toHaveBeenCalledWith(
			expect.objectContaining({ msg: "broken_connection" })
		);
		expect(app.stream).toHaveBeenCalledTimes(1);
	});

	it("should reconnect the SSE stream after an error when jobs are active", async () => {
		vi.useFakeTimers();
		vi.spyOn(console, "error").mockImplementation(() => {});
		app.options.resume_sessions = true;
		const callback = vi.fn().mockResolvedValue(undefined);
		app.event_callbacks["event-1"] = callback;
		app.unclosed_events.add("event-1");

		await app.open_stream();

		if (!app.stream_instance?.onerror) {
			throw new Error("stream instance is not defined");
		}

		app.stream_instance.onerror({
			data: JSON.stringify("network error")
		} as MessageEvent);

		expect(app.stream_status.open).toBe(false);
		expect(callback).not.toHaveBeenCalled();
		expect(app.stream).toHaveBeenCalledTimes(1);
		expect(app.events_to_resume).toContain("event-1");

		await vi.advanceTimersByTimeAsync(500);

		expect(app.stream).toHaveBeenCalledTimes(2);
		expect(app.stream_status.open).toBe(true);
		expect(
			(app.stream as Mock).mock.calls[1][0].searchParams.getAll(
				"resume_event_id"
			)
		).toEqual(["event-1"]);
	});

	it.skipIf(typeof document === "undefined")(
		"checks again after a buffered heartbeat on wake and stops checking when hidden",
		async () => {
			vi.useFakeTimers();
			app.options.resume_sessions = true;
			app.unclosed_events.add("event-1");
			await app.open_stream();
			const visibility = vi.spyOn(document, "visibilityState", "get");
			visibility.mockReturnValue("hidden");
			document.dispatchEvent(new Event("visibilitychange"));
			vi.advanceTimersByTime(2000);
			visibility.mockReturnValue("visible");
			document.dispatchEvent(new Event("visibilitychange"));
			expect(app.stream).toHaveBeenCalledTimes(1);
			await app.stream_instance!.onmessage!({
				data: JSON.stringify({ msg: "heartbeat" })
			} as MessageEvent);
			vi.advanceTimersByTime(30000);
			expect(app.stream).toHaveBeenCalledTimes(1);
			vi.advanceTimersByTime(30000);
			expect(app.stream).toHaveBeenCalledTimes(2);
			visibility.mockReturnValue("hidden");
			document.dispatchEvent(new Event("visibilitychange"));
			vi.advanceTimersByTime(90000);
			expect(app.stream).toHaveBeenCalledTimes(2);
			app.close();
		}
	);

	it("should immediately reconnect a backing-off stream and reopen a stale stream on wake-up", async () => {
		vi.useFakeTimers();
		vi.spyOn(console, "error").mockImplementation(() => {});
		app.options.resume_sessions = true;
		const callback = vi.fn().mockResolvedValue(undefined);
		app.event_callbacks["event-1"] = callback;
		app.unclosed_events.add("event-1");

		await app.open_stream();
		expect(app.stream).toHaveBeenCalledTimes(1);

		// Stream errors and starts backing off
		app.stream_instance!.onerror!({
			data: JSON.stringify("network error")
		} as MessageEvent);
		expect(app.stream_reconnect_timer).not.toBeNull();

		// Waking up cancels the backoff timer and reconnects immediately
		app.recover_connections(false);
		expect(app.stream_reconnect_timer).toBeNull();
		expect(app.stream).toHaveBeenCalledTimes(2);
		expect(app.stream_status.open).toBe(true);

		// A stream that delivered a heartbeat after the page woke stays open.
		app.recover_connections(true, app.shared_stream_activity);
		expect(app.stream).toHaveBeenCalledTimes(2);

		// An explicit handover would cancel a job with no resume window.
		app.config!.queue_resume_ttl = 0;
		app.recover_connections(true);
		expect(app.stream).toHaveBeenCalledTimes(2);
		app.config!.queue_resume_ttl = 3600;

		// Force-reopening (e.g. after returning from mobile background / online)
		// reattaches with resume_event_id even if the previous fetch stream never errored
		app.recover_connections(true);
		expect(app.stream).toHaveBeenCalledTimes(3);
		expect(
			(app.stream as Mock).mock.calls[2][0].searchParams.getAll(
				"resume_event_id"
			)
		).toEqual(["event-1"]);
	});
});
