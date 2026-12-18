import { test, expect } from "@self/tootils";
import type { Page } from "@playwright/test";

async function open_launcher(page: Page, name = "Gradio launcher") {
	const launcher = page.locator("gradio-launcher");
	await launcher.getByRole("button", { name, exact: true }).click();
	return launcher;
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

test("changing language translates the launcher and app and persists on reload", async ({
	page
}) => {
	await expect(page.getByLabel("Your Name")).toBeVisible();
	const launcher = await open_launcher(page);
	await expect(launcher.getByRole("button", { name: "Settings" })).toHaveCount(
		0
	);
	await launcher
		.getByRole("combobox", { name: "Change language" })
		.selectOption("es");
	await expect(page.getByLabel("Tu Nombre")).toBeVisible();
	await expect(
		launcher.getByRole("button", { name: "Borrar sesión" })
	).toBeVisible();
	await launcher
		.getByRole("combobox", { name: "Cambiar idioma" })
		.selectOption("de");
	await expect(page.getByLabel("Dein Name")).toBeVisible();
	await page.reload();
	await expect(page.getByLabel("Dein Name")).toBeVisible();
	await open_launcher(page, "Gradio-Startmenü");
	await expect(
		launcher.getByRole("combobox", { name: "Sprache ändern" })
	).toHaveValue("de");
});

test("Spanish covers the run prompt, history and API controls", async ({
	page
}) => {
	const launcher = await open_launcher(page);
	await launcher
		.getByRole("combobox", { name: "Change language" })
		.selectOption("es");
	await page.keyboard.press("Escape");
	await page.getByRole("button", { name: "Saludar" }).click();
	await launcher.getByText(/Ejecutar .* desde código/).click();
	await expect(launcher.locator(".source")).toHaveText("Tu ejecución");
	await expect(launcher.locator(".copy")).toHaveText("Copiar");
	await launcher.getByTitle("Más opciones de la API").click();
	await expect(launcher.getByText("Grabar llamadas a la API")).toBeVisible();
	await launcher.getByTitle("Volver").click();
	await expect(launcher.locator(".sec-h")).toContainText("Finalizadas");
	await expect(
		launcher.getByText("Todas las ejecuciones", { exact: false })
	).toBeVisible();
});

test("Runs exposes the history storage controls", async ({ page }) => {
	const launcher = await open_launcher(page);
	const link = launcher.getByRole("link", { name: "Runs" });
	await expect(link).toHaveAttribute("href", /\/gradio_api\/runs$/);
	const [runs] = await Promise.all([page.waitForEvent("popup"), link.click()]);
	await runs.getByRole("button", { name: /This browser/ }).click();
	await expect(
		runs.getByRole("menuitemradio", { name: /This browser/ })
	).toBeChecked();
	await expect(
		runs.getByRole("button", { name: "Connect a bucket" })
	).toBeVisible();
});

test("choice display names re-translate when the language is switched at runtime", async ({
	page
}) => {
	await expect(page.getByRole("radio", { name: "Bold" })).toBeChecked();
	await expect(page.getByRole("radio", { name: "Italic" })).toBeVisible();

	const launcher = await open_launcher(page);
	await launcher
		.getByRole("combobox", { name: "Change language" })
		.selectOption("es");
	await page.keyboard.press("Escape");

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
