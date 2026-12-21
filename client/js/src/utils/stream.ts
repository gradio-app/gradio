import { BROKEN_CONNECTION_MSG, SSE_URL } from "../constants";
import type { Client } from "../client";
import type { Config } from "../types";
import { stream } from "fetch-event-stream";

export async function open_stream(this: Client): Promise<void> {
	let {
		event_callbacks,
		unclosed_events,
		pending_stream_messages,
		stream_status,
		config,
		jwt
	} = this;

	const that = this;
	if (!config) {
		throw new Error("Could not resolve app config");
	}

	if (stream_status.open) {
		return;
	}

	if (this.stream_reconnect_timer) {
		clearTimeout(this.stream_reconnect_timer);
		this.stream_reconnect_timer = null;
	}

	stream_status.open = true;
	this.shared_stream_activity = Date.now();

	let stream: EventSource | null = null;
	let params = new URLSearchParams({
		session_hash: this.session_hash,
		acknowledgements: this.options.resume_sessions ? "true" : "false"
	});
	const skip = new Map<string, number>();
	this.events_to_resume.forEach((event_id) => {
		params.append("resume_event_id", event_id);
		skip.set(event_id, this.received_generations.get(event_id) ?? 0);
	});
	this.events_to_resume.clear();

	let url = new URL(
		`${config.root}${this.api_prefix}/${SSE_URL}?${params.toString()}`
	);

	if (jwt) {
		url.searchParams.set("__sign", jwt);
	}

	stream = this.stream(url, undefined, (error) => {
		// A superseded reader can reach EOF without a close_stream message.
		// Only the current reader may retry, and errors already took this path.
		if (
			!error &&
			stream &&
			that.stream_instance === stream &&
			!abort_controller?.signal.aborted &&
			!that.closed
		) {
			stream.onerror?.(new Event("error"));
		}
	});
	const abort_controller = this.abort_controller;

	if (!stream) {
		console.warn("Cannot connect to SSE endpoint: " + url.toString());
		// Otherwise no later call could open one
		stream_status.open = false;
		return;
	}

	stream.onmessage = async function (event: MessageEvent) {
		if (that.stream_instance !== stream) {
			return;
		}
		that.stream_reconnect_attempts = 0;
		that.shared_stream_activity = Date.now();
		let _data = JSON.parse(event.data);
		if (_data.msg === "close_stream") {
			that.stream_instance = null;
			close_stream(stream_status, abort_controller);
			if (!that.closed && unclosed_events.size > 0) {
				await that.open_stream();
			}
			return;
		}
		const event_id = _data.event_id;
		if (that.acknowledged_events.has(event_id)) return;
		if (event_id && that.options.resume_sessions) {
			// Generator history contains every diff, including the first full
			// value. Keep the live accumulator and skip its already-read prefix.
			const remaining = skip.get(event_id) ?? 0;
			if (
				remaining &&
				_data.msg !== "unexpected_error" &&
				_data.msg !== "process_completed"
			) {
				if (_data.msg === "process_generating")
					skip.set(event_id, remaining - 1);
				return;
			}
			if (_data.msg === "process_generating") {
				that.received_generations.set(
					event_id,
					(that.received_generations.get(event_id) ?? 0) + 1
				);
			}
		}
		if (!event_id) {
			await Promise.all(
				Object.keys(event_callbacks).map((event_id) =>
					event_callbacks[event_id](_data)
				)
			);
		} else if (event_callbacks[event_id] && config) {
			if (
				_data.msg === "process_completed" &&
				["sse", "sse_v1", "sse_v2", "sse_v2.1", "sse_v3"].includes(
					config.protocol
				)
			) {
				unclosed_events.delete(event_id);
			}
			await event_callbacks[event_id](_data);
		} else {
			if (!pending_stream_messages[event_id]) {
				pending_stream_messages[event_id] = [];
			}
			pending_stream_messages[event_id].push(_data);
		}
	};
	stream.onerror = async function (e) {
		if (that.stream_instance !== stream) {
			return;
		}
		// Closing the client (e.g. when the page is unloaded) aborts the stream
		if (!that.closed) console.error(e);
		if (!that.options.resume_sessions) {
			// Without resuming, the server drops the session's events when the
			// stream breaks, so tell them the connection is gone.
			await Promise.all(
				Object.keys(event_callbacks).map((event_id) =>
					event_callbacks[event_id]({
						msg: "broken_connection",
						message: BROKEN_CONNECTION_MSG
					})
				)
			);
			return;
		}
		close_stream(stream_status, abort_controller);
		unclosed_events.forEach((event_id) => {
			that.events_to_resume.add(event_id);
		});

		if (
			that.closed ||
			that.stream_reconnect_timer ||
			(unclosed_events.size === 0 && Object.keys(event_callbacks).length === 0)
		) {
			return;
		}

		const delay = Math.min(500 * 2 ** that.stream_reconnect_attempts, 5000);
		that.stream_reconnect_attempts += 1;

		that.stream_reconnect_timer = setTimeout(async () => {
			that.stream_reconnect_timer = null;
			if (
				that.closed ||
				(unclosed_events.size === 0 &&
					Object.keys(event_callbacks).length === 0)
			) {
				return;
			}
			try {
				await that.open_stream();
			} catch (error) {
				stream?.onerror?.(error as Event);
			}
		}, delay);
	};
}

export function streams_per_event(config: Config): boolean {
	const mode = config.browser_streams ?? "auto";
	if (mode !== "auto") return mode === "per_event";
	const in_browser =
		(typeof window !== "undefined" && typeof document !== "undefined") ||
		typeof (globalThis as any).WorkerGlobalScope !== "undefined";
	if (!in_browser) return true;
	return /^h[23]/.test(negotiated_protocol(config.root));
}

function negotiated_protocol(root: string): string {
	if (typeof performance?.getEntriesByType !== "function") return "";
	let origin: string;
	try {
		origin = new URL(root, globalThis.location?.href).origin;
	} catch {
		return "";
	}
	const entries = [
		...performance.getEntriesByType("navigation"),
		...performance.getEntriesByType("resource")
	] as PerformanceResourceTiming[];
	for (let i = entries.length - 1; i >= 0; i--) {
		const { name, nextHopProtocol } = entries[i];
		if (!nextHopProtocol) continue;
		try {
			if (new URL(name).origin === origin) return nextHopProtocol;
		} catch {}
	}
	return "";
}

export function close_stream(
	stream_status: { open: boolean },
	abort_controller: AbortController | null
): void {
	if (stream_status) {
		stream_status.open = false;
		abort_controller?.abort();
	}
}

export function apply_diff_stream(
	pending_diff_streams: Record<string, any[][]>,
	event_id: string,
	data: any
): void {
	let is_first_generation = !pending_diff_streams[event_id];
	if (is_first_generation) {
		pending_diff_streams[event_id] = [];
		data.data.forEach((value: any, i: number) => {
			pending_diff_streams[event_id][i] = value;
		});
	} else {
		data.data.forEach((value: any, i: number) => {
			// A new output can appear mid-stream if the app was hot-reloaded
			// while a generator was running; such outputs are diffed against
			// null on the server, so start from null when we haven't seen it.
			const prev =
				i < pending_diff_streams[event_id].length
					? pending_diff_streams[event_id][i]
					: null;
			let new_data = apply_diff(prev, value);
			pending_diff_streams[event_id][i] = new_data;
			data.data[i] = new_data;
		});
	}
}

export function apply_diff(
	obj: any,
	diff: [string, (number | string)[], any][]
): any {
	diff.forEach(([action, path, value]) => {
		obj = apply_edit(obj, path, action, value);
	});

	return obj;
}

function apply_edit(
	target: any,
	path: (number | string)[],
	action: string,
	value: any
): any {
	if (path.length === 0) {
		if (action === "replace") {
			return value;
		} else if (action === "append") {
			return target + value;
		}
		throw new Error(`Unsupported action: ${action}`);
	}

	let current = target;
	for (let i = 0; i < path.length - 1; i++) {
		current = current[path[i]];
	}

	const last_path = path[path.length - 1];
	switch (action) {
		case "replace":
			current[last_path] = value;
			break;
		case "append":
			current[last_path] += value;
			break;
		case "add":
			if (Array.isArray(current)) {
				current.splice(Number(last_path), 0, value);
			} else {
				current[last_path] = value;
			}
			break;
		case "delete":
			if (Array.isArray(current)) {
				current.splice(Number(last_path), 1);
			} else {
				delete current[last_path];
			}
			break;
		default:
			throw new Error(`Unknown action: ${action}`);
	}
	return target;
}

// Yield between batches in a visible browser, keeping callbacks in wire order
// when the page changes visibility or a different reader takes over.
export function browser_frame_yield(): () => Promise<void> | undefined {
	let last = Date.now();
	return () => {
		if (
			typeof document !== "undefined" &&
			document.visibilityState === "visible" &&
			Date.now() - last >= 16
		) {
			last = Date.now();
			return new Promise<void>((resolve) => setTimeout(resolve, 0));
		}
	};
}

export function readable_stream(
	input: RequestInfo | URL,
	init: RequestInit = {},
	on_close?: (error?: unknown) => void
): EventSource {
	const instance: EventSource & { readyState: number } = {
		close: () => {
			console.warn("Method not implemented.");
		},
		onerror: null,
		onmessage: null,
		onopen: null,
		readyState: 0,
		url: input.toString(),
		withCredentials: false,
		CONNECTING: 0,
		OPEN: 1,
		CLOSED: 2,
		addEventListener: () => {
			throw new Error("Method not implemented.");
		},
		dispatchEvent: () => {
			throw new Error("Method not implemented.");
		},
		removeEventListener: () => {
			throw new Error("Method not implemented.");
		}
	};

	let error: unknown;
	stream(input, init)
		.then(async (res) => {
			instance.readyState = instance.OPEN;
			try {
				const yield_frame = browser_frame_yield();
				for await (const chunk of res) {
					//@ts-ignore
					await instance.onmessage?.(chunk);
					const frame = yield_frame();
					if (frame) await frame;
				}
				instance.readyState = instance.CLOSED;
			} catch (e) {
				error = e;
				instance.onerror && instance.onerror(e as Event);
				instance.readyState = instance.CLOSED;
			}
		})
		.catch((e) => {
			if ((e as Error)?.name !== "AbortError") {
				console.error(e);
			}
			error = e;
			instance.onerror && instance.onerror(e as Event);
			instance.readyState = instance.CLOSED;
		})
		.finally(() => on_close?.(error));

	return instance as EventSource;
}
