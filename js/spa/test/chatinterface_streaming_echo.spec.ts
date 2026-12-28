import { test, expect } from "@self/tootils";

test("the mobile launcher stays below the chat controls on short screens", async ({
	page
}) => {
	await page.setViewportSize({ width: 320, height: 480 });
	const send = page.locator(".submit-button");
	const launcher = page.locator("gradio-launcher").getByRole("button", {
		name: "Gradio launcher",
		exact: true
	});
	await expect(send).toBeVisible();
	await expect(launcher).toBeVisible();
	await send.evaluate((el) => el.scrollIntoView({ block: "end" }));
	const bottom = await send.evaluate((el) => el.getBoundingClientRect().bottom);
	await expect
		.poll(() => launcher.evaluate((el) => el.getBoundingClientRect().top))
		.toBeGreaterThanOrEqual(bottom);
	await launcher.click();
	await expect(
		page
			.locator("gradio-launcher")
			.getByRole("button", { name: "Clear session" })
	).toBeVisible();
});
