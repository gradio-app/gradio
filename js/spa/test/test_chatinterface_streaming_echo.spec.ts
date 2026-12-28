import { test, expect, go_to_testcase } from "@self/tootils";

const cases = [
	"messages",
	"multimodal_messages",
	"multimodal_non_stream",
	"multimodal_group_messages"
];

for (const test_case of cases) {
	test(`test case ${test_case} chatinterface works with streaming functions and all buttons behave as expected`, async ({
		page
	}) => {
		if (cases.slice(1).includes(test_case)) {
			test.skip(process.env?.GRADIO_SSR_MODE?.toLowerCase() === "true");
			await go_to_testcase(page, test_case);
		}
		const submit_button = page.locator(".submit-button");
		const textbox = page.getByTestId("textbox").first();

		await textbox.fill("hello");
		await submit_button.click();

		await expect(textbox).toHaveValue("");
		const expected_text_el_0 = page.locator(".bot  p", {
			hasText: "Run 1 - You typed: hello"
		});
		await expect(expected_text_el_0).toBeVisible();
		await expect
			.poll(async () => page.locator(".bot.message").count(), { timeout: 2000 })
			.toBe(1);

		await textbox.fill("hi");
		if (test_case === "multimodal_group_messages") {
			const fileChooserPromise = page.waitForEvent("filechooser");
			await page.getByTestId("upload-button").click();
			const fileChooser = await fileChooserPromise;
			await fileChooser.setFiles("./test/files/cheetah1.jpg");
			await expect(page.locator(".thumbnail-item")).toBeVisible();
		}
		await submit_button.click();
		await expect(textbox).toHaveValue("");
		const expected_text_el_1 = page.locator(".bot p", {
			hasText: "Run 2 - You typed: hi"
		});
		await expect(expected_text_el_1).toBeVisible();
		await expect(page.locator(".bot.message")).toHaveCount(2);

		await page.getByLabel("undo").first().click();
		await expect(page.locator(".bot.message")).toHaveCount(1);
		await expect(textbox).toHaveValue("hi");

		await page.getByLabel("retry").first().click();
		const expected_text_el_2 = page.locator(".bot p", {
			hasText: "Run 3 - You typed: hello"
		});
		await expect(expected_text_el_2).toBeVisible();

		await expect(page.locator(".bot.message")).toHaveCount(1);

		await textbox.fill("hi");
		await submit_button.click();
		await expect(textbox).toHaveValue("");
		const expected_text_el_3 = page.locator(".bot p", {
			hasText: "Run 4 - You typed: hi"
		});
		await expect(expected_text_el_3).toBeVisible();
		await expect(page.locator(".bot.message")).toHaveCount(2);
		await page.getByLabel("clear").first().click();
		await expect(page.locator(".bot.message")).toHaveCount(0);
	});

	test(`test case ${test_case} the api recorder correctly records the api calls`, async ({
		page
	}) => {
		if (cases.slice(1).includes(test_case)) {
			test.skip(process.env?.GRADIO_SSR_MODE?.toLowerCase() === "true");
			await go_to_testcase(page, test_case);
		}
		const textbox = page.getByTestId("textbox").first();
		const submit_button = page.locator(".submit-button");
		await textbox.fill("hi");

		const launcher = page.locator("gradio-launcher");
		await launcher
			.getByRole("button", { name: "Gradio launcher", exact: true })
			.click();
		await launcher
			.getByRole("button", { name: /^Use via API(?: or MCP)?$/, exact: true })
			.click();
		await launcher.getByTitle("More API options").click();
		await launcher.getByRole("button", { name: "Record API calls" }).click();
		await submit_button.click();
		await expect(textbox).toHaveValue("");
		await expect(page.locator(".bot p").first()).toContainText(
			/\- You typed: hi/
		);
		await launcher.getByRole("button", { name: /Stop recording/ }).click();
		await expect(launcher.locator(".head")).toContainText("Recorded API calls");
		await expect(launcher.locator("pre")).toContainText(
			test_case === "messages"
				? 'message="hi"'
				: 'message={"text": "hi", "files": []}'
		);
		const endpoint =
			test_case === "multimodal_group_messages" ? "/slow_echo" : "/chat";
		await expect(launcher.locator("pre")).toContainText(
			`api_name="${endpoint}"`
		);
	});
}

test("the chat launcher offers the submitted message through the public chat API", async ({
	page
}) => {
	await page.getByPlaceholder("Type a message...").fill("hello launcher");
	await page.locator(".submit-button").click();
	const launcher = page.locator("gradio-launcher");
	await launcher.getByText("Run /chat from code").click();
	await expect(launcher.locator("pre")).toContainText(
		'message="hello launcher"'
	);
	await expect(launcher.locator("pre")).toContainText('api_name="/chat"');
});

test("a restored chat accepts another message when its streaming reply expired", async ({
	page
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const textbox = page.getByTestId("textbox").first();
	const submit = page.locator(".submit-button");
	const prompt = "a long message ".repeat(12);
	await textbox.fill(prompt);
	await submit.click();
	await expect(page.locator(".bot.message")).toContainText("You typed:");

	// Drop the old event before the new reader attaches, without waiting for
	// the server's expiry timer or faking the response to the resumed request.
	let missing = false;
	await page.route(
		/\/queue\/data\?.*resume_event_id=/,
		async (route) => {
			const url = new URL(route.request().url());
			const event_id = url.searchParams.get("resume_event_id");
			await page.request.post(new URL("../reset", url).href, {
				data: { event_id }
			});
			const response = await route.fetch();
			missing = (await response.text()).includes("Session event not found");
			await route.fulfill({ response });
		},
		{ times: 1 }
	);
	await page.reload();
	await expect.poll(() => missing).toBe(true);
	await expect(textbox).toBeEditable();
	await expect(page.locator(".bot.message")).toContainText("You typed:");
	await page.getByLabel("retry").first().click();
	await expect(page.locator(".bot.message")).toContainText(
		"You typed: a long message"
	);
	await expect(textbox).toBeEditable();
	await textbox.fill("next");
	await submit.click();
	await expect(page.locator(".bot.message").last()).toContainText(
		"You typed: next"
	);
});

test("test stopping generation", async ({ page }) => {
	const submit_button = page.locator(".submit-button");
	const textbox = page.getByPlaceholder("Type a message...");
	const stop_button = page.locator(".stop-button");
	const bot_message = page.locator(".bot.message").first();

	const long_string = "abc".repeat(3000);
	await textbox.fill(long_string);
	await submit_button.click();

	await expect(stop_button).toBeVisible();
	await expect(bot_message).toContainText("You typed:");
	await stop_button.click();

	await expect(submit_button).toBeVisible();

	const content = await bot_message.textContent();
	await expect.poll(async () => bot_message.textContent()).toBe(content);

	expect(content!.length).toBeLessThan(long_string.length);
});

test("editing messages", async ({ page }) => {
	const submit_button = page.locator(".submit-button");
	const textbox = page.locator(".input-container textarea");
	const chatbot = page.getByLabel("chatbot conversation");

	await textbox.fill("Lets");
	await submit_button.click();
	await expect(chatbot).toContainText("You typed: Lets");

	await textbox.fill("Test");
	await submit_button.click();
	await expect(chatbot).toContainText("You typed: Test");

	await textbox.fill("This");
	await submit_button.click();
	await expect(chatbot).toContainText("You typed: This");

	await page.getByLabel("Edit").nth(1).click();
	await page.getByLabel("chatbot conversation").getByRole("textbox").fill("Do");
	await page.getByLabel("Submit").click();

	await expect(chatbot).toContainText("You typed: Do");
	await expect(chatbot).not.toContainText("You typed: This");
});
