<script lang="ts">
	import { onMount } from "svelte";
	import HistoryStorageControl from "./HistoryStorageControl.svelte";
	import SettingsBanner from "./SettingsBanner.svelte";
	import { BaseDropdown as Dropdown } from "@gradio/dropdown";
	import { BaseCheckbox as Checkbox } from "@gradio/checkbox";
	import { language_choices, changeLocale } from "../i18n";
	import { locale, _ } from "svelte-i18n";
	import { get } from "svelte/store";
	import {
		list_bucket_records,
		on_run_history_change,
		read_run_history,
		read_run_history_storage,
		SPACES_STORAGE_BUCKET,
		run_history_url,
		type RunHistoryStorage
	} from "@gradio/client";
	import record from "./img/record.svg";

	let {
		root,
		run_history_scope,
		run_history_enabled = true,
		space_id,
		pwa_enabled,
		allow_zoom = $bindable(),
		allow_video_trim = $bindable(),
		onclose,
		start_recording,
		clear_session = null,
		i18n
	} = $props();

	let clearing_session = $state(false);

	async function handleClearSession(): Promise<void> {
		if (!clear_session || clearing_session) return;
		clearing_session = true;
		try {
			await clear_session();
		} finally {
			clearing_session = false;
		}
	}

	if (root === "") {
		root = location.protocol + "//" + location.host + location.pathname;
	}
	if (!root.endsWith("/")) {
		root += "/";
	}

	function setTheme(theme: "light" | "dark" | "system") {
		const url = new URL(window.location.href);
		if (theme === "system") {
			url.searchParams.delete("__theme");
			current_theme = "system";
		} else {
			url.searchParams.set("__theme", theme);
			current_theme = theme;
		}
		url.searchParams.delete("view");
		window.location.href = url.toString();
	}

	onMount(() => {
		// document.body.style.overflow = "hidden";
		if ("parentIFrame" in window) {
			window.parentIFrame?.scrollTo(0, 0);
		}
		const url = new URL(window.location.href);
		const theme = url.searchParams.get("__theme");
		current_theme = (theme as "light" | "dark" | "system") || "system";
		let unsubscribe_run_history = (): void => {};
		if (run_history_enabled) {
			void refreshRunCount();
			unsubscribe_run_history = on_run_history_change(() => {
				void refreshRunCount();
			});
		}
		return () => {
			unsubscribe_run_history();
			document.body.style.overflow = "auto";
		};
	});

	let current_locale: string = $state(get(locale) ?? "en");
	let current_theme: "light" | "dark" | "system" = $state("system");
	let run_count = $state(0);
	let history_storage = $state<RunHistoryStorage>({ type: "browser" });
	let run_count_version = 0;

	async function refreshRunCount(): Promise<void> {
		const version = ++run_count_version;
		history_storage = read_run_history_storage(run_history_scope);
		if (history_storage.type === "browser") {
			run_count = read_run_history(run_history_scope).length;
			return;
		}
		const result = await list_bucket_records(root, history_storage.bucket_id);
		if (version !== run_count_version) return;
		run_count = result.ok ? result.data.length : 0;
	}

	function handleLanguageChange(value: string): void {
		const new_locale = value;
		changeLocale(new_locale);
	}

	function handleZoomChange(value: boolean): void {
		allow_zoom = value;
	}

	function handleVideoTrimChange(value: boolean): void {
		allow_video_trim = value;
	}
</script>

<div class="banner-wrap">
	<SettingsBanner onclose={() => onclose()} {root} />
</div>
{#if space_id === null}
	<!-- on Spaces, the theme is set in HF settings -->
	<div class="banner-wrap">
		<h2>{i18n("common.display_theme")}</h2>
		<ul class="padded theme-buttons">
			<li
				class="theme-button {current_theme === 'light'
					? 'current-theme'
					: 'inactive-theme'}"
			>
				<button onclick={() => setTheme("light")}>☀︎ &nbsp;Light</button>
			</li>
			<li
				class="theme-button {current_theme === 'dark'
					? 'current-theme'
					: 'inactive-theme'}"
			>
				<button onclick={() => setTheme("dark")}>⏾ &nbsp; Dark</button>
			</li>
			<li
				class="theme-button {current_theme === 'system'
					? 'current-theme'
					: 'inactive-theme'}"
			>
				<button onclick={() => setTheme("system")}>🖥︎ &nbsp;System</button>
			</li>
		</ul>
	</div>
{/if}
<div class="banner-wrap">
	<h2>{i18n("common.language")}</h2>
	<p class="padded">
		<Dropdown
			label="Language"
			choices={language_choices}
			show_label={false}
			bind:value={current_locale}
			on_change={() => handleLanguageChange(current_locale)}
		/>
	</p>
</div>
<div class="banner-wrap">
	<h2>{i18n("common.pwa")}</h2>
	<p class="padded">
		{#if pwa_enabled}
			You can install this app as a Progressive Web App on your device. Visit <a
				href={root}
				target="_blank">{root}</a
			> and click the install button in the URL address bar of your browser.
		{:else}
			Progressive Web App is not enabled for this app. To enable it, start your
			Gradio app with <code>launch(pwa=True)</code>.
		{/if}
	</p>
</div>
<div class="banner-wrap">
	<h2>{i18n("common.screen_studio")} <span class="beta-tag">beta</span></h2>
	<p class="padded">
		Share this tab to record your app. Select <i>Stop Recording</i> in the
		footer when you finish.
		<br /><br />
		<Checkbox
			label="Include automatic zoom in/out"
			interactive={true}
			value={allow_zoom}
			on_change={handleZoomChange}
		/>
		<Checkbox
			label="Include automatic video trimming"
			interactive={true}
			value={allow_video_trim}
			on_change={handleVideoTrimChange}
		/>
	</p>
	<button
		class="record-button"
		onclick={() => {
			onclose?.();
			start_recording?.();
		}}
	>
		<img src={record} alt="Start Recording" />
		Start Recording
	</button>
</div>
{#if clear_session}
	<div class="banner-wrap session-section">
		<div class="session-heading">
			<div>
				<h2>Session</h2>
				<p>
					This page keeps its outputs and state when you refresh it. Start over
					to clear them and begin a new session from the app's initial values.
				</p>
			</div>
			<button
				class="clear-session-button"
				disabled={clearing_session}
				onclick={handleClearSession}
			>
				{clearing_session ? "Clearing…" : "Clear session"}
			</button>
		</div>
	</div>
{/if}
{#if run_history_enabled}
	<div class="banner-wrap history-section">
		<div class="history-heading">
			<div>
				<h2>Run history ({run_count})</h2>
				<p>Choose where new runs are saved and revisit earlier results.</p>
			</div>
			<a class="run-history-button" href={run_history_url(root)}>
				View run history <span aria-hidden="true">→</span>
			</a>
		</div>
		{#if history_storage.bucket_id !== SPACES_STORAGE_BUCKET}
			<HistoryStorageControl
				{root}
				scope={run_history_scope}
				bind:storage={history_storage}
			/>
		{/if}
	</div>
{/if}

<style>
	.banner-wrap {
		position: relative;
		border-bottom: 1px solid var(--border-color-primary);
		padding: 16px 20px;
	}
	.banner-wrap p {
		color: color-mix(
			in srgb,
			var(--body-text-color) 75%,
			var(--background-fill-primary)
		);
	}

	.banner-wrap h2 {
		font-size: 15px;
		font-weight: 600;
		color: var(--body-text-color);
	}

	a {
		text-decoration: underline;
	}

	.padded {
		padding: 8px 0 0;
	}

	.theme-buttons {
		display: flex;
		gap: 3px;
		margin-top: 8px;
		padding: 3px;
		background: var(--background-fill-secondary);
		border-radius: 8px;
		width: fit-content;
		max-width: 100%;
		flex-wrap: wrap;
	}

	.theme-button,
	.record-button,
	.run-history-button {
		display: flex;
		align-items: center;
		width: fit-content;
		border: 1px solid var(--border-color-primary);
		border-radius: var(--radius-md);
		padding: var(--size-2) var(--size-2-5);
		line-height: 1;
		user-select: none;
		cursor: pointer;
	}

	.theme-button {
		border: 0;
		padding: 0;
	}
	.record-button {
		margin-top: 10px;
	}

	.run-history-button {
		gap: var(--size-1);
		flex: none;
		background: var(--color-accent-soft);
		color: var(--color-accent);
		font-weight: var(--button-large-text-weight);
		text-decoration: none;
	}

	.run-history-button:hover,
	.run-history-button:focus-visible {
		border-color: var(--color-accent);
		background: var(--background-fill-primary);
	}

	.history-heading,
	.session-heading {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--size-4);
	}

	.history-heading h2,
	.session-heading h2 {
		margin: 0;
	}

	.history-heading p,
	.session-heading p {
		margin: var(--size-2) 0 0;
	}

	.clear-session-button {
		flex: none;
		border: 1px solid var(--border-color-primary);
		border-radius: var(--radius-md);
		padding: var(--size-2) var(--size-2-5);
		line-height: 1;
		cursor: pointer;
	}

	.clear-session-button:hover:not(:disabled),
	.clear-session-button:focus-visible {
		border-color: var(--error-border-color, red);
		color: var(--error-text-color, red);
	}

	.clear-session-button:disabled {
		cursor: progress;
		opacity: 0.6;
	}

	.history-heading {
		margin-bottom: var(--size-4);
	}

	.record-button img {
		margin-right: var(--size-1);
		margin-left: var(--size-1);
		width: var(--size-3);
	}
	.record-button:hover {
		border-color: red;
	}

	.current-theme {
		background: var(--background-fill-primary);
		box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12);
		color: var(--body-text-color);
	}

	.inactive-theme {
		color: color-mix(
			in srgb,
			var(--body-text-color) 75%,
			var(--background-fill-primary)
		);
	}

	.inactive-theme:hover,
	.inactive-theme:focus {
		box-shadow: var(--shadow-drop);
		color: var(--body-text-color);
	}

	.theme-button button {
		background: transparent;
		color: inherit;
		font: inherit;
		padding: 7px 10px;
		cursor: pointer;
	}

	.beta-tag {
		vertical-align: middle;
		font-size: var(--text-xs);
		background-color: var(--background-fill-secondary);
		color: color-mix(
			in srgb,
			var(--body-text-color) 75%,
			var(--background-fill-primary)
		);
		padding: 2px 6px;
		border-radius: 10px;
		margin-left: 5px;
		font-weight: normal;
		text-transform: uppercase;
	}

	@media (max-width: 700px) {
		.session-heading,
		.history-heading {
			align-items: flex-start;
			flex-direction: column;
		}

		.run-history-button {
			box-sizing: border-box;
			width: 100%;
			justify-content: center;
		}
	}
</style>
