import { test, expect } from "@self/tootils";

test("renders the correct elements", async ({ page }) => {
	const textbox = await page.getByLabel("Name");

	await textbox.fill("Frank");
	await expect(await textbox).toHaveValue("Frank");
	await expect(await page.getByLabel("Output")).toHaveValue(
		"Welcome! This page has loaded for Frank"
	);
});

test("renders the launcher without flashing the legacy footer", async ({
	page
}) => {
	const response = await page.request.get(page.url());
	const initial_html = await response.text();

	expect(initial_html).not.toContain('aria-label="Gradio footer navigation"');
	await expect(page.locator("footer")).toHaveCount(0);
	await expect(
		page
			.locator("gradio-launcher")
			.getByRole("button", { name: "Gradio launcher" })
	).toBeVisible();
});

test("keeps footer links available if the launcher fails to mount", async ({
	page
}) => {
	// Fail launcher creation without relying on the SPA or SSR chunk names.
	await page.addInitScript(() => {
		customElements.define(
			"gradio-launcher",
			class extends HTMLElement {
				static disabledFeatures = ["shadow"];
			}
		);
	});
	await page.reload();
	await expect(
		page.locator("footer").getByRole("button", { name: /Settings/ })
	).toBeVisible();
	await expect(page.locator("gradio-launcher")).toHaveCount(0);
});

test("API links open the compact launcher with the requested language", async ({
	page
}) => {
	const url = new URL(page.url());
	url.searchParams.set("view", "api");
	url.searchParams.set("lang", "javascript");
	await page.goto(url.href);
	const launcher = page.locator("gradio-launcher");
	await expect(launcher.locator("pre")).toContainText("Client.connect");
	await expect(launcher.locator(".source")).toHaveText("Example");
	await expect(page.locator(".api-docs")).toHaveCount(0);
	await launcher.getByTitle("Close").click();
	await expect(page).not.toHaveURL(/view=api/);
});
