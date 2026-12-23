import { test, expect } from "@self/tootils";

test("refreshing the page keeps its outputs and state", async ({ page }) => {
	const total = page.getByLabel("Total");
	await expect(total).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 1");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 2");

	await page.reload();

	// The load event does not run again, so neither is reset.
	await expect(total).toHaveValue("Count: 2");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 3");
});

test("refreshing the page while an event runs keeps it running", async ({
	page
}) => {
	const total = page.getByLabel("Total");
	const progress = page.getByLabel("Progress");
	await expect(total).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 1");
	await page.getByRole("button", { name: "Run" }).click();
	await expect(progress).toHaveValue(/Step 2 of 5/);

	await page.reload();

	await expect(total).toHaveValue("Count: 1");
	await expect(progress).toHaveValue("Step 5 of 5 (count 1)");
	// The event chained to it with `.then()` runs too, and reads and writes
	// the state the browser restored.
	await expect(total).toHaveValue("Finished: 101");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 102");
});

test("Clear session starts over with the initial output and state", async ({
	page
}) => {
	const total = page.getByLabel("Total");
	await expect(total).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 1");
	await page.reload();
	await expect(total).toHaveValue("Count: 1");
	const launcher = page.locator("gradio-launcher");
	await launcher.getByRole("button", { name: "Gradio launcher" }).click();
	await launcher.getByRole("button", { name: "Clear session" }).click();
	await expect(total).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(total).toHaveValue("Count: 1");
});

test("an embedded app opens its saved runs in the same frame", async ({
	page
}) => {
	await page.setContent(
		`<iframe src="${page.url()}" width="900" height="640"></iframe>`
	);
	const app = page.frameLocator("iframe");
	await expect(app.getByLabel("Total")).toHaveValue("Welcome");
	await app.getByRole("button", { name: "Add" }).click();
	await expect(app.getByLabel("Total")).toHaveValue("Count: 1");
	const launcher = app.locator("gradio-launcher");
	await launcher.getByText("Run /add from code").click();
	await launcher.getByRole("button", { name: "Back", exact: true }).click();
	await expect(
		launcher.getByRole("link", { name: /All runs/ })
	).toHaveAttribute("target", "_self");
	await launcher.getByRole("link", { name: "Runs", exact: true }).click();
	await expect(
		app.getByRole("heading", { name: "Run history (1)" })
	).toBeVisible();
	await expect(app.getByText("/add", { exact: true })).toBeVisible();
});

test("a new tab starts a new session", async ({ page, context }) => {
	await expect(page.getByLabel("Total")).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(page.getByLabel("Total")).toHaveValue("Count: 1");

	const new_tab = await context.newPage();
	await new_tab.goto(page.url());

	await expect(new_tab.getByLabel("Total")).toHaveValue("Welcome");
});

test.describe("mobile session persistence", () => {
	test.use({
		viewport: { width: 390, height: 844 },
		userAgent:
			"Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
		isMobile: true,
		hasTouch: true
	});

	test("mobile does not show connection-can-break modal and resumes running job after reload", async ({
		page
	}) => {
		const total = page.getByLabel("Total");
		const progress = page.getByLabel("Progress");
		await expect(total).toHaveValue("Welcome");

		await page.getByRole("button", { name: "Add" }).click();
		await expect(total).toHaveValue("Count: 1");

		await page.getByRole("button", { name: "Run" }).click();
		await expect(progress).toHaveValue(/Step 2 of 5/);

		// Ensure the legacy mobile "connection can break" modal never appears
		await expect(page.getByText(/connection can break/i)).toHaveCount(0);

		// Simulate mobile tab reload / eviction while generation is running
		await page.reload();

		await expect(total).toHaveValue("Count: 1");
		await expect(progress).toHaveValue("Step 5 of 5 (count 1)");
		await expect(total).toHaveValue("Finished: 101");
	});
});
