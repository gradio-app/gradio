import type { Config, Status, LogMessage } from "../types";
type Progress = NonNullable<Status["progress_data"]>[number];
export interface LauncherMessage {
    event_id: string;
    msg?: string;
    rank?: number;
    queue_size?: number;
    progress_data?: Progress[];
    success?: boolean;
    output?: {
        error?: unknown;
        data?: unknown[];
        visible?: boolean;
        title?: string;
        duration?: number | null;
    };
    log?: string;
    level?: LogMessage["level"];
    title?: string;
    visible?: boolean;
    duration?: number | null;
    message?: string;
}
interface Notice {
    type: LogMessage["level"];
    title?: string;
    message: string | DocumentFragment;
    duration?: number | null;
    connectionLost?: boolean;
}
type Labels = {
    locale: string;
    api: string;
    gradio: string;
    code: string;
};
export interface LauncherOptions {
    /** The footer_links items to show: "api", "gradio", "settings", "runs" */
    links: string[];
    /** The app's root URL */
    root: string;
    mode: "blocks" | "server";
    position?: "bottom-left" | "bottom-right";
    exclude?: string[];
}
export interface Launcher {
    join(id: string, name: string | null, data?: unknown[]): void;
    message(msg: LauncherMessage): void;
    set_labels(labels: Labels, change_locale: (locale: string) => void): void;
    notify(notice: Notice): void;
    destroy(): void;
}
export declare function create_launcher(OPTIONS: LauncherOptions, app_config: Config, clear_session?: () => Promise<void>): Launcher;
export {};
