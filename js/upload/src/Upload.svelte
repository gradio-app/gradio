<script lang="ts">
	import { tick } from "svelte";
	import type { FileData } from "@gradio/client";
	import { prepare_files, type Client } from "@gradio/client";
	import UploadProgress from "./UploadProgress.svelte";
	import {
		create_drag,
		invalid_file_type_message,
		is_valid_mimetype
	} from "./utils";

	const { drag, open_file_upload: _open_file_upload } = create_drag();

	let {
		filetype = null,
		dragging = $bindable(false),
		boundedheight = true,
		center = true,
		flex = true,
		file_count = "single",
		disable_click = false,
		root,
		hidden = false,
		format = "file",
		uploading = $bindable(false),
		show_progress = true,
		max_file_size = null,
		upload,
		stream_handler,
		icon_upload = false,
		height = undefined,
		aria_label = undefined,
		tab_index = 0,
		container_element = "button",
		upload_promise = $bindable(),
		onload,
		onerror,
		children
	}: {
		filetype?: string | string[] | null;
		dragging?: boolean;
		boundedheight?: boolean;
		center?: boolean;
		flex?: boolean;
		file_count?: "single" | "multiple" | "directory";
		disable_click?: boolean;
		root: string;
		hidden?: boolean;
		format?: "blob" | "file";
		uploading?: boolean;
		show_progress?: boolean;
		max_file_size?: number | null;
		upload: Client["upload"];
		stream_handler: Client["stream"];
		icon_upload?: boolean;
		height?: number | string | undefined;
		aria_label?: string | undefined;
		tab_index?: number;
		container_element?: "button" | "div";
		upload_promise?: Promise<(FileData | null)[]> | null;
		onload?: (data: any) => void;
		onerror?: (error: string) => void;
		children?: import("svelte").Snippet;
	} = $props();

	export function open_upload(): void {
		_open_file_upload();
	}

	let upload_id = "";
	let file_data: FileData[];
	let accept_file_types: string | null = $state(null);
	let use_post_upload_validation: boolean | null = null;

	const get_ios = (): boolean => {
		if (typeof navigator !== "undefined") {
			const userAgent = navigator.userAgent.toLowerCase();
			return userAgent.indexOf("iphone") > -1 || userAgent.indexOf("ipad") > -1;
		}
		return false;
	};

	let ios = get_ios();

	const validFileTypes = ["image", "video", "audio", "text", "file"];
	const process_file_type = (type: string): string => {
		if (ios && type.startsWith(".")) {
			use_post_upload_validation = true;
			return type;
		}
		if (ios && type.includes("file/*")) {
			return "*";
		}
		if (type.startsWith(".") || type.endsWith("/*")) {
			return type;
		}
		if (validFileTypes.includes(type)) {
			return type + "/*";
		}
		return "." + type;
	};

	$effect(() => {
		if (filetype == null) {
			accept_file_types = null;
		} else if (typeof filetype === "string") {
			accept_file_types = process_file_type(filetype);
		} else if (ios && filetype.includes("file/*")) {
			accept_file_types = "*";
		} else {
			const processed = filetype.map(process_file_type);
			accept_file_types = processed.join(", ");
		}
	});

	export function paste_clipboard(): void {
		navigator.clipboard.read().then(async (items) => {
			for (let i = 0; i < items.length; i++) {
				const type = items[i].types.find((t) => t.startsWith("image/"));
				if (type) {
					items[i].getType(type).then(async (blob) => {
						const file = new File(
							[blob],
							`clipboard.${type.replace("image/", "")}`
						);
						await load_files([file]);
					});
					break;
				}
			}
		});
	}

	export function open_file_upload(): void {
		_open_file_upload();
	}

	async function handle_upload(
		file_data: FileData[],
		_upload_id?: string
	): Promise<(FileData | null)[]> {
		if (!_upload_id) {
			upload_id = Math.random().toString(36).substring(2, 15);
		} else {
			upload_id = _upload_id;
		}

		await tick();
		uploading = true;
		upload_promise = new Promise(async (resolve) => {
			try {
				const _file_data =
					(await upload(
						file_data,
						root,
						upload_id,
						max_file_size ?? Infinity
					)) || [];
				if (file_count === "single") {
					if (_file_data[0] !== undefined) onload?.(_file_data[0]);
				} else {
					onload?.(_file_data);
				}
				resolve(_file_data);
				uploading = false;
			} catch (e) {
				onerror?.((e as Error).message);
				uploading = false;
				resolve([]);
			}
		});

		return upload_promise;
	}

	export async function load_files(
		files: File[] | Blob[],
		upload_id?: string
	): Promise<(FileData | null)[] | void> {
		if (!files.length) {
			return;
		}
		let _files: File[] = files.map(
			(f) =>
				new File([f], f instanceof File ? f.name : "file", { type: f.type })
		);

		if (ios && use_post_upload_validation) {
			const invalid_files: File[] = [];
			_files = _files.filter((file) => {
				if (is_valid_file(file)) {
					return true;
				}
				invalid_files.push(file);
				return false;
			});
			if (invalid_files.length) {
				onerror?.(invalid_file_type_message(invalid_files, filetype));
			}

			if (_files.length === 0) {
				return [];
			}
		}

		file_data = await prepare_files(_files);
		return await handle_upload(file_data, upload_id);
	}

	function is_valid_file(file: File): boolean {
		if (!filetype) return true;

		const allowed_types = Array.isArray(filetype) ? filetype : [filetype];

		return allowed_types.some((type) => {
			const processed_type = process_file_type(type);

			if (processed_type.startsWith(".")) {
				return file.name.toLowerCase().endsWith(processed_type.toLowerCase());
			}

			if (processed_type === "*") {
				return true;
			}

			if (processed_type.endsWith("/*")) {
				const [category] = processed_type.split("/");
				return file.type.startsWith(category + "/");
			}

			return file.type === processed_type;
		});
	}

	async function load_files_from_upload(files: File[]): Promise<void> {
		const invalid_files: File[] = [];
		const files_to_load = files.filter((file) => {
			const file_name = file.name.toLowerCase();
			const file_extension = "." + file_name.split(".").pop();
			if (is_valid_mimetype(accept_file_types, file_name, file.type)) {
				return true;
			}
			if (
				Array.isArray(filetype)
					? filetype.includes(file_extension)
					: file_extension === filetype
			) {
				return true;
			}
			invalid_files.push(file);
			return false;
		});
		if (invalid_files.length) {
			onerror?.(invalid_file_type_message(invalid_files, filetype));
		}
		if (format != "blob") {
			await load_files(files_to_load);
		} else {
			if (file_count === "single") {
				onload?.(files_to_load[0]);
				return;
			}
			onload?.(files_to_load);
		}
	}

	export async function load_files_from_drop(e: DragEvent): Promise<void> {
		dragging = false;
		if (!e.dataTransfer?.files) return;
		await load_dropped_files(Array.from(e.dataTransfer.files));
	}

	export async function load_dropped_files(files: File[]): Promise<void> {
		const files_to_load = files.filter(is_valid_file);

		if (format != "blob") {
			await load_files(files_to_load);
		} else {
			if (file_count === "single") {
				onload?.(files_to_load[0]);
				return;
			}
			onload?.(files_to_load);
		}
	}
</script>

{#if filetype === "clipboard"}
	<svelte:element
		this={container_element}
		class="upload-container"
		class:hidden
		class:center
		class:boundedheight
		class:flex
		class:icon-mode={icon_upload}
		style:height={icon_upload
			? ""
			: height
				? typeof height === "number"
					? height + "px"
					: height
				: "100%"}
		role={container_element === "div" ? "none" : undefined}
		tabindex={container_element === "button"
			? hidden
				? -1
				: tab_index
			: undefined}
		onclick={paste_clipboard}
		aria-label={container_element === "button"
			? aria_label || "Paste from clipboard"
			: undefined}
	>
		{#if children}{@render children()}{/if}
	</svelte:element>
{:else if uploading && show_progress}
	{#if !hidden}
		<UploadProgress {root} {upload_id} files={file_data} {stream_handler} />
	{/if}
{:else}
	<svelte:element
		this={container_element}
		class="upload-container"
		class:hidden
		class:center
		class:boundedheight
		class:flex
		class:disable_click
		class:icon-mode={icon_upload}
		style:height={icon_upload
			? ""
			: height
				? typeof height === "number"
					? height + "px"
					: height
				: "100%"}
		role={container_element === "div" ? "none" : undefined}
		tabindex={container_element === "button"
			? hidden
				? -1
				: tab_index
			: undefined}
		use:drag={{
			on_drag_change: (d) => (dragging = d),
			on_files: (files) => load_files_from_upload(files),
			accepted_types: accept_file_types,
			mode: file_count,
			disable_click
		}}
		aria-label={container_element === "button"
			? aria_label || "Click to upload or drop files"
			: undefined}
		aria-dropeffect={container_element === "button" ? "copy" : undefined}
	>
		{#if children}{@render children()}{/if}
	</svelte:element>
{/if}

<style>
	.upload-container {
		cursor: pointer;
		width: var(--size-full);
	}

	.center {
		display: flex;
		justify-content: center;
	}
	.flex {
		display: flex;
		flex-direction: column;
		justify-content: center;
		align-items: center;
	}
	.hidden {
		display: none;
		position: absolute;
		flex-grow: 0;
	}

	.hidden :global(svg) {
		display: none;
	}

	.disable_click {
		cursor: default;
	}

	.icon-mode {
		position: absolute !important;
		width: var(--size-4);
		height: var(--size-4);
		padding: 0;
		min-height: 0;
		border-radius: var(--radius-circle);
	}

	.icon-mode :global(svg) {
		width: var(--size-4);
		height: var(--size-4);
	}
</style>
