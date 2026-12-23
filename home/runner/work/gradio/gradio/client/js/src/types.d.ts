import { hardware_types } from "./helpers/spaces";
import type { SvelteComponent } from "svelte";
import type { ComponentType } from "svelte";
export interface ApiData {
    label: string;
    parameter_name: string;
    parameter_default?: any;
    parameter_has_default?: boolean;
    type: {
        type: any;
        description: string;
    };
    component: string;
    example_input?: any;
    python_type: {
        type: string;
        description: string;
    };
    serializer: string;
}
export interface JsApiData {
    label: string;
    parameter_name: string;
    parameter_default?: any;
    parameter_has_default?: boolean;
    type: string;
    description: string;
    component: string;
    example_input?: any;
    serializer: string;
    python_type: {
        type: string;
        description: string;
    };
}
export interface EndpointInfo<T extends ApiData | JsApiData> {
    description?: string | null;
    parameters: T[];
    returns: T[];
    type?: DependencyTypes;
    /** Set when the endpoint's function takes a `gr.OAuthToken`. */
    oauth_token?: "required" | "optional";
}
export interface ApiInfo<T extends ApiData | JsApiData> {
    named_endpoints: Record<string, EndpointInfo<T>>;
    unnamed_endpoints: Record<string, EndpointInfo<T>>;
}
export interface BlobRef {
    path: string[];
    type: string | undefined;
    blob: Blob | File | false;
}
export type DataType = string | Buffer | Record<string, any> | any[];
export declare class Command {
    type: string;
    command: string;
    meta: {
        path: string;
        name: string;
        orig_path: string;
    };
    fileData?: FileData;
    constructor(command: string, meta: {
        path: string;
        name: string;
        orig_path: string;
    });
}
export type SubmitFunction = (endpoint: string | number, data?: unknown[] | Record<string, unknown>, event_data?: unknown, trigger_id?: number | null, all_events?: boolean, additional_headers?: Record<string, string>) => SubmitIterable<GradioEvent>;
export type PredictFunction = <T = unknown>(endpoint: string | number, data?: unknown[] | Record<string, unknown>, event_data?: unknown) => Promise<PredictReturn<T>>;
export type client_return = {
    config: Config | undefined;
    predict: PredictFunction;
    submit: SubmitFunction;
    component_server: (component_id: number, fn_name: string, data: unknown[]) => any;
    view_api: (_fetch: typeof fetch) => Promise<ApiInfo<JsApiData>>;
};
export interface SubmitIterable<T> extends AsyncIterable<T> {
    [Symbol.asyncIterator](): SubmitIterable<T>;
    next: () => Promise<IteratorResult<T, unknown>>;
    throw: (value: unknown) => Promise<IteratorResult<T, unknown>>;
    return: () => Promise<IteratorReturnResult<undefined>>;
    cancel: () => Promise<void>;
    event_id: () => string;
    send_chunk: (payload: Record<string, unknown>) => void;
    wait_for_id: () => Promise<string | null>;
    acknowledge: () => Promise<void>;
    close_stream: (options?: {
        read_to_end?: boolean;
        keepalive?: boolean;
    }) => void;
}
export type PredictReturn<T = unknown> = {
    type: EventType;
    time: Date;
    data: T;
    endpoint: string;
    fn_index: number;
};
export type SpaceStatus = SpaceStatusNormal | SpaceStatusError;
export interface SpaceStatusNormal {
    status: "sleeping" | "running" | "building" | "error" | "stopped" | "starting";
    detail: "SLEEPING" | "RUNNING" | "RUNNING_BUILDING" | "BUILDING" | "APP_STARTING" | "NOT_FOUND";
    load_status: "pending" | "error" | "complete" | "generating";
    message: string;
}
export interface SpaceStatusError {
    status: "space_error" | "paused";
    detail: "NO_APP_FILE" | "CONFIG_ERROR" | "BUILD_ERROR" | "RUNTIME_ERROR" | "PAUSED";
    load_status: "error";
    message: string;
    discussions_enabled: boolean;
}
export type SpaceStatusCallback = (a: SpaceStatus) => void;
export interface Config {
    deep_link_state?: "none" | "valid" | "invalid";
    auth_required?: true;
    app_id?: string;
    /** Identifies the app's structure, the same across restarts and replicas. */
    app_key?: string;
    /** False if the app turned off resuming sessions on reload. */
    resume_sessions?: boolean;
    /** Who the session belongs to (the `auth` user or the Hugging Face account). */
    session_user?: string | null;
    analytics_enabled: boolean;
    connect_heartbeat: boolean;
    dev_mode: boolean;
    auth_message: string;
    components: ComponentMeta[];
    css: string | null;
    js: string | null;
    head: string | null;
    dependencies: Dependency[];
    enable_queue: boolean;
    show_error: boolean;
    layout: any;
    mode: "blocks" | "interface" | "chat_interface" | "server";
    root: string;
    root_url?: string;
    theme: string;
    title: string;
    version: string;
    space_id: string | null;
    is_space: boolean;
    is_colab: boolean;
    footer_links: string[];
    stylesheets: string[];
    current_page: string;
    page: Record<string, {
        components: number[];
        dependencies: number[];
        layout: any;
    }>;
    pages: [string, string, boolean][];
    protocol: "sse_v3" | "sse_v2.1" | "sse_v2" | "sse_v1" | "sse" | "ws";
    supported_protocols?: ("sse_v3" | "sse_v4")[];
    browser_streams?: "auto" | "per_event" | "per_session";
    max_file_size?: number;
    theme_hash?: number;
    username: string | null;
    api_prefix?: string;
    fill_height?: boolean;
    fill_width?: boolean;
    pwa?: boolean;
    i18n_translations?: Record<string, Record<string, string>> | null;
    mcp_server?: boolean;
    /**
     * Whether the app permits its runs being saved in the browser. Set from
     * `run_history` on `launch()`; absent on apps served by older versions of
     * Gradio, which is treated as permitted.
     */
    run_history?: boolean;
    /**
     * Whether visitors can sign in with Hugging Face: the app has a
     * `gr.LoginButton` and runs on a Space. Elsewhere sign-in is mocked.
     */
    oauth_available?: boolean;
}
export interface ComponentMeta {
    type: string;
    id: number;
    has_modes: boolean;
    props: SharedProps;
    instance: SvelteComponent;
    component: ComponentType<SvelteComponent>;
    documentation?: Documentation;
    children?: ComponentMeta[];
    parent?: ComponentMeta;
    value?: any;
    component_class_id: string;
    key: string | number | null;
    rendered_in?: number;
}
interface SharedProps {
    elem_id?: string;
    elem_classes?: string[];
    components?: string[];
    server_fns?: string[];
    interactive: boolean;
    visible: boolean | "hidden";
    [key: string]: unknown;
    root_url?: string;
}
export interface Documentation {
    type?: TypeDescription;
    description?: TypeDescription;
    example_data?: string;
}
interface TypeDescription {
    input_payload?: string;
    response_object?: string;
    payload?: string;
}
export interface Dependency {
    id: number;
    targets: [number, string][];
    inputs: number[];
    outputs: number[];
    backend_fn: boolean;
    js: string | null;
    scroll_to_output: boolean;
    trigger: "click" | "load" | string;
    max_batch_size: number;
    show_progress: "full" | "minimal" | "hidden";
    show_progress_on: number[] | null;
    frontend_fn: ((...args: unknown[]) => Promise<unknown[]>) | null;
    status?: string;
    queue: boolean | null;
    every: number | null;
    batch: boolean;
    api_name: string | null;
    cancels: number[];
    types: DependencyTypes;
    collects_event_data: boolean;
    pending_request?: boolean;
    trigger_after?: number;
    trigger_only_on_success?: boolean;
    trigger_only_on_failure?: boolean;
    trigger_mode: "once" | "multiple" | "always_last";
    final_event: Payload | null;
    api_visibility: "public" | "private" | "undocumented";
    rendered_in: number | null;
    render_id: number | null;
    connection: "stream" | "sse";
    time_limit: number;
    stream_every: number;
    /** Set by .stream(transport=...) */
    transport?: StreamTransport | null;
    like_user_message: boolean;
    event_specific_args: string[];
    component_prop_inputs: number[];
    launcher_hidden?: boolean;
    launcher_api?: number;
    launcher_message_output?: number;
}
/** How a WebRTC stream connects (see .stream(transport=...)). */
export interface StreamTransport {
    type: "webrtc";
    mode: "send-receive" | "send" | "receive";
    /** The kinds of media the page sends. */
    input_media: ("video" | "audio")[];
    /** The kinds of media the page receives. */
    output_media: ("video" | "audio")[];
    media_output: number | null;
    media_input?: number | null;
    /** Passed to `RTCRtpSender.setParameters` for the tracks the page sends. */
    rtp_params?: Record<string, any>;
}
export interface DependencyTypes {
    generator: boolean;
    cancel: boolean;
}
export interface Payload {
    fn_index: number;
    data: unknown[];
    time?: Date;
    event_data?: unknown;
    trigger_id?: number | null;
    oauth_token?: string;
}
export interface PostResponse {
    error?: string;
    [x: string]: any;
}
export interface UploadResponse {
    error?: string;
    files?: string[];
}
export interface DuplicateOptions extends ClientOptions {
    private?: boolean;
    hardware?: (typeof hardware_types)[number];
    timeout?: number;
}
export interface ClientOptions {
    token?: `hf_${string}`;
    /**
     * @deprecated Use `token` instead. Kept as an alias so that code written
     * for older versions of the client keeps working.
     */
    hf_token?: `hf_${string}`;
    status_callback?: SpaceStatusCallback | null;
    auth?: [string, string] | null;
    with_null_state?: boolean;
    events?: EventType[];
    headers?: Record<string, string> | Headers;
    query_params?: Record<string, string>;
    session_hash?: string;
    resume_sessions?: boolean;
    cookies?: string;
    credentials?: RequestCredentials;
    /**
     * A Hugging Face token passed to the app's own code, for endpoints whose
     * function takes a `gr.OAuthToken`. Unlike `token`, which only authenticates
     * you to the app, this lets the app act on your behalf, so it is sent only to
     * endpoints that declare they need it.
     */
    oauth_token?: string;
    /**
     * Whether to save each call's inputs and outputs to the history destination
     * selected in this browser (local storage by default, or a connected bucket).
     * Defaults to true, and only ever applies in a browser: in Node there is no
     * selected destination and nothing is recorded. The app can turn it off for
     * everyone with `run_history=False` on `launch()`, which takes precedence.
     */
    record_history?: boolean;
    /**
     * Whether to show the Gradio launcher, the tab in the bottom-right corner
     * that shows this page's running events and the code for the last run, in
     * place of the footer. Defaults to true. It only appears in a browser, on
     * the app's own page (the Blocks page, or a gr.Server app's frontend), and
     * false opts out just this client. The app can turn it off for everyone
     * with `footer_links=[]`.
     */
    launcher?: boolean | {
        /** Initial corner, before a visitor chooses one. */
        position?: "bottom-left" | "bottom-right";
        /** Public endpoints called in the background, e.g. ["/whoami"]. */
        exclude?: string[];
    };
}
export interface FileData {
    name: string;
    orig_name?: string;
    size?: number;
    data: string;
    blob?: File;
    is_file?: boolean;
    mime_type?: string;
    alt_text?: string;
}
export type EventType = "data" | "status" | "log" | "render";
export interface EventMap {
    data: PayloadMessage;
    status: StatusMessage;
    log: LogMessage;
    render: RenderMessage;
}
export type GradioEvent = {
    [P in EventType]: EventMap[P];
}[EventType];
export interface Log {
    log: string;
    title: string;
    level: "warning" | "info" | "success" | "error";
}
export interface Render {
    data: {
        components: any[];
        layout: any;
        dependencies: Dependency[];
        render_id: number;
    };
}
export interface ValidationError {
    is_valid: boolean;
    message: string;
}
export interface Status {
    queue: boolean;
    code?: string;
    success?: boolean;
    stage: "pending" | "error" | "complete" | "generating" | "streaming";
    duration?: number;
    visible?: boolean;
    broken?: boolean;
    size?: number;
    position?: number;
    eta?: number;
    title?: string;
    message?: string | ValidationError[];
    progress_data?: {
        progress: number | null;
        index: number | null;
        length: number | null;
        unit: string | null;
        desc: string | null;
    }[];
    time?: Date;
    changed_state_ids?: number[];
    time_limit?: number;
    session_not_found?: boolean;
    used_cache?: "full" | "partial" | null;
    cache_duration?: number;
    avg_time?: number;
    /** The stream ended for good: its generator returned or failed, or its time ran out with `on_time_limit="stop"`. Otherwise it joins the queue again; a WebRTC stream ended for good unless it handed its slot over at its time limit. */
    stream_ended?: boolean;
    /** A WebRTC stream that handed its slot over at its time limit joins the queue again (see `submit()` over WebRTC); its place in line follows. */
    rejoining?: boolean;
}
export interface StatusMessage extends Status {
    type: "status";
    endpoint: string;
    fn_index: number;
    original_msg?: string;
}
export interface PayloadMessage extends Payload {
    type: "data";
    endpoint: string;
    fn_index: number;
}
export interface LogMessage extends Log {
    type: "log";
    endpoint: string;
    fn_index: number;
    duration: number | null;
    visible: boolean;
}
export interface RenderMessage extends Render {
    type: "render";
    endpoint: string;
    fn_index: number;
}
export {};
