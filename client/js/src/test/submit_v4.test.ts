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
import { CONFIG_URL } from "../constants";
import { direct_space_url } from "./handlers";
import { initialise_server } from "./server";
import { config_response } from "./test_data";

let server: Awaited<ReturnType<typeof initialise_server>>;

beforeAll(async () => {
	server = await initialise_server();
	await server.start({ quiet: true });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.stop());

const encoder = new TextEncoder();

function event_stream(messages: object[], keep_open = false): HttpResponse {
	const body = new ReadableStream({
		start(controller) {
			for (const message of messages) {
				controller.enqueue(
					encoder.encode(`data: ${JSON.stringify(message)}\n\n`)
				);
			}
			if (!keep_open) controller.close();
		}
	});
	return new HttpResponse(body, {
		headers: { "Content-Type": "text/event-stream" }
	});
}

async function connect_v4(
	options: Parameters<typeof Client.connect>[1] = {}
): Promise<Client> {
	server.use(
		http.get(`${direct_space_url}/${CONFIG_URL}`, () =>
			HttpResponse.json({
				...config_response,
				supported_protocols: ["sse_v3", "sse_v4"],
				browser_streams: "per_event"
			})
		)
	);
	return Client.connect("hmb/hello_world", {
		events: ["data", "status"],
		...options
	});
}

async function collect(iterator: AsyncIterable<any>): Promise<any[]> {
	const events: any[] = [];
	for await (const event of iterator) events.push(event);
	return events;
}

async function within<T>(promise: Promise<T>, message: string): Promise<T> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const timeout = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error(message)), 5000);
	});
	try {
		return await Promise.race([promise, timeout]);
	} finally {
		if (timer !== undefined) clearTimeout(timer);
	}
}

describe("sse_v4: one request per event", () => {
	test("resumes a shared stream that ended without close_stream", async () => {
		const app = await connect_v4({ resume_sessions: true });
		const requests: string[][] = [];
		server.use(
			http.get(`${direct_space_url}/queue/data`, ({ request }) => {
				requests.push(
					new URL(request.url).searchParams.getAll("resume_event_id")
				);
				return requests.length === 1
					? event_stream([{ msg: "process_starts", event_id: "job" }])
					: event_stream([
							{
								msg: "process_completed",
								event_id: "job",
								success: true,
								output: { data: ["done"], is_generating: false }
							},
							{ msg: "close_stream" }
						]);
			})
		);
		try {
			const [job] = app.resume_jobs([{ fn_index: 0, event_id: "job" }]);
			const events = await within(
				collect(job),
				"the shared reader did not retry"
			);
			expect(requests).toEqual([["job"], ["job"]]);
			expect(events.at(-1)).toMatchObject({
				type: "status",
				stage: "complete"
			});
		} finally {
			app.close();
		}
	});

	test("reads the event's messages from the queue/join response", async () => {
		const app = await connect_v4();
		const joins: { accept: string | null; body: any }[] = [];
		let opened_queue_data = false;
		server.use(
			http.post(`${direct_space_url}/queue/join`, async ({ request }) => {
				joins.push({
					accept: request.headers.get("accept"),
					body: await request.json()
				});
				return event_stream([
					{ msg: "estimation", event_id: "ev1", rank: 0, queue_size: 1 },
					{ msg: "process_starts", event_id: "ev1" },
					{
						msg: "process_generating",
						event_id: "ev1",
						success: true,
						output: { data: ["He"], is_generating: true }
					},
					{
						msg: "process_generating",
						event_id: "ev1",
						success: true,
						output: { data: [[["append", [], "llo"]]], is_generating: true }
					},
					{
						msg: "process_completed",
						event_id: "ev1",
						success: true,
						output: { data: ["Hello"], is_generating: false }
					}
				]);
			}),
			http.get(`${direct_space_url}/queue/data`, () => {
				opened_queue_data = true;
				return HttpResponse.error();
			})
		);

		const iterator = app.submit("/predict", ["hi"]);
		const events = await within(collect(iterator), "the event never finished");

		expect(joins).toHaveLength(1);
		expect(joins[0].accept).toBe("text/event-stream");
		expect(joins[0].body.session_hash).toBe(app.session_hash);
		expect(opened_queue_data).toBe(false);
		expect(iterator.event_id()).toBe("ev1");
		expect(
			events.filter((event) => event.type === "data").map((e) => e.data)
		).toEqual([["He"], ["Hello"], ["Hello"]]);
		expect(events.at(-1)).toMatchObject({ type: "status", stage: "complete" });
	});

	test("cancel() aborts the event's request and still asks the server to cancel it", async () => {
		const app = await connect_v4({ with_null_state: true });
		let cancel_calls = 0;
		server.use(
			http.post(`${direct_space_url}/queue/join`, () =>
				event_stream(
					[
						{ msg: "estimation", event_id: "ev2", rank: 0, queue_size: 1 },
						{ msg: "process_starts", event_id: "ev2" }
					],
					true
				)
			),
			http.post(`${direct_space_url}/cancel`, () => {
				cancel_calls += 1;
				return HttpResponse.json({ success: true });
			})
		);

		const iterator = app.submit("/predict", ["hi"]);
		expect(await within(iterator.wait_for_id(), "no event id")).toBe("ev2");
		const consumer = collect(iterator);
		await iterator.cancel();
		const events = await within(consumer, "cancel() did not end the iterator");

		expect(events.slice(-2)).toMatchObject([
			{ type: "data", data: undefined },
			{ type: "status", stage: "complete" }
		]);
		expect(events.some((event) => event.stage === "error")).toBe(false);
		expect(cancel_calls).toBe(1);
		await vi.waitFor(() => expect(app.own_stream_controllers.size).toBe(0));
	});

	test.each([
		["a running stream gets its last outputs", ["process_starts"], ["last"]],
		["a stream taken out of the line ends without outputs", [], undefined]
	])(
		"close_stream({ read_to_end: true }): %s",
		async (_, started: string[], last: string[] | undefined) => {
			const app = await connect_v4();
			let send!: (message: object) => void;
			let end!: () => void;
			const close_paths: string[] = [];
			server.use(
				http.post(`${direct_space_url}/queue/join`, () => {
					const body = new ReadableStream({
						start(controller) {
							send = (message) =>
								controller.enqueue(
									encoder.encode(`data: ${JSON.stringify(message)}\n\n`)
								);
							end = () => controller.close();
							send({ msg: "estimation", event_id: "ev3", rank: 0 });
							for (const msg of started) send({ msg, event_id: "ev3" });
						}
					});
					return new HttpResponse(body, {
						headers: { "Content-Type": "text/event-stream" }
					});
				}),
				http.post(/\/stream\/ev3\/close$/, ({ request }) => {
					close_paths.push(new URL(request.url).pathname);
					// What the server sends once it has ended the stream
					send({
						msg: "process_completed",
						event_id: "ev3",
						success: true,
						output: last ? { data: last, is_generating: false } : {}
					});
					end();
					return HttpResponse.json({ msg: "success" });
				})
			);

			const iterator = app.submit("/predict", ["hi"]);
			expect(await within(iterator.wait_for_id(), "no event id")).toBe("ev3");
			const consumer = collect(iterator);
			iterator.close_stream({ read_to_end: true });
			const events = await within(consumer, "the iterator did not end");

			expect(close_paths).toEqual(["/stream/ev3/close"]);
			expect(events.filter((event) => event.type === "data").at(-1)).toEqual(
				expect.objectContaining({ data: last })
			);
			expect(events.at(-1)).toMatchObject({
				type: "status",
				stage: "complete"
			});
			expect(events.some((event) => event.stage === "error")).toBe(false);
			await vi.waitFor(() => expect(app.own_stream_controllers.size).toBe(0));
		}
	);

	test("recover_connections(true) hands an active sse_v4 own_stream over to /queue/data", async () => {
		const app = await connect_v4({
			with_null_state: true,
			resume_sessions: true
		});
		const resumed_urls: URL[] = [];
		const generating = (data: unknown) => ({
			msg: "process_generating",
			event_id: "ev-mobile",
			success: true,
			output: { data: [data], is_generating: true }
		});
		const prefix = [generating("a"), generating([["append", [], "b"]])];
		server.use(
			http.post(`${direct_space_url}/queue/join`, () =>
				event_stream(
					[
						{
							msg: "estimation",
							event_id: "ev-mobile",
							rank: 0,
							queue_size: 1
						},
						{ msg: "process_starts", event_id: "ev-mobile" },
						...prefix
					],
					true
				)
			),
			http.get(`${direct_space_url}/queue/data`, ({ request }) => {
				resumed_urls.push(new URL(request.url));
				return event_stream([
					{ msg: "process_starts", event_id: "ev-mobile" },
					...prefix,
					generating([["append", [], "c"]]),
					{
						msg: "process_completed",
						event_id: "ev-mobile",
						success: true,
						output: { data: ["recovered"], is_generating: false }
					},
					{ msg: "close_stream" }
				]);
			}),
			http.post(`${direct_space_url}/reset`, () =>
				HttpResponse.json({ success: true })
			)
		);

		const iterator = app.submit("/predict", ["hi"]);
		expect(await within(iterator.wait_for_id(), "no event id")).toBe(
			"ev-mobile"
		);
		const consumer = collect(iterator);

		// Simulate returning to the tab after mobile backgrounding / network switch
		await vi.waitFor(() =>
			expect(app.received_generations.get("ev-mobile")).toBe(2)
		);
		app.recover_connections(true);

		const events = await within(
			consumer,
			"recovered sse_v4 event never completed"
		);
		expect(resumed_urls).toHaveLength(1);
		expect(resumed_urls[0].searchParams.getAll("resume_event_id")).toEqual([
			"ev-mobile"
		]);
		expect(
			events.filter((event) => event.type === "data").map((e) => e.data)
		).toEqual([["a"], ["ab"], ["abc"], ["recovered"]]);
		expect(events.at(-1)).toMatchObject({ type: "status", stage: "complete" });
		app.close();
	});
});
