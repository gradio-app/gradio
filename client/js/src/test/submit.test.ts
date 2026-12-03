import {
	describe,
	beforeAll,
	afterEach,
	afterAll,
	test,
	expect,
	vi
} from "vitest";
import { HttpResponse, http } from "msw";

import { Client } from "../client";
import { FRAME_POST_TIMEOUT_MS, RATE_LIMITED_MSG } from "../constants";
import {
	clear_run_history,
	load_run_history,
	read_run_history,
	set_run_history_storage
} from "../utils/run_history";
import { direct_space_url } from "./handlers";
import { initialise_server } from "./server";

let server: Awaited<ReturnType<typeof initialise_server>>;

beforeAll(async () => {
	server = await initialise_server();
	await server.start({ quiet: true });
});
afterEach(() => {
	server.resetHandlers();
	if (typeof window !== "undefined") {
		set_run_history_storage({ app_id: 123 }, { type: "browser" });
	}
});
afterAll(() => server.stop());

async function race_with_timeout<T>(
	promise: Promise<T>,
	ms: number,
	message: string
): Promise<T> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const timeout = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error(message)), ms);
	});
	try {
		return await Promise.race([promise, timeout]);
	} finally {
		if (timer !== undefined) clearTimeout(timer);
	}
}

describe("submit iterator", () => {
	test("signs private Space file URLs before publishing data events", async () => {
		const app = await Client.connect("hmb/hello_world", {
			token: "hf_123",
			events: ["data", "status"]
		});
		app.stream_status.open = true;

		const iterator = app.submit("/predict", ["hi"]);
		const event_id = await iterator.wait_for_id();
		const callback = app.event_callbacks[event_id as string];

		const events: any[] = [];
		const consumer = (async () => {
			for await (const event of iterator) events.push(event);
		})();

		await callback({
			msg: "process_completed",
			output: {
				data: [
					{
						path: "/tmp/cat.png",
						url: `${direct_space_url}/gradio_api/file=/tmp/cat.png`,
						meta: { _type: "gradio.FileData" }
					}
				]
			},
			success: true
		});
		await consumer;

		const data_event = events.find((event) => event.type === "data");
		expect(data_event.data[0].url).toBe(
			`${direct_space_url}/gradio_api/file=/tmp/cat.png?__sign=jwt_123`
		);
	});

	test.skipIf(typeof window === "undefined")(
		"sends the selected history bucket with queued submissions",
		async () => {
			const app = await Client.connect("hmb/hello_world");
			const scope = app.config!;
			set_run_history_storage(scope, {
				type: "bucket",
				bucket_id: "alice/app-history"
			});

			let header: string | null = null;
			server.resetHandlers(
				http.post(`${direct_space_url}/queue/join`, ({ request }) => {
					header = request.headers.get("x-gradio-history-bucket");
					return HttpResponse.json({ event_id: "bucket-event" });
				})
			);

			const iterator = app.submit("/predict", ["hi"]);
			await expect(iterator.wait_for_id()).resolves.toBe("bucket-event");
			expect(header).toBe("alice/app-history");
			await iterator.return();
			set_run_history_storage(scope, { type: "browser" });
		}
	);

	test.skipIf(typeof window === "undefined")(
		"saves an input stream without the streamed chunk",
		async () => {
			const app = await Client.connect("hmb/hello_world");
			app.stream_status.open = true;
			const scope = {
				root: app.config?.root,
				app_key: app.config?.app_key,
				app_id: app.config?.app_id,
				username: app.config?.username
			};
			// Runs and the storage choice saved by earlier tests outlive them,
			// in IndexedDB
			await load_run_history(scope);
			set_run_history_storage(scope, { type: "browser" });
			clear_run_history(scope);
			const dependency = app.config!.dependencies[0];
			dependency.connection = "stream";
			dependency.targets = [[dependency.inputs[0], "stream"]];
			dependency.inputs = [dependency.inputs[0], dependency.outputs[0]];
			let sent: unknown;
			let chunk_sent: () => void;
			const chunk_posted = new Promise<void>((r) => (chunk_sent = r));
			server.resetHandlers(
				http.post(`${direct_space_url}/queue/join`, async ({ request }) => {
					sent = ((await request.json()) as { data: unknown }).data;
					return HttpResponse.json({ event_id: "stream-event" });
				}),
				http.post(`${direct_space_url}/stream/stream-event`, () => {
					chunk_sent();
					return HttpResponse.json({});
				})
			);

			const iterator = app.submit("/predict", ["hi", 3]);
			iterator.send_chunk({ fn_index: 0, data: ["there", 7] });
			await chunk_posted;
			const [run] = read_run_history(scope);
			expect(run.api_name).toBe("/predict");
			expect(run.inputs).toEqual([null, 7]);
			expect(sent).toEqual(["hi", 3]);
			const [streamed, other] = dependency.inputs.map((id) => ({
				id,
				type: app.config!.components.find((c) => c.id === id)!.type,
				props: {} as Record<string, unknown>
			}));
			app.session_store.restore_into([streamed, other]);
			expect(streamed.props).toEqual({});
			expect(other.props.value).toBe(3);
			await iterator.return();
		}
	);

	test("does not save the frame a streaming component sends to another event", async () => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;
		const cam_id = app.config!.dependencies[0].inputs[0];
		const cam = app.config!.components.find((c) => c.id === cam_id)!;
		cam.type = "image";
		cam.props.streaming = true;
		server.resetHandlers(
			http.post(`${direct_space_url}/queue/join`, () =>
				HttpResponse.json({ event_id: "click-event" })
			)
		);

		const iterator = app.submit("/predict", [
			{ url: "data:image/jpeg;base64,frame" }
		]);
		await iterator.wait_for_id();
		const restored = {
			id: cam.id,
			type: cam.type,
			props: {} as Record<string, unknown>
		};
		app.session_store.restore_into([restored]);
		expect(restored.props).toEqual({});
		await iterator.return();
	});

	test("saves a file uploaded into a streaming audio for another event", async () => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;
		const mic_id = app.config!.dependencies[0].inputs[0];
		const mic = app.config!.components.find((c) => c.id === mic_id)!;
		mic.type = "audio";
		mic.props.streaming = true;
		server.resetHandlers(
			http.post(`${direct_space_url}/queue/join`, () =>
				HttpResponse.json({ event_id: "click-event" })
			)
		);

		const iterator = app.submit("/predict", [{ url: "speech.wav" }]);
		await iterator.wait_for_id();
		const restored = {
			id: mic.id,
			type: mic.type,
			props: {} as Record<string, unknown>
		};
		app.session_store.restore_into([restored]);
		expect(restored.props.value).toEqual({ url: "speech.wav" });
		await iterator.return();
	});

	test.skipIf(typeof window === "undefined")(
		"saves a password textbox empty",
		async () => {
			const app = await Client.connect("hmb/hello_world");
			app.stream_status.open = true;
			const scope = {
				root: app.config?.root,
				app_key: app.config?.app_key,
				app_id: app.config?.app_id,
				username: app.config?.username
			};
			await load_run_history(scope);
			set_run_history_storage(scope, { type: "browser" });
			clear_run_history(scope);
			const dependency = app.config!.dependencies[0];
			const input = app.config!.components.find(
				(c) => c.id === dependency.inputs[0]
			)!;
			const output = app.config!.components.find(
				(c) => c.id === dependency.outputs[0]
			)!;
			for (const component of [input, output]) {
				component.type = "textbox";
				component.props.type = "password";
				component.props.value = "sk-default";
			}
			// A state output in front shifts what the client returns.
			app.config!.components.push(
				{ id: 901, type: "state", props: {} } as any,
				{ id: 902, type: "textbox", props: { type: "text" } } as any,
				{ id: 903, type: "textbox", props: { type: "text" } } as any
			);
			dependency.outputs = [901, output.id, 902, 903];
			server.resetHandlers(
				http.post(`${direct_space_url}/queue/join`, () =>
					HttpResponse.json({ event_id: "password-event" })
				)
			);

			const iterator = app.submit("/predict", ["sk-secret"]);
			await iterator.wait_for_id();
			await app.event_callbacks["password-event"]({
				msg: "process_completed",
				output: {
					data: [
						null,
						"echo-sk-secret",
						"plain",
						// Masked at runtime, so only the update says it is a password.
						{ __type__: "update", type: "password", value: "sk-secret" }
					]
				},
				success: true
			});
			const [run] = read_run_history(scope);
			expect(run.inputs).toEqual([null]);
			expect(run.outputs).toEqual([null, "plain", null]);
			expect(app.config!.components.find((c) => c.id === 903)!.props.type).toBe(
				"password"
			);
			expect(JSON.stringify(run)).not.toContain("sk-secret");
			expect(JSON.stringify(run)).not.toContain("sk-default");
			await iterator.return();
		}
	);

	test("next() after the iterator is closed resolves to {done: true}", async () => {
		const app = await Client.connect("hmb/hello_world");
		// Avoid opening a real SSE stream — the test does not need one.
		app.stream_status.open = true;

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.return();

		const result = await race_with_timeout(
			iterator.next(),
			1000,
			"next() did not resolve after the iterator was closed"
		);
		expect(result).toEqual({ value: undefined, done: true });
	});

	test("send_chunk() and close_stream() called before queue/join responds reach the event in order", async () => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;

		let respond_to_join: () => void = () => {};
		const join_released = new Promise<void>((r) => (respond_to_join = r));
		const stream_paths: string[] = [];
		server.use(
			http.post(`${direct_space_url}/queue/join`, async () => {
				await join_released;
				return HttpResponse.json({ event_id: "slow-event" });
			}),
			http.post(/\/stream\//, ({ request }) => {
				stream_paths.push(new URL(request.url).pathname);
				return HttpResponse.json({ msg: "success" });
			})
		);

		const iterator = app.submit("/predict", ["hi"]);
		iterator.send_chunk({ data: ["chunk"] });
		iterator.close_stream();
		respond_to_join();

		await vi.waitFor(() =>
			expect(stream_paths).toEqual([
				"/stream/slow-event",
				"/stream/slow-event/close"
			])
		);
	});

	test("a chunk refused with 429 ends the stream with an error and stops sending chunks", async () => {
		const app = await Client.connect("hmb/hello_world", {
			events: ["data", "status"]
		});
		app.stream_status.open = true;
		let chunks = 0;
		server.use(
			http.post(/\/stream\/[^/]+$/, () => {
				chunks++;
				// What a rate limiter in front of the app sends: HTML, not JSON
				return new HttpResponse("<html>rate limited</html>", {
					status: 429,
					headers: { "Content-Type": "text/html" }
				});
			})
		);

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.wait_for_id();
		const events: any[] = [];
		const consumer = (async () => {
			for await (const event of iterator) events.push(event);
		})();
		iterator.send_chunk({ data: ["a"] });
		await race_with_timeout(consumer, 2000, "the stream did not end");

		expect(events.at(-1)).toMatchObject({
			type: "status",
			stage: "error",
			message: RATE_LIMITED_MSG,
			stream_ended: true
		});
		iterator.send_chunk({ data: ["b"] });
		await new Promise((r) => setTimeout(r, 50));
		expect(chunks).toBe(1);
	});

	test.each([
		[
			"a camera sends one frame at a time, then the latest",
			"image",
			["f1", "f4"]
		],
		["audio sends every chunk", "audio", ["f1", "f2", "f3", "f4"]]
	])("chunks taken faster than they upload: %s", async (_, type, expected) => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;
		const dependency = app.config!.dependencies[0];
		const input = app.config!.components.find(
			(c) => c.id === dependency.inputs[0]
		)!;
		input.type = type;
		input.props.streaming = true;
		dependency.connection = "stream";
		dependency.targets = [[input.id, "stream"]];
		let release: () => void = () => {};
		const first_held = new Promise<void>((r) => (release = r));
		const sent: string[] = [];
		server.use(
			http.post(`${direct_space_url}/queue/join`, () =>
				HttpResponse.json({ event_id: "frames" })
			),
			http.post(`${direct_space_url}/stream/frames`, async ({ request }) => {
				const { data } = (await request.json()) as { data: string[] };
				sent.push(data[0]);
				if (data[0] === "f1") await first_held;
				return HttpResponse.json({ msg: "success" });
			})
		);

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.wait_for_id();
		for (const frame of ["f1", "f2", "f3", "f4"]) {
			iterator.send_chunk({ data: [frame] });
		}
		await vi.waitFor(() => expect(sent).toContain("f1"));
		release();
		await vi.waitFor(() => expect(sent.length).toBe(expected.length));
		await new Promise((r) => setTimeout(r, 50));
		expect([...sent].sort()).toEqual(expected);
		await iterator.return();
	});

	test("a camera frame whose POST hangs is given up on, waiting longer each time until one arrives", async () => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;
		const dependency = app.config!.dependencies[0];
		const input = app.config!.components.find(
			(c) => c.id === dependency.inputs[0]
		)!;
		input.type = "image";
		input.props.streaming = true;
		dependency.connection = "stream";
		dependency.targets = [[input.id, "stream"]];
		const sent: string[] = [];
		server.use(
			http.post(`${direct_space_url}/queue/join`, () =>
				HttpResponse.json({ event_id: "frames" })
			),
			http.post(`${direct_space_url}/stream/frames`, async ({ request }) => {
				const { data } = (await request.json()) as { data: string[] };
				sent.push(data[0]);
				// Every POST hangs except f3's
				if (data[0] !== "f3") await new Promise(() => {});
				return HttpResponse.json({ msg: "success" });
			})
		);
		const real_timeout = globalThis.setTimeout;
		const settle = (): Promise<void> =>
			new Promise((r) => real_timeout(r, 100));

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.wait_for_id();
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
		try {
			iterator.send_chunk({ data: ["f1"] });
			iterator.send_chunk({ data: ["f2"] });
			await settle();
			await vi.advanceTimersByTimeAsync(FRAME_POST_TIMEOUT_MS - 1);
			await settle();
			expect(sent).toEqual(["f1"]);
			await vi.advanceTimersByTimeAsync(1);
			await settle();
			expect(sent).toEqual(["f1", "f2"]);

			// f2 hangs too: the next wait is twice as long
			iterator.send_chunk({ data: ["f3"] });
			await vi.advanceTimersByTimeAsync(FRAME_POST_TIMEOUT_MS);
			await settle();
			expect(sent).toEqual(["f1", "f2"]);
			await vi.advanceTimersByTimeAsync(FRAME_POST_TIMEOUT_MS);
			await settle();
			expect(sent).toEqual(["f1", "f2", "f3"]);

			// f3 arrived: back to the first wait
			iterator.send_chunk({ data: ["f4"] });
			await settle();
			iterator.send_chunk({ data: ["f5"] });
			await vi.advanceTimersByTimeAsync(FRAME_POST_TIMEOUT_MS);
			await settle();
			expect(sent).toEqual(["f1", "f2", "f3", "f4", "f5"]);
		} finally {
			vi.useRealTimers();
		}
		await iterator.return();
	});

	test("a link slower than the first wait keeps the longer wait once a frame arrives", async () => {
		const app = await Client.connect("hmb/hello_world");
		app.stream_status.open = true;
		const dependency = app.config!.dependencies[0];
		const input = app.config!.components.find(
			(c) => c.id === dependency.inputs[0]
		)!;
		input.type = "image";
		input.props.streaming = true;
		dependency.connection = "stream";
		dependency.targets = [[input.id, "stream"]];
		const sent: string[] = [];
		const answer: Record<string, () => void> = {};
		server.use(
			http.post(`${direct_space_url}/queue/join`, () =>
				HttpResponse.json({ event_id: "frames" })
			),
			http.post(`${direct_space_url}/stream/frames`, async ({ request }) => {
				const { data } = (await request.json()) as { data: string[] };
				sent.push(data[0]);
				await new Promise<void>((r) => (answer[data[0]] = r));
				return HttpResponse.json({ msg: "success" });
			})
		);
		const real_timeout = globalThis.setTimeout;
		const settle = (): Promise<void> =>
			new Promise((r) => real_timeout(r, 100));

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.wait_for_id();
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
		try {
			iterator.send_chunk({ data: ["f1"] });
			iterator.send_chunk({ data: ["f2"] });
			await settle();
			// Each frame takes 7 s on this link: f1 is given up on at 5 s
			await vi.advanceTimersByTimeAsync(FRAME_POST_TIMEOUT_MS);
			await settle();
			expect(sent).toEqual(["f1", "f2"]);
			await vi.advanceTimersByTimeAsync(7000);
			answer.f2();
			await settle();
			// f2 took 7 s: the next frames get twice that, not 5 s again
			iterator.send_chunk({ data: ["f3"] });
			await settle();
			iterator.send_chunk({ data: ["f4"] });
			await vi.advanceTimersByTimeAsync(10000);
			await settle();
			expect(sent).toEqual(["f1", "f2", "f3"]);
			await vi.advanceTimersByTimeAsync(4000);
			await settle();
			expect(sent).toEqual(["f1", "f2", "f3", "f4"]);
		} finally {
			vi.useRealTimers();
		}
		await iterator.return();
	});

	test("a join refused with 429 reports the rate limit and ends the stream", async () => {
		const app = await Client.connect("hmb/hello_world", {
			events: ["data", "status"]
		});
		app.stream_status.open = true;
		server.use(
			http.post(
				`${direct_space_url}/queue/join`,
				() =>
					new HttpResponse("<html>rate limited</html>", {
						status: 429,
						headers: { "Content-Type": "text/html" }
					})
			)
		);

		const events: any[] = [];
		for await (const event of app.submit("/predict", ["hi"]))
			events.push(event);

		expect(events.at(-1)).toMatchObject({
			type: "status",
			stage: "error",
			message: RATE_LIMITED_MSG,
			stream_ended: true
		});
	});

	test.each([
		["a running stream gets its last outputs", ["process_starts"], ["last"]],
		["a stream taken out of the line ends without outputs", [], undefined]
	])(
		"close_stream({ read_to_end: true }): %s",
		async (_, started: string[], last: string[] | undefined) => {
			const app = await Client.connect("hmb/hello_world", {
				events: ["data", "status"]
			});
			app.stream_status.open = true;
			const stream_paths: string[] = [];
			server.use(
				http.post(/\/stream\//, ({ request }) => {
					stream_paths.push(new URL(request.url).pathname);
					return HttpResponse.json({ msg: "success" });
				})
			);

			const iterator = app.submit("/predict", ["hi"]);
			const event_id = (await iterator.wait_for_id()) as string;
			const events: any[] = [];
			const consumer = (async () => {
				for await (const event of iterator) events.push(event);
			})();
			await vi.waitFor(() => expect(events.length).toBeGreaterThan(0));
			for (const msg of started) await app.event_callbacks[event_id]({ msg });

			iterator.close_stream({ read_to_end: true });
			await vi.waitFor(() =>
				expect(stream_paths).toEqual([`/stream/${event_id}/close`])
			);
			// What the server sends once it has ended the stream
			await app.event_callbacks[event_id]({
				msg: "process_completed",
				output: last ? { data: last } : {},
				success: true
			});
			await race_with_timeout(consumer, 1000, "the iterator did not end");

			expect(events.find((event) => event.type === "data")?.data).toEqual(last);
			expect(events.at(-1)).toMatchObject({
				type: "status",
				stage: "complete"
			});
			expect(events.some((event) => event.stage === "error")).toBe(false);
		}
	);

	test("an acknowledged event no longer counts as open", async () => {
		const app = await Client.connect("hmb/hello_world", {
			resume_sessions: true
		});
		app.stream_status.open = true;
		server.use(
			http.post(/\/stream\//, () => HttpResponse.json({ msg: "success" })),
			http.post(/\/reset$/, () => HttpResponse.json({ success: true }))
		);

		const iterator = app.submit("/predict", ["hi"]);
		const event_id = (await iterator.wait_for_id()) as string;
		expect(app.unclosed_events.has(event_id)).toBe(true);
		await app.event_callbacks[event_id]({
			msg: "process_generating",
			output: { data: ["partial"] },
			success: true
		});
		expect(app.pending_diff_streams[event_id]).toBeDefined();

		iterator.close_stream();
		await iterator.acknowledge();

		expect(app.unclosed_events.has(event_id)).toBe(false);
		expect(app.event_callbacks[event_id]).toBeUndefined();
		expect(app.pending_diff_streams[event_id]).toBeUndefined();
		// Its messages still on the way are dropped, not kept for good
		expect(app.acknowledged_events.has(event_id)).toBe(true);
	});

	test("a cancelled event ends its iterator before its completion arrives", async () => {
		const app = await Client.connect("hmb/hello_world", {
			resume_sessions: true
		});
		app.stream_status.open = true;
		server.use(
			http.post(/\/cancel$/, () => HttpResponse.json({ success: true })),
			http.post(/\/reset$/, () => HttpResponse.json({ success: true }))
		);

		const iterator = app.submit("/predict", ["hi"]);
		await iterator.wait_for_id();
		await iterator.cancel();

		const drained = (async () => {
			for await (const _ of iterator) {
			}
			return "done";
		})();
		const timeout = new Promise((resolve) =>
			setTimeout(() => resolve("still open"), 500)
		);
		expect(await Promise.race([drained, timeout])).toBe("done");
	});

	test("for-await loop terminates when data and complete arrive in the same SSE callback", async () => {
		const app = await Client.connect("hmb/hello_world", {
			events: ["data", "status"]
		});
		app.stream_status.open = true;

		const iterator = app.submit("/predict", ["hi"]);
		const event_id = await iterator.wait_for_id();
		expect(event_id).toBeTruthy();

		const callback = app.event_callbacks[event_id as string];
		expect(callback).toBeDefined();

		const events: { type: string }[] = [];
		const consumer = (async () => {
			for await (const event of iterator) {
				events.push(event as { type: string });
			}
		})();

		// Let the consumer drain the pending status event pushed by submit()
		// and suspend on a fresh next() call, so a resolver is queued before
		// the SSE callback fires.
		await new Promise((r) => setTimeout(r, 0));

		// process_completed in the same tick fires a data event (resolving the
		// pending resolver), a status complete event (queued to values because
		// no resolver is registered at that instant), and then close().
		await callback({
			msg: "process_completed",
			output: { data: ["done"] },
			success: true
		});

		await race_with_timeout(
			consumer,
			1000,
			"submit iterator did not terminate after process_completed"
		);

		const types = events.map((e) => e.type);
		expect(types).toContain("data");
		expect(types).toContain("status");
	});

	test("for-await loop terminates when the server raises an error mid-stream", async () => {
		const app = await Client.connect("hmb/hello_world", {
			events: ["data", "status"]
		});
		app.stream_status.open = true;

		const iterator = app.submit("/predict", ["hi"]);
		const event_id = await iterator.wait_for_id();
		expect(event_id).toBeTruthy();

		const callback = app.event_callbacks[event_id as string];
		expect(callback).toBeDefined();

		const events: { type: string; stage?: string }[] = [];
		const consumer = (async () => {
			for await (const event of iterator) {
				events.push(event as { type: string; stage?: string });
			}
		})();

		await new Promise((r) => setTimeout(r, 0));

		// Stream a partial result first, so the error below genuinely arrives
		// mid-stream rather than as the very first message.
		await callback({
			msg: "process_generating",
			output: { data: ["partial"] },
			success: true
		});

		// A server-side exception then arrives as process_completed with
		// success:false and an `error` field in the output. This must fire an
		// "error" status and terminate the iterator rather than hang the
		// consumer. handle_message() reads title/visible/duration from
		// `output`, so mirror a real payload's shape here.
		await callback({
			msg: "process_completed",
			output: {
				error: "boom mid-stream",
				title: "Error",
				visible: true,
				duration: 0
			},
			success: false
		});

		await race_with_timeout(
			consumer,
			1000,
			"submit iterator did not terminate after a server-side error"
		);

		// The partial result should have been delivered before the error.
		expect(events.some((e) => e.type === "data")).toBe(true);

		const error_event = events.find(
			(e) => e.type === "status" && e.stage === "error"
		);
		expect(error_event).toBeDefined();
	});
});

describe("predict error handling", () => {
	test("predict() rejects its returned promise when the endpoint does not exist, so the error is catchable", async () => {
		const app = await Client.connect("hmb/hello_world");

		await expect(
			race_with_timeout(
				app.predict("nonexistent_endpoint", ["hi"]),
				1000,
				"predict() never settled for an unknown endpoint"
			)
		).rejects.toThrow('No endpoint matching "nonexistent_endpoint" was found');
	});
});
