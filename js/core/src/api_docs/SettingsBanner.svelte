<script lang="ts">
	import { _ } from "svelte-i18n";
	import settings_logo from "./img/settings-logo.svg";
	import Clear from "./img/clear.svelte";

	let { root, onclose }: { root: string; onclose?: () => void } = $props();
</script>

<h2>
	<img src={settings_logo} alt="" />
	<div class="title">
		{$_("common.settings")}
		<div class="url">
			{root}
		</div>
	</div>
</h2>

<button aria-label="Close" onclick={() => onclose?.()}>
	<Clear />
</button>

<style>
	h2 {
		display: flex;
		color: var(--body-text-color);
		font-weight: var(--weight-semibold);
		font-size: 16px;
		padding-right: 28px;
		align-items: center;
		gap: var(--size-3);
	}

	h2 img {
		width: var(--size-4);
		display: inline-block;
		margin-top: 0.1rem;
	}

	.url {
		color: color-mix(
			in srgb,
			var(--body-text-color) 75%,
			var(--background-fill-primary)
		);
		font-weight: normal;
		font-size: 13px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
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
	.title {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
</style>
