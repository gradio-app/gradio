import type { ApiData, ApiInfo, ClientOptions, Config, DuplicateOptions, EndpointInfo, JsApiData, PredictReturn, SpaceStatus, Status, UploadResponse, SubmitIterable, GradioEvent } from "./types";
import { mount_launcher } from "./utils/launcher";
import { FileData } from "./upload";
import { type ResumableJob } from "./utils/session";
import { SessionStore } from "./utils/session_store";
export declare class Client {
    app_reference: string;
    options: ClientOptions;
    deep_link: string | null;
    page: string | null;
    config: Config | undefined;
    /** Whether this page shows the Gradio launcher, the tab in the
     * bottom-right corner that takes the place of the footer. */
    launcher: ReturnType<typeof mount_launcher>;
    get has_launcher(): boolean;
    api_prefix: string;
    api_info: ApiInfo<JsApiData> | undefined;
    api_map: Record<string, number>;
    session_hash: string;
    jwt: string | false;
    last_status: Record<string, Status["stage"]>;
    /** The `gr.State` values the server keeps in this client. */
    session_store: SessionStore;
    private cookies;
    session_restored: boolean;
    restored_renders: Set<number>;
    stream_status: {
        open: boolean;
    };
    closed: boolean;
    pending_stream_messages: Record<string, any[]>;
    pending_diff_streams: Record<string, any[][]>;
    event_callbacks: Record<string, (data?: unknown) => Promise<void>>;
    unclosed_events: Set<string>;
    acknowledged_events: Set<string>;
    events_to_resume: Set<string>;
    stream_reconnect_attempts: number;
    stream_reconnect_timer: ReturnType<typeof setTimeout> | null;
    heartbeat_event: EventSource | null;
    heartbeat_controller: AbortController | null;
    heartbeat_attempts: number;
    heartbeat_retry_timer: ReturnType<typeof setTimeout> | null;
    heartbeat_wanted: boolean;
    abort_controller: AbortController | null;
    stream_instance: EventSource | null;
    own_stream_controllers: Set<AbortController>;
    current_payload: any;
    get_url_config(url?: string | null): Config;
    get_page_config(page: string): Config;
    fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response>;
    stream(url: URL, abort_controller?: AbortController, on_close?: (error?: unknown) => void): EventSource;
    view_api: () => Promise<ApiInfo<JsApiData>>;
    upload_files: (root_url: string, files: (Blob | File)[], upload_id?: string) => Promise<UploadResponse>;
    upload: (file_data: FileData[], root_url: string, upload_id?: string, max_file_size?: number) => Promise<(FileData | null)[] | null>;
    handle_blob: (endpoint: string, data: unknown[], endpoint_info: EndpointInfo<ApiData | JsApiData>) => Promise<unknown[]>;
    post_data: (url: string, body: unknown, additional_headers?: any, keepalive?: boolean, signal?: AbortSignal) => Promise<unknown[]>;
    submit: (endpoint: string | number, data: unknown[] | Record<string, unknown> | undefined, event_data?: unknown, trigger_id?: number | null, all_events?: boolean, additional_headers?: Record<string, string>) => SubmitIterable<GradioEvent>;
    resume_jobs: (jobs?: ResumableJob[]) => SubmitIterable<GradioEvent>[];
    predict: <T = unknown>(endpoint: string | number, data: unknown[] | Record<string, unknown> | undefined, event_data?: unknown) => Promise<PredictReturn<T>>;
    open_stream: () => Promise<void>;
    private resolve_config;
    private resolve_cookies;
    constructor(app_reference: string, options?: ClientOptions);
    private init;
    /**
     * Whether the server still has this session, and whether it can read
     * gr.State that another process sealed (it shares GRADIO_SECRET_KEY).
     */
    private session_status;
    /**
     * Carry on with the session this tab was using before it was reloaded.
     * Returns whether this tab has shown this page in that session before, so
     * that what the session saved for it can be restored.
     */
    private resume_session;
    _resolve_heartbeat(_config: Config): Promise<void>;
    open_heartbeat(): void;
    heartbeat_closed(controller: AbortController, opened_at: number, error: unknown): void;
    static connect(app_reference: string, options?: ClientOptions): Promise<Client>;
    get_resumable_events(): ResumableJob[];
    reconnect(): Promise<"connected" | "broken" | "changed">;
    /**
     * Clears this tab's session: the outputs and `gr.State` it saved in the
     * browser, and the pointer that a reload would resume. The page should be
     * reloaded afterwards, which then starts a new session from the app's
     * initial values. The server lets the old session go as it does for a
     * closed tab.
     */
    clear_session(): Promise<void>;
    close(): void;
    /**
     * Re-fetch the app config without closing the SSE stream.
     * Used by hot-reload so in-flight generators keep delivering updates.
     */
    refresh(): Promise<Config>;
    set_current_payload(payload: any): void;
    static duplicate(app_reference: string, options?: DuplicateOptions): Promise<Client>;
    private _resolve_config;
    private config_success;
    handle_space_success(status: SpaceStatus): Promise<Config | void>;
    component_server(component_id: number, fn_name: string, data: unknown | {
        binary: boolean;
        data: Record<string, any>;
    }): Promise<unknown>;
    /**
     * Sends a WebRTC stream's SDP offer or a trickled ICE candidate (`type: "ice-candidate"`).
     * Resolves with the server's answer, or undefined if the request failed.
     * @internal Used by `submit()` for endpoints with `transport="webrtc"`.
     */
    webrtc_offer(body: Record<string, unknown>): Promise<Record<string, any> | undefined>;
    /**
     * ICE server configuration for a WebRTC stream whose queue turn has come;
     * `{ error }` if it was not admitted, undefined if the request failed.
     * @internal Used by `submit()` for endpoints with `transport="webrtc"`.
     */
    webrtc_rtc_configuration(webrtc_id: string): Promise<Record<string, any> | undefined>;
    private post_webrtc;
    set_cookies(raw_cookies: string): void;
    private prepare_return_obj;
}
/**
 * @deprecated This method will be removed in v1.0. Use `Client.connect()` instead.
 * Creates a client instance for interacting with Gradio apps.
 *
 * @param {string} app_reference - The reference or URL to a Gradio space or app.
 * @param {ClientOptions} options - Configuration options for the client.
 * @returns {Promise<Client>} A promise that resolves to a `Client` instance.
 */
export declare function client(app_reference: string, options?: ClientOptions): Promise<Client>;
/**
 * @deprecated This method will be removed in v1.0. Use `Client.duplicate()` instead.
 * Creates a duplicate of a space and returns a client instance for the duplicated space.
 *
 * @param {string} app_reference - The reference or URL to a Gradio space or app to duplicate.
 * @param {DuplicateOptions} options - Configuration options for the client.
 * @returns {Promise<Client>} A promise that resolves to a `Client` instance.
 */
export declare function duplicate_space(app_reference: string, options: DuplicateOptions): Promise<Client>;
export type ClientInstance = Client;
