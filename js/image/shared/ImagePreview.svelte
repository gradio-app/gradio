<script lang="ts">
	import { untrack } from "svelte";
	import type { SelectData } from "@gradio/utils";
	import { uploadToHuggingFace } from "@gradio/utils";
	import {
		BlockLabel,
		Empty,
		IconButton,
		ShareButton,
		IconButtonWrapper,
		FullscreenButton,
		DownloadLink
	} from "@gradio/atoms";
	import type { CustomButton as CustomButtonType } from "@gradio/utils";
	import { Download, Image as ImageIcon } from "@gradio/icons";
	import { get_coordinates_of_clicked_image } from "./utils";
	import Image from "./Image.svelte";

	import type { I18nFormatter } from "@gradio/utils";
	import type { FileData } from "@gradio/client";

	let {
		value,
		live_stream = null,
		alt_text = null,
		label = undefined,
		show_label,
		buttons = [],
		on_custom_button_click = null,
		selectable = false,
		i18n,
		display_icon_button_wrapper_top_corner = false,
		fullscreen = $bindable(false),
		show_button_background = true,
		onselect,
		onfullscreen,
		onshare,
		onerror,
		onload
	}: {
		value: null | FileData;
		live_stream?: MediaStream | null;
		alt_text?: string | null;
		label?: string;
		show_label: boolean;
		buttons?: (string | CustomButtonType)[];
		on_custom_button_click?: ((id: number) => void) | null;
		selectable?: boolean;
		i18n: I18nFormatter;
		display_icon_button_wrapper_top_corner?: boolean;
		fullscreen?: boolean;
		show_button_background?: boolean;
		onselect?: (value: SelectData) => void;
		onfullscreen?: (fullscreen: boolean) => void;
		onshare?: (detail: unknown) => void;
		onerror?: (error: string) => void;
		onload?: () => void;
	} = $props();

	const handle_click = (evt: MouseEvent): void => {
		let coordinates = get_coordinates_of_clicked_image(evt);
		if (coordinates) {
			onselect?.({ index: coordinates, value: null });
		}
	};

	let image_container: HTMLElement;

	// A stream's next output can arrive before its image has loaded, and a new
	// src drops the load in flight, so far from the server the image would
	// never update. Each image loads off screen and shows once loaded; of
	// those that arrive meanwhile, only the latest is kept.
	let shown_url: string | null = $state(null);
	let loading_url: string | null = null;
	let queued_url: string | null = null;

	function load(url: string): void {
		loading_url = url;
		const img = new window.Image();
		img.onload = img.onerror = () => {
			if (loading_url !== url) return;
			shown_url = url;
			loading_url = null;
			const next = queued_url;
			queued_url = null;
			if (next) load(next);
		};
		img.src = url;
	}

	$effect(() => {
		const url = value?.url ?? null;
		untrack(() => {
			if (!url) {
				shown_url = loading_url = queued_url = null;
			} else if (url === shown_url) {
				loading_url = queued_url = null;
			} else if (url === loading_url) {
				queued_url = null;
			} else if (shown_url === null && loading_url === null) {
				shown_url = url;
			} else if (loading_url) {
				queued_url = url;
			} else {
				load(url);
			}
		});
	});

	// The live media of a WebRTC stream
	const live = $derived(live_stream);
	function play_live(node: HTMLVideoElement, stream: MediaStream) {
		node.srcObject = stream;
		node.play().catch(() => {});
		return {
			update(next: MediaStream) {
				if (node.srcObject !== next) {
					node.srcObject = next;
					node.play().catch(() => {});
				}
			}
		};
	}
</script>

<BlockLabel
	{show_label}
	Icon={ImageIcon}
	label={!show_label ? "" : label || i18n("image.image")}
/>
{#if live}
	<!-- svelte-ignore a11y-media-has-caption -->
	<video
		class="live"
		data-testid="live-video"
		autoplay
		muted
		playsinline
		use:play_live={live}
	/>
{:else if value == null || !value?.url}
	<Empty unpadded_box={true} size="large"><ImageIcon /></Empty>
{:else}
	<div class="image-container" bind:this={image_container}>
		<IconButtonWrapper
			display_top_corner={display_icon_button_wrapper_top_corner}
			show_background={show_button_background}
			{buttons}
			{on_custom_button_click}
		>
			{#if buttons.some((btn) => typeof btn === "string" && btn === "fullscreen")}
				<FullscreenButton
					{fullscreen}
					onclick={(is_fullscreen) => {
						fullscreen = is_fullscreen;
						onfullscreen?.(is_fullscreen);
					}}
				/>
			{/if}
			{#if buttons.some((btn) => typeof btn === "string" && btn === "download")}
				<DownloadLink href={value.url} download={value.orig_name || "image"}>
					<IconButton Icon={Download} label={i18n("common.download")} />
				</DownloadLink>
			{/if}
			{#if buttons.some((btn) => typeof btn === "string" && btn === "share")}
				<ShareButton
					{i18n}
					onshare={(detail) => onshare?.(detail)}
					onerror={(detail) => onerror?.(detail)}
					formatter={async (value) => {
						if (!value) return "";
						let url = await uploadToHuggingFace(value, "url");
						return `<img src="${url}" />`;
					}}
					{value}
				/>
			{/if}
		</IconButtonWrapper>
		<button onclick={handle_click}>
			<div class:selectable class="image-frame">
				<Image
					src={shown_url ?? value.url}
					restProps={{ loading: "lazy", alt: alt_text ?? "" }}
					{onload}
				/>
			</div>
		</button>
	</div>
{/if}

<style>
	.live {
		width: var(--size-full);
		height: var(--size-full);
		object-fit: contain;
	}

	.image-container {
		height: 100%;
		position: relative;
		min-width: var(--size-20);
	}

	.image-container button {
		width: var(--size-full);
		height: var(--size-full);
		border-radius: var(--radius-lg);

		display: flex;
		align-items: center;
		justify-content: center;
	}

	.image-frame :global(img) {
		width: var(--size-full);
		height: var(--size-full);
		object-fit: scale-down;
	}

	.selectable {
		cursor: crosshair;
	}

	:global(.fullscreen-controls svg) {
		position: relative;
		top: 0px;
	}

	:global(.image-container:fullscreen) {
		background-color: black;
		display: flex;
		justify-content: center;
		align-items: center;
	}

	:global(.image-container:fullscreen img) {
		max-width: 90vw;
		max-height: 90vh;
		object-fit: scale-down;
	}

	.image-frame {
		width: auto;
		height: 100%;
		display: flex;
		align-items: center;
		justify-content: center;
	}
</style>
