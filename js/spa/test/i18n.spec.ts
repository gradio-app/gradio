import { test, expect } from "@self/tootils";
import type { Page } from "@playwright/test";

async function open_settings(page: Page, name = "Settings"): Promise<void> {
	const launcher = page.locator("gradio-launcher");
	await launcher
		.getByRole("button", { name: "Gradio launcher", exact: true })
		.click();
	await launcher.getByRole("button", { name, exact: true }).click();
}

test("i18n labels render correctly", async ({ page }) => {
	await expect(page.getByLabel("Your Name")).toBeVisible();
	await expect(page.getByRole("button", { name: "Greet" })).toBeVisible();
	await expect(page.getByLabel("Result")).toBeVisible();
});

test("i18n markers translate when props update via event", async ({ page }) => {
	const nameInput = page.getByLabel("Your Name");

	await nameInput.fill("");
	await expect(nameInput).toHaveValue("");

	await page.getByRole("button", { name: "Reset Name" }).click();

	await expect(nameInput).not.toHaveValue(/__i18n__/);
	await expect(nameInput).toHaveValue("John English");
});

test("changing language via settings updates UI and persists selection", async ({
	page
}) => {
	await expect(page.getByLabel("Your Name")).toBeVisible();

	await open_settings(page);
	await expect(page.getByRole("dialog", { name: "Settings" })).toBeVisible();

	const languageInput = page.locator('input[aria-label="Language"]');
	await expect(languageInput).toBeVisible();

	await languageInput.click();
	await languageInput.clear();
	await languageInput.pressSequentially("Esp");
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("Enter");

	await page.locator(".backdrop").click();
	await expect(page.getByLabel("Tu Nombre")).toBeVisible();

	await open_settings(page, "Configuración");
	await expect(
		page.getByRole("dialog", { name: "Configuración" })
	).toBeVisible();

	const languageInputReopened = page.locator('input[aria-label="Language"]');
	await expect(languageInputReopened).toHaveValue("Español");

	await languageInputReopened.click();
	await languageInputReopened.clear();
	await languageInputReopened.pressSequentially("Deu");
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("Enter");

	await page.locator(".backdrop").click();
	await expect(page.getByLabel("Dein Name")).toBeVisible();

	await open_settings(page, "Einstellungen");
	await expect(
		page.getByRole("dialog", { name: "Einstellungen" })
	).toBeVisible();

	const languageInputGerman = page.locator('input[aria-label="Language"]');
	await expect(languageInputGerman).toHaveValue("Deutsch");
});

test("settings exposes the run history storage controls", async ({ page }) => {
	await open_settings(page);
	const settings = page.getByRole("dialog", { name: "Settings" });

	await expect(
		settings.getByRole("heading", { name: /Run history/ })
	).toBeVisible();
	await expect(
		settings.getByRole("link", { name: "View run history" })
	).toHaveAttribute("href", /\/gradio_api\/runs$/);

	await settings.getByRole("button", { name: /This browser/ }).click();
	await expect(
		settings.getByRole("menuitemradio", { name: /This browser/ })
	).toBeChecked();
	await expect(
		settings.getByRole("button", { name: "Connect a bucket" })
	).toBeVisible();
});

test("choice display names re-translate when the language is switched at runtime", async ({
	page
}) => {
	await expect(page.getByRole("radio", { name: "Bold" })).toBeChecked();
	await expect(page.getByRole("radio", { name: "Italic" })).toBeVisible();

	await open_settings(page);
	await expect(page.getByRole("dialog", { name: "Settings" })).toBeVisible();

	const languageInput = page.locator('input[aria-label="Language"]');
	await languageInput.click();
	await languageInput.clear();
	await languageInput.pressSequentially("Esp");
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("Enter");
	await page.locator(".backdrop").click();

	await expect(page.getByRole("radio", { name: "Negrita" })).toBeChecked();
	await expect(page.getByRole("radio", { name: "Cursiva" })).toBeVisible();
});

test.describe("i18n with Spanish locale", () => {
	test.use({ locale: "es" });

	test("labels render in Spanish", async ({ page }) => {
		await expect(page.getByLabel("Tu Nombre")).toBeVisible();
		await expect(page.getByRole("button", { name: "Saludar" })).toBeVisible();
		await expect(page.getByLabel("Resultado")).toBeVisible();
	});

	test("props update with Spanish translations", async ({ page }) => {
		const nameInput = page.getByLabel("Tu Nombre");
		await nameInput.fill("");
		await page.getByRole("button", { name: "Reset Name" }).click();
		await expect(nameInput).toHaveValue("John Spanish");
	});
});
