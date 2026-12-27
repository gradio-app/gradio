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

test("the run history of an embedded app scrolls inside its frame", async ({
	page
}) => {
	await page.setContent(
		`<iframe src="${page.url()}" width="900" height="400" scrolling="no"></iframe>`
	);
	const app = page.frameLocator("iframe");
	await expect(app.getByLabel("Total")).toHaveValue("Welcome");
	for (let i = 1; i <= 5; i++) {
		await app.getByRole("button", { name: "Add" }).click();
		await expect(app.getByLabel("Total")).toHaveValue(`Count: ${i}`);
	}
	const launcher = app.locator("gradio-launcher");
	await launcher.getByText("Run /add from code").click();
	await launcher.getByRole("button", { name: "Back", exact: true }).click();
	// The page around the frame acts on these, and what it changes stays when
	// the frame goes back to the app.
	await page.evaluate(() => {
		(window as any).frame_messages = [];
		window.addEventListener("message", ({ data }) => {
			if (data?.type === "SET_SCROLLING" || `${data}`.includes("iFrameSizer"))
				(window as any).frame_messages.push(data);
		});
	});
	await launcher.getByRole("link", { name: "Runs", exact: true }).click();
	await expect(
		app.getByRole("heading", { name: "Run history (5)" })
	).toBeInViewport();

	const last_run = app.getByRole("button", { name: "Load run" }).last();
	await expect(last_run).not.toBeInViewport();
	await page.mouse.move(400, 200);
	await expect(async () => {
		await page.mouse.wheel(0, 500);
		await expect(last_run).toBeInViewport({ timeout: 100 });
	}).toPass();
	expect(await page.evaluate(() => (window as any).frame_messages)).toEqual([]);
});

test("the run history opens at its top in a frame scrolled past it", async ({
	page
}) => {
	await page.setContent(
		`<iframe src="${page.url()}" width="900" height="3000" scrolling="no"></iframe>`
	);
	const app = page.frameLocator("iframe");
	await expect(app.getByLabel("Total")).toHaveValue("Welcome");
	await app.getByRole("button", { name: "Add" }).click();
	await expect(app.getByLabel("Total")).toHaveValue("Count: 1");
	await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
	await app
		.locator("body")
		.evaluate(() => window.location.assign("/gradio_api/runs"));
	await expect(
		app.getByRole("heading", { name: "Run history (1)" })
	).toBeInViewport();
});

test("a new tab starts a new session", async ({ page, context }) => {
	await expect(page.getByLabel("Total")).toHaveValue("Welcome");
	await page.getByRole("button", { name: "Add" }).click();
	await expect(page.getByLabel("Total")).toHaveValue("Count: 1");

	const new_tab = await context.newPage();
	await new_tab.goto(page.url());

	await expect(new_tab.getByLabel("Total")).toHaveValue("Welcome");
});
