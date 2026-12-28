import { initialize_console_forwarding_on_space } from "./helpers/console_forward";

export { Client } from "./client";

export { predict } from "./utils/predict";
export { submit } from "./utils/submit";
export { upload_files } from "./utils/upload_files";
export { FileData, upload, prepare_files } from "./upload";
export { handle_file } from "./helpers/data";
export type { ResumableJob } from "./utils/session";
export { get_zerogpu_origin } from "./helpers/zerogpu";
export {
	initialize_console_forwarding,
	is_console_forward_origin_allowed
} from "./helpers/console_forward";

// custom pages such as gr.Server ones capture from the moment they import the client
initialize_console_forwarding_on_space();
export {
	apply_run_history_replay,
	clear_run_history,
	consume_run_history_replay,
	delete_run_history,
	load_run_history,
	on_run_history_change,
	read_run_history,
	read_run_history_storage,
	run_history_url,
	set_run_history_storage,
	SPACES_STORAGE_BUCKET,
	stage_run_history_replay,
	type ReplayTarget,
	type RunHistoryStorage,
	type RunHistoryScope,
	type StoredRunComponent,
	type StoredRun
} from "./utils/run_history";
export {
	asset_url,
	connect_bucket,
	disconnect_bucket,
	fetch_asset_url,
	is_valid_bucket_id,
	list_bucket_records,
	list_user_buckets,
	type HistoryRecord,
	type HistoryResult
} from "./utils/bucket_sync";
export { spaces_storage_headers } from "./helpers/spaces_storage";

export type {
	SpaceStatus,
	StatusMessage,
	Status,
	client_return,
	UploadResponse,
	RenderMessage,
	LogMessage,
	Payload,
	Config,
	StreamTransport,
	ValidationError
} from "./types";

export { MISSING_CREDENTIALS_MSG } from "./constants";

// todo: remove in @gradio/client v1.0
export { client } from "./client";
export { duplicate_space as duplicate } from "./client";
