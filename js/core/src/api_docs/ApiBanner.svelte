<script lang="ts">
	import api_logo from "./img/api-logo.svg";
	import { Clear } from "@gradio/icons";
	import { BaseButton } from "@gradio/button";

	let {
		root,
		api_count,
		current_language = "python",
		onclose
	}: {
		root: string;
		api_count: number;
		current_language?:
			| "python"
			| "javascript"
			| "bash"
			| "skill"
			| "mcp"
			| "cli";
		onclose?: (detail?: { api_recorder_visible: boolean }) => void;
	} = $props();
</script>

<h2>
	<img src={api_logo} alt="" />
	<div class="title">
		{#if current_language === "mcp"}MCP{:else if current_language === "cli"}CLI{:else}API{/if}
		documentation
		<div class="url">
			{root}
		</div>
	</div>
	<span class="counts">
		{#if current_language !== "mcp" && current_language !== "cli"}
			<BaseButton
				size="sm"
				variant="secondary"
				elem_id="start-api-recorder"
				onclick={() => onclose?.({ api_recorder_visible: true })}
			>
				<div class="loading-dot self-baseline"></div>
				<p class="self-baseline btn-text">API Recorder</p>
			</BaseButton>
		{/if}
		<p>
			<span class="url">{api_count}</span>
			{#if current_language === "mcp"}MCP Tool{:else if current_language === "cli"}CLI
				endpoint{:else}API endpoint{/if}{#if api_count > 1}s{/if}<br />
		</p>
	</span>
</h2>

<button aria-label="Close" onclick={() => onclose?.()}>
	<Clear />
</button>

<style>
	h2 {
		display: flex;
		color: var(--body-text-color);
		font-weight: var(--weight-semibold);
		gap: var(--size-4);
	}

	h2 img {
		margin-right: var(--size-2);
		width: var(--size-4);
		display: inline-block;
	}

	.url {
		color: var(--color-accent);
		font-weight: normal;
	}

	button {
		position: absolute;
		top: var(--size-5);
		right: var(--size-6);
		width: var(--size-4);
		color: var(--body-text-color);
	}

	button:hover {
		color: var(--color-accent);
	}

	@media (--screen-md) {
		button {
			top: var(--size-6);
		}

		h2 img {
			width: var(--size-5);
		}
	}

	.counts {
		margin-top: auto;
		margin-right: var(--size-8);
		margin-bottom: auto;
		margin-left: auto;
		color: var(--body-text-color);
		font-weight: var(--weight-light);
		display: flex;
		flex-direction: row;
		gap: 0.5rem;
	}

	.loading-dot {
		position: relative;
		left: -9999px;
		width: 12px;
		height: 12px;
		border-radius: 6px;
		background-color: #fd7b00;
		color: #fd7b00;
		box-shadow: 9999px 0 0 -1px;
		margin-right: 0.3rem;
	}

	.self-baseline {
		align-self: baseline;
	}
	.title {
		display: flex;
		flex-direction: row;
		gap: 0.5rem;
	}
	.btn-text {
		font-size: var(--text-lg);
	}
</style>
