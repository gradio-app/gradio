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

test("keeps footer links available if the launcher fails to load", async ({
	page
}) => {
	await page.route(/\/(?:ui-[\w-]+\.js|launcher\/ui\.ts)(?:\?.*)?$/, (route) =>
		route.abort()
	);
	await page.reload();
	await expect(
		page.locator("footer").getByRole("button", { name: /Settings/ })
	).toBeVisible();
	await expect(page.locator("gradio-launcher")).toHaveCount(0);
});
