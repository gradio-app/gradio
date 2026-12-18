import type { ClientOptions, Config } from "../types";
import type { Launcher, LauncherOptions, LauncherMessage } from "../launcher/ui";
/** What the launcher shows for this app, or null if the app has nothing for
 * it to show. */
export declare function launcher_options(config: Config): LauncherOptions | null;
/** A null return opts this client out. If the chunk fails, the promise
 * resolves to null so Blocks can restore its footer. */
export declare function mount_launcher(config: Config, enabled?: ClientOptions["launcher"], clear_session?: () => Promise<void>): Promise<Launcher | null> | null;
/** Tells the launcher that the page queued an event. */
export declare function report_launcher_join(root: string, body: {
    fn_index: number;
    data?: unknown[];
    trigger_id?: number | null;
}, event_id: string): void;
/** Passes one of the event's queue messages on to the launcher. */
export declare function report_launcher_message(msg: LauncherMessage): void;
