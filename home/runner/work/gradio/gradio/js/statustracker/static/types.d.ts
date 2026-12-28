export interface ILoadingStatus {
    eta: number | null;
    status: "pending" | "error" | "complete" | "generating" | "streaming";
    queue: boolean;
    queue_position: number | null;
    queue_size?: number;
    component_id?: number;
    fn_index: number;
    message?: string | null;
    scroll_to_output?: boolean;
    show_progress?: "full" | "minimal" | "hidden";
    time_limit?: number | null | undefined;
    /** performance.now() when this run first entered pending; survives soft reload. */
    time_start?: number | null;
    /** Total ETA (elapsed + remaining) at last server eta update; survives soft reload. */
    eta_total?: number | null;
    progress?: {
        progress: number | null;
        index: number | null;
        length: number | null;
        unit: string | null;
        desc: string | null;
    }[];
    validation_error?: string | null;
    type: "input" | "output" | "skip";
    stream_state: "open" | "closed" | "waiting" | "ended" | null;
    used_cache?: "full" | "partial" | null;
    cache_duration?: number | null;
    avg_time?: number | null;
    cache_event_id?: number | null;
}
export type LoadingStatusCollection = Record<number, ILoadingStatus>;
export interface LoadingStatusArgs {
    fn_index: ILoadingStatus["fn_index"];
    status: ILoadingStatus["status"];
    queue?: ILoadingStatus["queue"];
    size?: ILoadingStatus["queue_size"];
    position?: ILoadingStatus["queue_position"];
    eta?: ILoadingStatus["eta"];
    message?: ILoadingStatus["message"];
    progress_data?: ILoadingStatus["progress"];
    show_progress?: ILoadingStatus["show_progress"];
    time_limit?: ILoadingStatus["time_limit"];
    type?: "input" | "output" | "skip";
    stream_state: "open" | "closed" | "waiting" | "ended" | null;
    validation_error?: string;
    show_validation_error?: boolean;
    used_cache?: "full" | "partial" | null;
    cache_duration?: number | null;
    avg_time?: number | null;
}
export interface ToastMessage {
    type: "error" | "warning" | "info" | "success";
    title: string;
    message: string;
    id: number;
    duration: number | null;
    visible: boolean;
}
export interface GroupedToastMessage {
    type: "error" | "warning" | "info" | "success";
    messages: ToastMessage[];
    expanded: boolean;
}
