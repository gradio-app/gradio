import type {
	ComponentMeta,
	DependencyTypes,
	Dependency as IDependency,
	LayoutNode,
	Payload
} from "./types.js";
import { create_custom_js_handler } from "./custom_js";
import { Client, type client_return, type ResumableJob } from "@gradio/client";
import {
	LoadingStatusState,
	type LoadingStatusArgs
} from "@gradio/statustracker";
import type { ToastMessage } from "@gradio/statustracker";
import type {
	StatusMessage,
	ValidationError,
	LogMessage
} from "@gradio/client";
import { settled } from "svelte";
const MESSAGE_QUOTE_RE = /^'([^]+)'$/;

const NOVALUE = Symbol("NOVALUE");
/**
 * A dependency as used by the frontend
 * This class represents a discrete dependency that can be triggered by an event
 * It is responsible calling the appropriate functions and reporting back results
 */
export class Dependency {
	id: number;
	api_name: string | null;
	inputs: number[];
	outputs: number[];
	cancels: number[];
	pending = false;
	trigger_modes: "once" | "multiple" | "always_last";
	event_args: Record<string, unknown> = {};
	targets: [number, string][] = [];
	connection_type: "stream" | "sse";
	/** Set by .stream(transport=...) */
	transport: IDependency["transport"];

	// if this dependency has any then, success or failure triggers
	triggers: [number, "success" | "failure" | "all"][] = [];

	show_progress_on: number[] | null = null;
	component_prop_inputs: number[] = [];
	show_progress: "full" | "minimal" | "hidden";
	// the id of the render block, if this dependency is a render function
	render_id: number | null;

	functions: {
		frontend?: (...args: unknown[]) => Promise<unknown[]>;
		backend: boolean;
	};

	constructor(dep_config: IDependency) {
		this.id = dep_config.id;
		this.api_name = dep_config.api_name;
		this.inputs = dep_config.inputs;
		this.outputs = dep_config.outputs;
		this.connection_type = dep_config.connection;
		this.transport = dep_config.transport ?? null;
		this.show_progress = dep_config.show_progress;
		this.functions = {
			frontend:
				typeof dep_config.js === "string"
					? process_frontend_fn(
							dep_config.js,
							dep_config.backend_fn,
							dep_config.inputs.length,
							dep_config.outputs.length
						)
					: undefined,
			backend: dep_config.backend_fn
		};
		this.targets = dep_config.targets;
		this.cancels = dep_config.cancels;
		this.trigger_modes = dep_config.trigger_mode;
		this.show_progress_on = dep_config.show_progress_on || null;
		this.component_prop_inputs = dep_config.component_prop_inputs || [];
		this.render_id = dep_config.render_id ?? null;

		for (let i = 0; i < dep_config.event_specific_args?.length || 0; i++) {
			const key = dep_config.event_specific_args[i];
			this.event_args[key] = dep_config[key] ?? null;
		}
	}

	/** The components this event's loading status is registered against. */
	get progress_targets(): number[] {
		return this.show_progress_on || this.outputs;
	}

	async run(
		client: client_return,
		data_payload: unknown[],
		event_data: unknown,
		target_id: number | null | undefined
	): Promise<
		| { type: "data"; data: unknown[] }
		| { type: "void"; data: null }
		| { type: "submit"; data: ReturnType<client_return["submit"]> }
	> {
		let _data_payload = data_payload;

		// If it has a js implementation, the correct behavior
		// is to run that and pass the output to the backend
		if (this.functions.frontend) {
			_data_payload = await this.functions.frontend(data_payload);
		}

		if (this.functions.backend) {
			return {
				type: "submit",
				data: client.submit(
					this.id,
					_data_payload,
					event_data,
					target_id,
					undefined,
					{ "x-gradio-user": "app" }
				)
			};
		} else if (this.functions.frontend) {
			return { type: "data", data: _data_payload };
		}
		return { type: "void", data: null };
	}

	add_trigger(dep_id: number, condition: "success" | "failure" | "all") {
		this.triggers.push([dep_id, condition]);
	}

	get_triggers(): { success: number[]; failure: number[]; all: number[] } {
		return {
			success: this.triggers
				.filter(([, condition]) => condition === "success")
				.map(([id]) => id),
			failure: this.triggers
				.filter(([, condition]) => condition === "failure")
				.map(([id]) => id),
			all: this.triggers
				.filter(([, condition]) => condition === "all")
				.map(([id]) => id)
		};
	}
}

interface DispatchFunction {
	type: "fn";
	event_data: unknown;
	fn_index?: number;
	target_id?: number;
}

interface DispatchEvent {
	type: "event";
	event_name?: string;
	target_id?: number;
	event_data: unknown;
}

type UpdateStateCallback = (
	id: number,
	state: Record<string, unknown>,
	check_visibility?: boolean
) => Promise<void>;
type GetStateCallback = (id: number) => Promise<Record<string, unknown> | null>;
type RerenderCallback = (
	components: ComponentMeta[],
	layout: LayoutNode
) => void;
type LogCallback = (
	title: string,
	message: string,
	fn_index: number,
	type: ToastMessage["type"],
	duration?: number | null,
	visible?: boolean
) => void;

/**
 * Manages all dependencies for an app acting as a bridge between app state and Dependencies
 * Responsible for registering dependencies and dispatching events to them
 * It is also responsible for orchestrating dependencies based on the follwing:
 * - Cancelling dependencies
 * - Ensuring individual dependencies respect `trigger_mode`
 * - Managing then, success and failure events
 * - Ensuring that dependencies bound to the same id are treated a single unit
 * - updating loading states
 * - updating component states
 */
export class DependencyManager {
	dependencies_by_fn: Map<number, Dependency> = new Map();
	dependencies_by_event: Map<string, Dependency[]> = new Map();
	render_id_deps = new Map<number, Set<number>>();

	submissions: Map<number, ReturnType<Client["submit"]>> = new Map();
	/** The latest push of each WebRTC stream's other inputs (see push_stream_inputs) */
	stream_input_seq: Map<number, number> = new Map();
	page_ended: WeakSet<ReturnType<Client["submit"]>> = new WeakSet();
	/**
	 * WebRTC streams whose start is still on its way (gathering the inputs,
	 * joining the queue), keyed by event: a Stop meanwhile finds no run in
	 * `submissions` yet, so it marks the start as stopped instead
	 */
	starting: Map<number, { stopped: boolean }> = new Map();
	cancelled: WeakSet<ReturnType<Client["submit"]>> = new WeakSet();
	submission_trigger_ids: Map<number, number | null> = new Map();
	active_dependencies: Map<ReturnType<Client["submit"]>, Dependency> =
		new Map();
	client: Client;
	deferred_events: Map<number, DispatchFunction | DispatchEvent> = new Map();
	event_args_holds = new Map<
		number,
		{
			count: number;
			original: Record<string, unknown>;
			applied: Record<string, unknown>;
		}
	>();
	add_to_api_calls: (payload: Payload) => void;

	update_state_cb: UpdateStateCallback;
	get_state_cb: GetStateCallback;
	rerender_cb: RerenderCallback;
	log_cb: LogCallback;
	on_connection_lost_cb: () => void;
	on_loading_status_change: (status: LoadingStatusArgs) => void;

	loading_stati = new LoadingStatusState();
	connection_lost = false;

	constructor(
		dependencies: IDependency[],
		client: Client,
		update_state_cb: (
			id: number,
			state: Record<string, unknown>,
			check_visibility?: boolean
		) => Promise<void>,
		get_state_cb: (id: number) => Promise<Record<string, unknown> | null>,
		rerender_cb: (components: ComponentMeta[], layout: LayoutNode) => void,
		log_cb: (
			title: string,
			message: string,
			fn_index: number,
			type: ToastMessage["type"],
			duration?: number | null,
			visible?: boolean
		) => void,
		add_to_api_calls: (payload: Payload) => void,
		on_connection_lost_cb: () => void,
		on_loading_status_change: (status: LoadingStatusArgs) => void = () => {}
	) {
		this.add_to_api_calls = add_to_api_calls;
		this.log_cb = log_cb;
		this.update_state_cb = update_state_cb;
		this.get_state_cb = get_state_cb;
		this.rerender_cb = rerender_cb;
		this.on_connection_lost_cb = on_connection_lost_cb;
		this.on_loading_status_change = on_loading_status_change;
		this.client = client;
		this.reload(
			dependencies,
			update_state_cb,
			get_state_cb,
			rerender_cb,
			client
		);
	}

	reload(
		dependencies: IDependency[],
		update_state: UpdateStateCallback,
		get_state: GetStateCallback,
		rerender: RerenderCallback,
		client: Client
	) {
		const { by_id, by_event } = this.create(dependencies);
		this.register_loading_stati(by_id);
		const by_api_name = new Map(
			Array.from(by_id.values())
				.filter((dep) => dep.api_name !== null)
				.map((dep) => [dep.api_name, dep])
		);
		// In-flight submit loops hold references to the old Dependency objects.
		// Point their inputs/outputs at the new component ids so yields after a
		// hot-reload update the remounted UI. Keep the captured objects in a
		// separate registry so consecutive reloads continue to patch the same
		// objects, and match them by api_name just like the backend does.
		for (const old_dep of this.active_dependencies.values()) {
			const new_dep =
				old_dep.api_name === null
					? by_id.get(old_dep.id)
					: by_api_name.get(old_dep.api_name);
			if (!new_dep) continue;
			if (new_dep.connection_type !== old_dep.connection_type) continue;
			this.loading_stati.remap_ids(
				old_dep.id,
				old_dep.progress_targets,
				new_dep.progress_targets,
				old_dep.inputs,
				new_dep.inputs
			);
			old_dep.inputs = new_dep.inputs;
			old_dep.outputs = new_dep.outputs;
			old_dep.cancels = new_dep.cancels;
			old_dep.targets = new_dep.targets;
			old_dep.show_progress = new_dep.show_progress;
			old_dep.show_progress_on = new_dep.show_progress_on;
			old_dep.connection_type = new_dep.connection_type;
			old_dep.functions = new_dep.functions;
			old_dep.event_args = new_dep.event_args;
			old_dep.component_prop_inputs = new_dep.component_prop_inputs;
			old_dep.api_name = new_dep.api_name;
		}
		this.dependencies_by_event = by_event;
		this.dependencies_by_fn = by_id;
		// Deferred events are keyed by the old fn ids, which may now belong to
		// other functions.
		this.deferred_events.clear();
		this.client = client;
		this.update_state_cb = update_state;
		this.get_state_cb = get_state;
		this.rerender_cb = rerender;
		for (const [dep_id, dep] of this.dependencies_by_fn) {
			for (const [output_id] of dep.targets) {
				this.write_event_args(output_id, dep.event_args);
			}
		}
		// Wait for remounted components to register before pushing status, so
		// loading_status reaches them via set_data rather than being dropped
		// (pending updates intentionally exclude loading_status).
		void settled()
			.then(() => this.update_loading_stati_state())
			.catch(() => {
				// fire-and-forget: components may unmount mid-update during teardown
			});
	}
	register_loading_stati(deps: Map<number, Dependency>): void {
		for (const [_, dep] of deps) {
			this.loading_stati.register(
				dep.id,
				dep.progress_targets,
				dep.inputs,
				dep.show_progress
			);
		}
	}

	clear_loading_status(component_id: number): void {
		this.loading_stati.clear(component_id);
	}

	update_loading_status(status: LoadingStatusArgs): void {
		this.loading_stati.update(status);
		this.on_loading_status_change({
			...status,
			show_progress: this.loading_stati.show_progress[status.fn_index]
		});
	}

	async update_loading_stati_state() {
		await Promise.all(
			Object.entries(this.loading_stati.current).map(
				([component_id, loading_status]) =>
					this.update_state_cb(
						Number(component_id),
						{
							loading_status: loading_status
						},
						false
					)
			)
		);
	}

	dispatch_state_change_events(result: StatusMessage): void {
		if (result.changed_state_ids) {
			for (const changed_id of result.changed_state_ids) {
				const change_dep = this.dependencies_by_event.get(
					"change-" + changed_id
				);
				change_dep?.forEach((dep) => {
					this.dispatch({
						type: "fn",
						fn_index: dep.id,
						target_id: changed_id,
						event_data: null
					});
				});
			}
		}
	}

	/**
	 * Clears the live media a WebRTC stream showed in its output, unless a
	 * newer run of the stream has started since `run` (it shows its own).
	 */
	end_live_stream(dep: Dependency, run: ReturnType<Client["submit"]>): void {
		const current = this.submissions.get(dep.id);
		if (current !== undefined && current !== run) return;
		const index = dep.transport?.media_output;
		if (index === null || index === undefined) return;
		const output_id = dep.outputs[index];
		if (output_id !== undefined) {
			this.update_state_cb(output_id, { live_stream: null }, false);
		}
	}

	/** Sends the inputs of each running WebRTC stream that `target_id` is one of */
	push_stream_inputs(target_id: number | undefined): void {
		if (target_id === undefined) return;
		for (const [dep_id, submission] of this.submissions) {
			const dep = this.dependencies_by_fn.get(dep_id);
			if (!dep?.transport || !dep.inputs.includes(target_id)) continue;
			// Gathering is async, so only the newest one is sent
			const seq = (this.stream_input_seq.get(dep_id) ?? 0) + 1;
			this.stream_input_seq.set(dep_id, seq);
			this.gather_state(dep.inputs, dep.component_prop_inputs)
				.then((data) => {
					if (this.stream_input_seq.get(dep_id) !== seq) return;
					submission.send_chunk({ fn_index: dep.id, data } as any);
				})
				// The stream may have ended meanwhile
				.catch(() => {});
		}
	}

	/** Runs the always_last event that was deferred while the dependency was running, if any */
	dispatch_deferred(dep_id: number): void {
		const deferred = this.deferred_events.get(dep_id);
		if (!deferred) return;
		this.deferred_events.delete(dep_id);
		this.dispatch({
			type: "fn",
			fn_index: dep_id,
			event_data: deferred.event_data,
			target_id: deferred.target_id
		});
	}

	/** Dispatches an event to the appropriate dependency
	 * @param event_name the name of the event
	 * @param target_id the id of the component that triggered the event
	 * @param event_data any additional data to pass to the dependency
	 * @returns a value if there is no backend fn, a 'submission' if there is a backend fn, or null if there is no dependency
	 */
	async dispatch(event_meta: DispatchFunction | DispatchEvent): Promise<void> {
		if (this.connection_lost) return;
		if (
			event_meta.type === "event" &&
			(event_meta.event_name === "change" || event_meta.event_name === "input")
		) {
			// A WebRTC stream gets its other inputs as they change
			this.push_stream_inputs(event_meta.target_id);
		}
		let deps: Dependency[] | undefined;
		if (event_meta.type === "fn") {
			const dep = this.dependencies_by_fn.get(event_meta.fn_index!);
			if (dep) deps = [dep];
		} else {
			deps = this.dependencies_by_event.get(
				`${event_meta.event_name}-${event_meta.target_id}`
			);
		}
		// The listeners of an event are independent, so start them all at once
		const results = await Promise.allSettled(
			(deps ?? []).map(async (dep) => {
				this.cancel(dep.cancels);

				const dispatch_status = should_dispatch(
					dep.trigger_modes,
					this.submissions.has(dep.id)
				);

				if (dispatch_status === "skip") {
					return;
				} else if (dispatch_status === "defer") {
					this.deferred_events.set(dep.id, event_meta);
					return;
				}
				// Anything deferred before this run is older than it, so drop it
				// rather than replay it after this run finishes.
				this.deferred_events.delete(dep.id);
				// A chunk for a stream that is already open starts no new run. A
				// WebRTC stream sends no chunks: its component dispatches only to
				// start one, e.g. Record right after the last stream ended while
				// its submission is still being acknowledged.
				const sends_chunk =
					dep.connection_type === "stream" &&
					!dep.transport &&
					this.submissions.has(dep.id);

				// A WebRTC stream's camera or microphone hears about the run only
				// through stream_state, so it waits from the start: a run that fails
				// before its turn comes still closes it
				const live_stream =
					!!dep.transport && dep.connection_type === "stream" && !sends_chunk;
				// A failed stream whose function cannot go on (a generator):
				// its inputs stop sending instead of joining the queue again
				let failed_stream_ended = false;
				// No loading status or validation errors for js-only deps
				if (dep.functions.backend) {
					// Clear previously set validation errors before any listener of
					// this event awaits, so a sibling cannot clear a rejection that
					// arrived ahead of its own first message. Skip chunks: replacing
					// loading_status would drop the input's stream_state. A WebRTC
					// stream has no validator, and its inputs go by stream_state.
					if (!sends_chunk && !dep.transport) {
						dep.inputs.forEach((input_id) => {
							this.update_state_cb(
								input_id,
								{
									loading_status: {
										validation_error: null
									}
								},
								false
							);
						});
					}
					// A chunk that arrives after its stream has finished would
					// otherwise leave a pending status that nothing ends
					if (!sends_chunk || this.loading_stati.is_running(dep.id)) {
						this.update_loading_status({
							status: "pending",
							fn_index: dep.id,
							stream_state: live_stream ? "waiting" : null
						});
						this.update_loading_stati_state();
					}
				}

				const { success, failure, all } = dep.get_triggers();
				let active_submission: ReturnType<Client["submit"]> | undefined;
				const update_status = (status: LoadingStatusArgs): void => {
					// A stream that the page ended had its status settled there,
					// and a new stream of the same event may have started since
					if (active_submission && this.page_ended.has(active_submission)) {
						return;
					}
					this.update_loading_status(status);
				};
				const target_id = event_meta.target_id ?? null;
				const unset_args: (() => void)[] = [];
				const start = live_stream ? { stopped: false } : null;
				if (start) this.starting.set(dep.id, start);

				try {
					const data_payload = await this.gather_state(
						dep.inputs,
						dep.component_prop_inputs
					);
					const holds = await Promise.allSettled(
						dep.targets.map(([output_id]) =>
							this.set_event_args(output_id, dep.event_args)
						)
					);
					for (const hold of holds) {
						if (hold.status === "fulfilled") unset_args.push(hold.value);
					}
					const failed_hold = holds.find((hold) => hold.status === "rejected");
					if (failed_hold) throw failed_hold.reason;
					// Stopped before it joined the queue: nothing to run
					if (start?.stopped) return;

					if (sends_chunk) {
						// Dropped if its stream ended meanwhile; the next chunk starts a
						// new run
						let payload: Payload = {
							fn_index: dep.id,
							data: data_payload,
							event_data: event_meta.event_data
						};
						this.submissions.get(dep.id)?.send_chunk(payload as any);
						return;
					}

					this.add_to_api_calls({
						fn_index: dep.id,
						data: data_payload,
						event_data: event_meta.event_data,
						trigger_id: target_id
					});
					const dep_submission = await dep.run(
						this.client,
						data_payload,
						event_meta.event_data,
						target_id
					);

					if (dep_submission.type !== "submit") {
						if (dep_submission.type === "data") {
							await this.handle_data(dep.outputs, dep_submission.data);
						}
						[...success, ...all].forEach((dep_id) => {
							this.dispatch({
								type: "fn",
								fn_index: dep_id,
								event_data: null,
								target_id: target_id as number | undefined
							});
						});
					} else {
						let stream_state: "open" | "closed" | "waiting" | "ended" | null =
							null;
						// Whether the stream's turn came, even if it waits in line again
						let stream_ran = false;

						if (
							dep.connection_type === "stream" &&
							!this.submissions.has(dep.id)
						) {
							stream_state = "waiting";
						}

						this.submissions.set(dep.id, dep_submission.data);
						this.submission_trigger_ids.set(dep.id, target_id);
						this.active_dependencies.set(dep_submission.data, dep);
						active_submission = dep_submission.data;
						if (start?.stopped) {
							// Stopped while it was joining: ended as a Stop in line ends
							// it (its status was settled then)
							this.end_stream_run(dep.id, dep_submission.data);
						}
						if (this.starting.get(dep.id) === start) {
							this.starting.delete(dep.id);
						}
						// fn for this?
						submit_loop: for await (const result of dep_submission.data) {
							if (result === null) continue;
							if (result.type === "data") {
								await this.handle_data(dep.outputs, result.data);
							}
							if (result.type === "status") {
								// A stream the page ended while it was starting counts as stopped in line
								if (
									result.original_msg === "process_starts" &&
									dep.connection_type === "stream" &&
									!this.page_ended.has(dep_submission.data)
								) {
									stream_state = "open";
									stream_ran = true;
								}
								// A WebRTC stream that handed its slot over at its time
								// limit waits its turn again (see submit_over_webrtc). Not
								// any "pending" status: progress of a running stream is one.
								if (result.rejoining && dep.transport) {
									stream_state = "waiting";
									// Its connection ended: the remote media would hide the
									// camera's own preview while it waits
									this.end_live_stream(dep, dep_submission.data);
								}
								const { fn_index, ...status } = result;

								// handle status updates here
								if (result.stage === "complete") {
									// A stream the page ended while in line never ran, so like a
									// cancelled event it runs `.failure()`, not `.success()`
									const stopped_in_line =
										this.page_ended.has(dep_submission.data) && !stream_ran;
									const chained = this.cancelled.has(dep_submission.data)
										? []
										: stopped_in_line
											? failure
											: success;
									// Only a stream closes: on any other event, "closed" would
									// reach its inputs and end a stream one of them is running.
									// "ended": it ended for good (its function ended it, or its
									// time ran out with on_time_limit="stop"), so its inputs stop
									// sending instead of joining the queue again.
									if (dep.connection_type === "stream") {
										stream_state = result.stream_ended ? "ended" : "closed";
									}
									chained.forEach((dep_id) => {
										this.dispatch({
											type: "fn",
											fn_index: dep_id,
											event_data: null,
											target_id: target_id as number | undefined
										});
									});
									this.dispatch_state_change_events(result);
									// @ts-ignore
									update_status({
										...status,
										status: status.stage,
										fn_index: dep.id,
										stream_state
									});
									this.update_loading_stati_state();
									break submit_loop;
								} else if (
									result.stage === "generating" ||
									result.stage === "streaming"
								) {
									this.dispatch_state_change_events(result);
									// @ts-ignore
									update_status({
										...status,
										status: status.stage,
										fn_index: dep.id,
										stream_state
									});
									this.update_loading_stati_state();
								} else if (result.stage === "error") {
									if (result.broken || result.session_not_found) {
										if (!this.connection_lost) {
											this.connection_lost = true;
											this.on_connection_lost_cb();
										}
										update_status({
											status: "complete",
											fn_index: dep.id,
											stream_state: live_stream ? "closed" : null
										});
										this.update_loading_stati_state();
										break submit_loop;
									}
									if (Array.isArray(result?.message)) {
										// Settle this run's status: a pending entry left behind
										// here is repainted by the next event, and since it
										// keeps its time_start the spinner resumes from the
										// original click and never stops. Closing the stream
										// first brings the input components into that settle,
										// since resolve_args skips them while stream_state is
										// null. validation_error is not stored by
										// LoadingStatusState, so it reaches only the
										// screen-reader announcer.
										if (dep.connection_type === "stream") {
											stream_state = "closed";
										}
										update_status({
											status: "complete",
											fn_index: dep.id,
											stream_state,
											validation_error: result.message
												.filter(
													(m: ValidationError) => !m.is_valid && m.message
												)
												.map((m: ValidationError) => m.message)
												.join(" ")
										});
										result.message.forEach((m: ValidationError, i) => {
											this.update_state_cb(
												dep.inputs[i],
												{
													loading_status: {
														validation_error: !m.is_valid ? m.message : null,
														show_validation_error: true
													}
												},
												false
											);
										});

										// Manually set the output statuses to null
										// Doing this in update_loading_stati_state would clobber the
										// validation errors set above
										// For example, if the input component is an output component (chatinterface)
										dep.progress_targets.forEach((output_id) => {
											if (dep.inputs.includes(output_id)) return;
											// An output another listener is still writing shows that
											// listener's status instead
											const handed_over =
												this.loading_stati.running_fns.has(output_id);
											this.update_state_cb(
												output_id,
												{
													loading_status: handed_over
														? this.loading_stati.current[output_id]
														: { status: null }
												},
												false
											);
										});
										await dep_submission.data.acknowledge();
										this.clear_submission(dep.id, dep_submission.data);
										this.end_live_stream(dep, dep_submission.data);
										this.dispatch_deferred(dep.id);
										return;
									}

									if (dep.connection_type === "stream" && result.stream_ended) {
										failed_stream_ended = true;
									}
									const _message = result?.message?.replace(
										MESSAGE_QUOTE_RE,
										(_, b) => b
									);
									this.log_cb(
										//@ts-ignore
										result?._title ?? "Error",
										_message || "",
										fn_index,
										"error",
										status.duration,
										status.visible
									);
									throw new Error("Dependency function failed");
								} else {
									// @ts-ignore
									update_status({
										...status,
										status: status.stage,
										fn_index: dep.id,
										stream_state
									});
									this.update_loading_stati_state();
								}
							}

							if (result.type === "render") {
								update_status({
									status: "complete",
									fn_index: dep.id,
									stream_state: null
								});
								this.update_loading_stati_state();
								this.apply_render(result.data);
								break submit_loop;
							}

							if (result.type === "log") {
								this.handle_log(result);
							}
						}
						await dep_submission.data.acknowledge();
						// `cancel()` runs a cancelled run's chain
						if (!this.cancelled.has(dep_submission.data)) {
							all.forEach((dep_id) => {
								this.dispatch({
									type: "fn",
									fn_index: dep_id,
									event_data: null,
									target_id: target_id as number | undefined
								});
							});
						}
						this.clear_submission(dep.id, dep_submission.data);
						this.end_live_stream(dep, dep_submission.data);
						this.dispatch_deferred(dep.id);
					}
				} catch (error) {
					// A chunk whose inputs could not be read does not end the open stream
					if (sends_chunk && !active_submission) throw error;
					// This run's own: with trigger_mode="multiple" the latest one
					// may be another run, which acknowledging would close
					await active_submission?.acknowledge();
					update_status({
						status: "error",
						fn_index: dep.id,
						eta: 0,
						queue: false,
						stream_state: live_stream
							? "closed"
							: failed_stream_ended
								? "ended"
								: null
					});
					this.update_loading_stati_state();
					if (active_submission) {
						this.clear_submission(dep.id, active_submission);
						this.end_live_stream(dep, active_submission);
					}
					// `cancel()` runs a cancelled run's chain
					const chained =
						active_submission && this.cancelled.has(active_submission)
							? []
							: [...failure, ...all];
					chained.forEach((dep_id) => {
						this.dispatch({
							type: "fn",
							fn_index: dep_id,
							event_data: null,
							target_id: target_id as number | undefined
						});
					});
					this.dispatch_deferred(dep.id);
				} finally {
					unset_args.forEach((fn) => fn());
					if (start && this.starting.get(dep.id) === start) {
						this.starting.delete(dep.id);
					}
				}
			})
		);
		const failed = results.find((result) => result.status === "rejected");
		if (failed) throw failed.reason;
	}

	/** Builds the block a `gr.render` function returned, with its events. */
	apply_render(render_data: any): void {
		const { layout, components, render_id, dependencies } = render_data;

		// update dependencies before the layout: re-rendering pushes
		// props into reused components, and any event that fires
		// (e.g. an accordion collapsing back to its declared state)
		// must reach this render's listeners, not the previous one's.
		const { by_id, by_event } = this.create(
			dependencies as unknown as IDependency[]
		);
		this.register_loading_stati(by_id);

		by_id.forEach((dep) => this.dependencies_by_fn.set(dep.id, dep));
		by_event.forEach((dep, key) => this.dependencies_by_event.set(key, dep));
		const current_deps = this.render_id_deps.get(render_id);
		if (current_deps) {
			current_deps.forEach((old_dep_id) => {
				if (!by_id.has(old_dep_id)) {
					this.dependencies_by_fn.delete(old_dep_id);
				}
			});
		}
		this.render_id_deps.set(render_id, new Set(Array.from(by_id.keys())));
		this.rerender_cb(components, layout);
		this.dispatch_load_events(by_id);
	}

	get_resumable_events(): ResumableJob[] {
		return this.client
			.get_resumable_events()
			.filter(({ fn_index }) => this.dependencies_by_fn.has(fn_index));
	}

	/**
	 * Ends a resumed stream event and applies its outputs up to the end. Returns
	 * how it ended ("cancelled" if still in line), "gone" if the server no longer
	 * has it, or null if the messages stopped without an end.
	 */
	async end_resumed_stream(
		submission: ReturnType<Client["resume_jobs"]>[number],
		outputs: number[]
	): Promise<"complete" | "cancelled" | "error" | "gone" | null> {
		// In any state, the server replays what it sent and then reports the end,
		// so nothing depends on connection or worker timing
		submission.close_stream({ read_to_end: true });
		let started = false;
		for await (const result of submission) {
			if (result?.type === "data") {
				await this.handle_data(outputs, result.data);
				continue;
			}
			if (result?.type !== "status") continue;
			if (result.original_msg === "process_starts") started = true;
			this.dispatch_state_change_events(result);
			if (result.stage === "complete") {
				return started ? "complete" : "cancelled";
			}
			if (result.stage === "error") {
				return result.session_not_found ? "gone" : "error";
			}
		}
		return null;
	}

	async resume(
		events: ResumableJob[] = this.get_resumable_events()
	): Promise<void> {
		const submissions = this.client.resume_jobs(events);
		await Promise.all(
			events.map(async ({ fn_index }, index) => {
				const dep = this.dependencies_by_fn.get(fn_index);
				if (!dep) return;

				const submission = submissions[index];
				if (dep.connection_type === "stream") {
					// A stream does not outlive the page: its input came from the page
					// that was reloaded, so the event would only hold a concurrency
					// slot until it timed out. End it; the component starts a new one.
					const outcome = await this.end_resumed_stream(
						submission,
						dep.outputs
					);
					await submission.acknowledge();
					if (outcome === "gone" || outcome === null) return;
					const { success, failure, all } = dep.get_triggers();
					const chained =
						outcome === "complete"
							? [...success, ...all]
							: [...failure, ...all];
					for (const dep_id of chained) {
						this.dispatch({ type: "fn", fn_index: dep_id, event_data: null });
					}
					return;
				}
				this.submissions.set(fn_index, submission);
				this.loading_stati.update({
					status: "pending",
					fn_index,
					stream_state: null
				});
				await this.update_loading_stati_state();
				// The events chained to this one with `.then()`, `.success()` and
				// `.failure()`, which a refresh in the middle of the run must not
				// cut off (e.g. `gr.ChatInterface` saves the history in one).
				const { success, failure, all } = dep.get_triggers();
				let outcome: "complete" | "error" | null = null;

				try {
					for await (const result of submission) {
						if (result.type === "data") {
							await this.handle_data(dep.outputs, result.data);
						} else if (result.type === "log") {
							this.handle_log(result);
						} else if (result.type === "render") {
							// A render function that was running when the page was
							// reloaded: build its block, as a run that was not
							// interrupted would
							this.loading_stati.update({
								status: "complete",
								fn_index,
								stream_state: null
							});
							await this.update_loading_stati_state();
							this.apply_render(result.data);
							break;
						} else if (
							result.type === "status" &&
							result.stage === "error" &&
							result.session_not_found
						) {
							// The server answered but no longer has the job (e.g. it
							// restarted), so there is nothing to resume: this is not
							// the job failing, and the page keeps what it restored.
							this.loading_stati.update({
								status: "complete",
								fn_index,
								stream_state: null
							});
							await this.update_loading_stati_state();
							break;
						} else if (result.type === "status") {
							this.loading_stati.update({
								status: result.stage,
								fn_index,
								stream_state: null,
								queue: result.queue,
								size: result.size,
								position: result.position,
								eta: result.eta,
								progress_data: result.progress_data,
								time_limit: result.time_limit,
								used_cache: result.used_cache,
								cache_duration: result.cache_duration,
								avg_time: result.avg_time
							});
							await this.update_loading_stati_state();
							if (result.stage === "complete" || result.stage === "error") {
								outcome = result.stage;
								this.dispatch_state_change_events(result);
								break;
							}
						}
					}
				} catch (error) {
					// Settle the restored status, or it stays pending for good
					this.loading_stati.update({
						status: "error",
						fn_index,
						stream_state: null
					});
					await this.update_loading_stati_state();
					throw error;
				} finally {
					await submission.acknowledge();
					this.clear_submission(fn_index, submission);
				}
				// A stream that ended without a final status
				if (outcome === null && this.loading_stati.is_running(fn_index)) {
					this.loading_stati.update({
						status: "complete",
						fn_index,
						stream_state: null
					});
					await this.update_loading_stati_state();
				}
				// `cancel()` runs a cancelled run's chain
				if (outcome !== null && !this.cancelled.has(submission)) {
					// As for a run that was not interrupted: `.then()` and
					// `.success()` follow a completed run, `.then()` and
					// `.failure()` a failed one.
					const chained =
						outcome === "complete"
							? [...success, ...all]
							: [...failure, ...all];
					for (const dep_id of chained) {
						this.dispatch({
							type: "fn",
							fn_index: dep_id,
							event_data: null
						});
					}
				}
			})
		);
	}

	/**
	 *  Creates a map of dependencies for easy lookup
	 *
	 * @param dependencies the list of dependencies from the backend
	 * @returns a map of dependencies keyed by `${event_name}-${target_id}`
	 * */
	create(dependencies: IDependency[]): {
		by_id: Map<number, Dependency>;
		by_event: Map<string, Dependency[]>;
	} {
		const _deps_by_id = new Map<number, Dependency>();
		const _deps_by_event = new Map<string, Dependency[]>();
		const then_triggers: [number, number, "success" | "failure" | "all"][] = [];

		for (const dep_config of dependencies) {
			const dependency = new Dependency(dep_config);

			for (const [target_id, event_name] of dep_config.targets) {
				// if the key is already present, add it to the list. Otherwise, create a new element with the list
				if (!_deps_by_event.has(`${event_name}-${target_id}`)) {
					_deps_by_event.set(`${event_name}-${target_id}`, []);
				}
				_deps_by_event.get(`${event_name}-${target_id}`)?.push(dependency);
			}

			_deps_by_id.set(dep_config.id, dependency);

			if (dep_config.trigger_after !== undefined) {
				const then_mode = dep_config.trigger_only_on_failure
					? "failure"
					: dep_config.trigger_only_on_success
						? "success"
						: "all";

				then_triggers.push([
					dep_config.id,
					dep_config.trigger_after,
					then_mode
				]);
			}
		}

		for (const [dep_id, trigger_after, condition] of then_triggers) {
			const dependency = _deps_by_id.get(trigger_after);
			if (dependency) {
				dependency.add_trigger(dep_id, condition);
			}
		}

		return { by_id: _deps_by_id, by_event: _deps_by_event };
	}

	handle_log(msg: LogMessage): void {
		const { title, log, fn_index, level, duration, visible } = msg;

		this.log_cb(title, log, fn_index, level, duration, visible);
	}

	/**
	 *  Updates the state of the outputs based on the data received from the dependency
	 *
	 * @param outputs the ids of the output components
	 * @param data the data to update the components with
	 * */
	async handle_data(outputs: number[], data: unknown[] | undefined) {
		// An event that ends without outputs (e.g. a stream taken out of the line)
		if (!data) return;
		await Promise.all(
			outputs.map(async (output_id, i) => {
				const _data = data[i] === undefined ? NOVALUE : data[i];
				if (_data === NOVALUE) return;

				if (is_prop_update(_data)) {
					let pending_visibility_update = false;
					let pending_visibility_value = null;
					for (const [update_key, update_value] of Object.entries(_data)) {
						if (update_key === "__type__") continue;
						if (update_key === "visible") {
							pending_visibility_update = true;
							pending_visibility_value = update_value;
							continue;
						}
						await this.update_state_cb(
							outputs[i],
							{
								[update_key]: update_value
							},
							false
						);
					}
					if (pending_visibility_update) {
						await this.update_state_cb(
							outputs[i],
							{
								visible: pending_visibility_value
							},
							true
						);
					}
				} else if (
					typeof MediaStream !== "undefined" &&
					_data instanceof MediaStream
				) {
					// Live media of a WebRTC stream; the value stays as is
					await this.update_state_cb(output_id, { live_stream: _data }, false);
				} else {
					await this.update_state_cb(output_id, { value: _data }, false);
				}
			})
		);
	}

	/**
	 * Gathers the current state of the inputs
	 *
	 * @param ids the ids of the components to gather state from
	 * @param prop_indices the indices (relative to ids array) that should return all component props instead of just the value
	 * @returns an array of the current state of the components, in the same order as the ids
	 */
	async gather_state(
		ids: number[],
		prop_indices: number[] = []
	): Promise<(unknown | null)[]> {
		return (await Promise.all(ids.map((id) => this.get_state_cb(id)))).map(
			(state, index) => {
				if (prop_indices.includes(index)) {
					return state ?? null;
				}
				return state?.value ?? null;
			}
		);
	}

	/** Writes a listener's event args to a component without restoring them */
	async write_event_args(
		id: number,
		args: Record<string, unknown>
	): Promise<void> {
		if (Object.keys(args).length === 0) return;
		if (!(await this.get_state_cb?.(id))) return;
		await this.update_state_cb(id, args, false);
	}

	/** Sets the event arguments for a specific component
	 *
	 * Listeners running at the same time share one hold, counted before any
	 * await. The last to finish restores the original values, and the hold stays
	 * until they are back, so a listener starting meanwhile joins it.
	 *
	 * @param id the id of the component to set the event arguments for
	 * @param args the event arguments to set
	 * @returns a function that can be called to reset the event arguments to their previous values
	 */
	async set_event_args(
		id: number,
		args: Record<string, unknown>
	): Promise<() => void> {
		if (Object.keys(args).length === 0) return () => {};
		const hold = this.event_args_holds.get(id) ?? {
			count: 0,
			original: {},
			applied: {}
		};
		this.event_args_holds.set(id, hold);
		hold.count++;
		let released = false;
		const release = (): void => {
			if (released) return;
			released = true;
			hold.count--;
			if (hold.count > 0) return;
			const forget = (): void => {
				if (this.event_args_holds.get(id) !== hold) return;
				if (hold.count === 0) {
					this.event_args_holds.delete(id);
				} else {
					// A listener joined while restoring: put its values back
					this.update_state_cb(id, hold.applied, false);
				}
			};
			if (Object.keys(hold.original).length === 0) {
				forget();
				return;
			}
			Promise.resolve(this.update_state_cb(id, hold.original, false)).then(
				forget,
				forget
			);
		};

		try {
			const current_state = await this.get_state_cb?.(id);
			if (!current_state) {
				release();
				return () => {};
			}
			for (const key of Object.keys(args)) {
				if (!(key in hold.original)) {
					hold.original[key] = current_state[key] ?? null;
				}
			}
			hold.applied = args;
			await this.update_state_cb(id, args, false);
		} catch (error) {
			release();
			throw error;
		}
		return release;
	}

	async cancel(ids: number[] | undefined): Promise<void> {
		if (!ids) return;

		// Drop the deferred events before awaiting anything: a cancelled run can
		// finish, and would replay its event, before submission.cancel() returns.
		ids.forEach((id) => this.deferred_events.delete(id));
		for (const id of ids) {
			const submission = this.submissions.get(id);
			if (submission) {
				this.cancelled.add(submission);
				await submission.cancel();
				// Unless a new run of the event (e.g. a WebRTC stream started again)
				// took its place meanwhile
				if (this.submissions.get(id) === submission) {
					this.update_loading_status({
						status: "complete",
						fn_index: id,
						eta: 0,
						queue: false,
						stream_state: null
					});
					this.update_loading_stati_state();
				}
				const target_id = this.submission_trigger_ids.get(id) ?? undefined;
				this.clear_submission(id, submission);
				// Need to trigger any dependencies that are waiting for this one to complete
				const { failure, all } = this.dependencies_by_fn
					.get(id)
					?.get_triggers() || { failure: [], all: [] };
				failure.forEach((dep_id) => {
					this.dispatch({
						type: "fn",
						fn_index: dep_id,
						event_data: null,
						target_id
					});
				});
				all.forEach((dep_id) => {
					this.dispatch({
						type: "fn",
						fn_index: dep_id,
						event_data: null,
						target_id
					});
				});
			}
		}
	}

	dispatch_load_events(
		dependencies: Map<number, Dependency> = this.dependencies_by_fn,
		excluded_fn_indices: Set<number> = new Set()
	) {
		dependencies.forEach((dep) => {
			if (excluded_fn_indices.has(dep.id)) return;
			dep.targets.forEach(([target_id, event_name]) => {
				if (event_name === "load") {
					this.dispatch({
						type: "fn",
						fn_index: dep.id,
						event_data: null,
						target_id: target_id
					});
				}
			});
		});
	}

	get_fns_from_targets(target_id: number): number[] {
		const fn_indices: number[] = [];
		this.dependencies_by_event.forEach((deps, key) => {
			const [, dep_target_id] = key.split("-");
			if (Number(dep_target_id) === target_id) {
				deps.forEach((dep) => {
					fn_indices.push(dep.id);
				});
			}
		});
		return fn_indices;
	}

	close_stream(id: number): void {
		const fn_ids = this.get_fns_from_targets(id);

		for (const fn_id of fn_ids) {
			// Other events of the component (e.g. start_recording) keep running
			if (this.dependencies_by_fn.get(fn_id)?.connection_type !== "stream") {
				continue;
			}
			const submission = this.submissions.get(fn_id);
			if (submission) {
				this.end_stream_run(fn_id, submission);
			}
			// A start still on its way ends as soon as it has a run
			const start = this.starting.get(fn_id);
			if (start) start.stopped = true;

			this.update_loading_status({
				status: "complete",
				fn_index: fn_id,
				eta: 0,
				queue: false,
				stream_state: "closed"
			});
		}

		this.update_loading_stati_state();
	}

	/**
	 * Ends a stream run the page closes. The server still delivers its pending
	 * outputs and then reports how it ended, for `.success()` / `.failure()`.
	 */
	end_stream_run(
		fn_id: number,
		submission: ReturnType<Client["submit"]>
	): void {
		if (this.page_ended.has(submission)) return;
		this.page_ended.add(submission);
		submission.close_stream({ read_to_end: true });
		this.clear_submission(fn_id, submission);
	}

	clear_submission(
		id: number,
		submission?: ReturnType<Client["submit"]>
	): void {
		const registered_submission = this.submissions.get(id);
		if (submission === undefined || registered_submission === submission) {
			this.submissions.delete(id);
			this.submission_trigger_ids.delete(id);
		}
		if (submission) {
			this.active_dependencies.delete(submission);
		} else if (registered_submission) {
			this.active_dependencies.delete(registered_submission);
		}
	}
}

function is_prop_update(payload: unknown): payload is Record<string, unknown> {
	return (
		typeof payload === "object" &&
		payload !== null &&
		"__type__" in payload &&
		payload?.__type__ === "update"
	);
}

function should_dispatch(
	mode: Dependency["trigger_modes"],
	is_running: boolean
): "run" | "skip" | "defer" {
	if (!is_running) return "run";

	if (mode === "always_last") {
		return "defer";
	} else if (mode === "multiple") {
		return "run";
	} else if (mode === "once") {
		return "skip";
	}
	return "run";
}

/**
 * Takes a string of source code and returns a function that can be called with arguments
 * @param source the source code
 * @param backend_fn if there is also a backend function
 * @param input_length the number of inputs
 * @param output_length the number of outputs
 * @returns The function, or null if the source code is invalid or missing
 */
export function process_frontend_fn(
	source: string,
	backend_fn: boolean,
	input_length: number,
	output_length: number
): (...args: unknown[]) => Promise<unknown[]> {
	const wrap = backend_fn ? input_length === 1 : output_length === 1;
	const frontend_fn = create_custom_js_handler(source);

	return async (...args: unknown[]) => {
		const fn_args = args[0] as unknown[];
		const result = await frontend_fn(...fn_args);

		if (typeof result === "undefined") return [];
		return (wrap && !Array.isArray(result) ? [result] : result) as unknown[];
	};
}
