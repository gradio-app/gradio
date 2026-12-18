import { test, expect } from "@self/tootils";

test(".success should not run if function fails", async ({ page }) => {
	const textbox = page.getByLabel("Result");
	await expect(textbox).toHaveValue("");

	await page.click("text=Trigger Failure");
	expect(textbox).toHaveValue("");
});

test(".failure should only run if function fails", async ({ page }) => {
	const success_textbox = page.getByLabel("Result");
	const failure_textbox = page.getByLabel("Failure Event");
	await expect(success_textbox).toHaveValue("");
	await expect(failure_textbox).toHaveValue("");

	await page.click("text=Trigger Failure");
	await expect(success_textbox).toHaveValue("");
	await expect(failure_textbox).toHaveValue("Failure event triggered");
});

test(".success event runs after function successfully completes", async ({
	page
}) => {
	const textbox = page.getByLabel("Result");
	await page.click("text=Trigger Success");
	await expect(textbox).toHaveValue("Success event triggered");
});

test("Consecutive .success event is triggered successfully", async ({
	page
}) => {
	const textbox = page.getByLabel("Consecutive Event");
	const first = page.getByLabel("Result");

	await page.click("text=Trigger Consecutive Success");
	await expect(textbox).toHaveValue("Consecutive Event Triggered");
	expect(first).toHaveValue("First Event Trigered");
});

test("gr.Error appears in the launcher", async ({ page }) => {
	await page.click("text=Trigger Failure");

	const toast = page.locator("gradio-launcher").getByTestId("toast-body");
	await expect(toast).toContainText("Error");
	const close = page.getByTestId("toast-close");
	await close.click();
	await expect(page.getByTestId("toast-body")).toHaveCount(0);
});

test("ValueError appears in the launcher when show_error=True", async ({
	page
}) => {
	await page.click("text=Trigger Failure With ValueError");

	const toast = page.locator("gradio-launcher").getByTestId("toast-body");
	await expect(toast).toContainText("Error");
	const close = page.getByTestId("toast-close");
	await close.click();
	await expect(page.getByTestId("toast-body")).toHaveCount(0);
});

test("gr.Info appears in the launcher", async ({ page }) => {
	await page.click("text=Trigger Info");
	const toast = page.locator("gradio-launcher").getByTestId("toast-body");

	await expect(toast).toContainText("This is some info");
	await expect(page.locator(".toast-wrap")).toHaveCount(0);
	await toast.locator(".summary").click();
	await expect(page.locator("gradio-launcher .pop .notice")).toContainText(
		"This is some info"
	);
	const close = await page.getByTestId("toast-close");
	await close.click();
	await expect(page.getByTestId("toast-body")).toHaveCount(0);
});

test("gr.Warning appears in the launcher", async ({ page }) => {
	await page.click("text=Trigger Warning");

	const toast = page.locator("gradio-launcher").getByTestId("toast-body");
	await expect(toast).toContainText("This is a warning!");
	const close = page.getByTestId("toast-close");
	await close.click();
	await expect(page.getByTestId("toast-body")).toHaveCount(0);
});

test("visible messages still appear when the launcher is unavailable", async ({
	page
}) => {
	await page.addInitScript(() => {
		customElements.define(
			"gradio-launcher",
			class extends HTMLElement {
				static disabledFeatures = ["shadow"];
			}
		);
	});
	await page.reload();
	await page.getByText("Trigger Info").click();
	await expect(page.locator(".toast-wrap")).toContainText("This is some info");
	await expect(page.locator("gradio-launcher")).toHaveCount(0);
});
