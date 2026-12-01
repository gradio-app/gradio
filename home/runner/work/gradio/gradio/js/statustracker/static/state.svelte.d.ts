import type { ILoadingStatus, LoadingStatusArgs } from "./types.js";
export declare class LoadingStatus {
    current: Record<string, ILoadingStatus>;
    fn_outputs: Record<number, number[]>;
    fn_inputs: Record<number, number[]>;
    /** The latest status of each fn still running, per output, oldest first */
    running_fns: Map<number, Map<number, ILoadingStatus>>;
    show_progress: Record<number, "full" | "minimal" | "hidden">;
    cache_event_id: number;
    register(dependency_id: number, outputs: number[], inputs: number[], show_progress: "full" | "minimal" | "hidden"): void;
    /**
     * Move in-flight loading status from old component ids to new ones after a
     * hot-reload remounts the UI with fresh ids.
     */
    remap_ids(fn_index: number, old_outputs: number[], new_outputs: number[], old_inputs: number[], new_inputs: number[]): void;
    clear(id: number): void;
    update(args: LoadingStatusArgs): void;
    is_running(fn_index: number): boolean;
    /**
     * Record an fn's status for an output and return what the output shows:
     * while any fn writing it is still running, the newest status of those
     * that show progress (or the newest one if none do), otherwise this one.
     */
    track_output(id: number, entry: ILoadingStatus): ILoadingStatus;
    set_status(id: number, status: ILoadingStatus["status"]): void;
    resolve_args(args: LoadingStatusArgs): {
        id: number;
        queue_position: number | null;
        queue_size: number | undefined;
        eta: number | null;
        status: "pending" | "error" | "complete" | "generating" | "streaming";
        message: string | null;
        progress: {
            progress: number | null;
            index: number | null;
            length: number | null;
            unit: string | null;
            desc: string | null;
        }[] | null;
        stream_state: "open" | "closed" | "waiting" | "ended" | null;
        time_limit: number | null;
        type: "input" | "output" | "skip";
        used_cache: "full" | "partial" | null;
        cache_duration: number | null;
        avg_time: number | null;
    }[];
}
