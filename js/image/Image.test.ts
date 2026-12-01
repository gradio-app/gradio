import { test, describe, afterEach, expect, vi } from "vitest";
import {
	cleanup,
	render,
	fireEvent,
	waitFor,
	upload_file,
	drop_file,
	mock_client,
	download_file,
	TEST_JPG,
	TEST_PNG
} from "@self/tootils/render";
import { run_shared_prop_tests } from "@self/tootils/shared-prop-tests";

import Image from "./Index.svelte";
import { get_coordinates_of_clicked_image } from "./shared/utils";

const fake_value = {
	path: "test.png",
	url: "https://example.com/test.png",
	orig_name: "test.png",
	size: 1024,
	mime_type: "image/png",
	is_stream: false
};

const default_props = {
	sources: ["upload", "webcam", "clipboard"] as (
		| "upload"
		| "webcam"
		| "clipboard"
	)[],
	value: null as any,
	label: "Image",
	show_label: true,
	interactive: true,
	_selectable: false,
	height: 300,
	width: 300,
	streaming: false,
	stream_every: 1,
	pending: false,
	input_ready: true,
	placeholder: "",
	buttons: [] as (string | { value: string; id: number; icon: null })[],
	webcam_options: { mirror: false, constraints: {} },
	watermark: null,
	alt_text: null
};

run_shared_prop_tests({
	component: Image,
	name: "Image",
	base_props: {
		...default_props
	},
	has_label: false,
	has_validation_error: true
});

describe("Image", () => {
	afterEach(() => cleanup());

	test("renders with null value showing upload area", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			value: null
		});

		expect(getByLabelText("image.drop_to_upload")).toBeVisible();
	});

	test("shows the full upload prompt when enough height is available", async () => {
		const { getByTestId } = await render(Image, {
			...default_props,
			height: 300,
			value: null
		});

		await waitFor(() => expect(getByTestId("upload-icon")).toBeVisible());
		const upload_text = getByTestId("upload-text");
		expect(upload_text).toHaveTextContent(
			"upload_text.drop_image - common.or - upload_text.click_to_upload"
		);
		expect(getComputedStyle(upload_text).flexDirection).toBe("column");
	});

	test.each([80, 130])(
		"uses a single-line prompt without an icon at %ipx",
		async (height) => {
			const { getByTestId, getByText } = await render(Image, {
				...default_props,
				height,
				value: null
			});

			await waitFor(() => expect(getByTestId("upload-icon")).not.toBeVisible());
			const drop_text = getByText("upload_text.drop_image");
			const or_text = getByText("common.or");
			const click_text = getByText("upload_text.click_to_upload");
			const selector = getByTestId("source-select");

			expect(drop_text).toBeVisible();
			expect(or_text).toBeVisible();
			expect(click_text).toBeVisible();
			expect(or_text.getBoundingClientRect().top).toBeCloseTo(
				drop_text.getBoundingClientRect().top,
				0
			);
			expect(click_text.getBoundingClientRect().top).toBeCloseTo(
				drop_text.getBoundingClientRect().top,
				0
			);
			expect(click_text.getBoundingClientRect().bottom).toBeLessThanOrEqual(
				selector.getBoundingClientRect().top
			);
		}
	);

	test("keeps a 40px Image as an empty accessible drop zone", async () => {
		const { getByLabelText, getByTestId } = await render(Image, {
			...default_props,
			height: 40,
			value: null
		});

		await waitFor(() => expect(getByTestId("upload-text")).not.toBeVisible());
		expect(getByLabelText("image.drop_to_upload")).toBeVisible();
		expect(getByTestId("source-select")).not.toBeVisible();
	});

	test("renders image when value is set", async () => {
		const { container } = await render(Image, {
			...default_props,
			value: fake_value
		});

		const img = container.querySelector("img");
		expect(img).toBeTruthy();
		expect(img?.getAttribute("src")).toBe("https://example.com/test.png");
	});

	test("uses the provided alternative text for static images", async () => {
		const { getByRole } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			alt_text: "Three vertical color bands"
		});

		expect(
			getByRole("img", { name: "Three vertical color bands" })
		).toBeVisible();
	});

	test("uses the provided alternative text for interactive previews", async () => {
		const { getByRole } = await render(Image, {
			...default_props,
			interactive: true,
			value: fake_value,
			alt_text: "An uploaded city bus"
		});

		expect(getByRole("img", { name: "An uploaded city bus" })).toBeVisible();
	});

	test("treats static images without alternative text as decorative", async () => {
		const { getByRole } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value
		});

		expect(getByRole("presentation")).toBeVisible();
	});
});

describe("Props: label", () => {
	afterEach(() => cleanup());

	test("label text is rendered", async () => {
		const result = await render(Image, {
			...default_props,
			label: "My Custom Label",
			show_label: true
		});
		const el = result.getByText("My Custom Label");
		expect(el).toBeTruthy();
	});

	test("show_label: true makes the label visible", async () => {
		const result = await render(Image, {
			...default_props,
			label: "Visible Label",
			show_label: true
		});
		const el = result.getByText("Visible Label");
		expect(el).toBeVisible();
	});

	test("show_label: false hides the label visually but keeps it in the DOM", async () => {
		const result = await render(Image, {
			...default_props,
			label: "Hidden Label",
			show_label: false
		});
		const el = result.getByText("Hidden Label");
		expect(el).not.toBeVisible();
	});
});

describe("Props: sources", () => {
	afterEach(() => cleanup());

	test("multiple sources renders source selection buttons", async () => {
		const { getByTestId } = await render(Image, {
			...default_props,
			sources: ["upload", "webcam", "clipboard"]
		});

		const sourceSelect = getByTestId("source-select");
		expect(sourceSelect).toBeTruthy();
	});

	test("single upload source does not render source selection", async () => {
		const { queryByTestId, getByLabelText } = await render(Image, {
			...default_props,
			sources: ["upload"]
		});
		expect(getByLabelText("image.drop_to_upload")).toBeVisible();
		const sourceSelect = queryByTestId("source-select");
		expect(sourceSelect).toBeNull();
	});

	test("single clipboard source does render source selection", async () => {
		const { queryByTestId, getByLabelText } = await render(Image, {
			...default_props,
			sources: ["clipboard"]
		});
		expect(getByLabelText("Paste from clipboard")).toBeTruthy();
		const sourceSelect = queryByTestId("source-select");
		expect(sourceSelect).not.toBeNull();
	});

	test("clipboard and upload sources render paste and upload buttons", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			sources: ["upload", "clipboard"]
		});

		expect(getByLabelText("Upload file")).toBeTruthy();
		expect(getByLabelText("Paste from clipboard")).toBeTruthy();
	});

	test("upload and webcam sources render corresponding buttons", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			sources: ["upload", "webcam"]
		});

		expect(getByLabelText("Upload file")).toBeTruthy();
		expect(getByLabelText("Capture from camera")).toBeTruthy();
	});

	test("clicking webcam source button hides the upload area", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			sources: ["upload", "webcam"]
		});

		expect(getByLabelText("image.drop_to_upload")).toBeVisible();

		await fireEvent.click(getByLabelText("Capture from camera"));

		// Re-query after click to avoid stale references from potential rerenders
		expect(getByLabelText("image.drop_to_upload")).not.toBeVisible();
	});

	test("clicking upload source button shows the upload area again", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			sources: ["upload", "webcam"]
		});

		await fireEvent.click(getByLabelText("Capture from camera"));
		expect(getByLabelText("image.drop_to_upload")).not.toBeVisible();

		await fireEvent.click(getByLabelText("Upload file"));
		expect(getByLabelText("image.drop_to_upload")).toBeVisible();
	});

	test("webcam video stays inline so capture controls remain visible on iOS", async () => {
		const { getByTestId } = await render(Image, {
			...default_props,
			sources: ["webcam"]
		});

		const video = getByTestId("webcam-video") as HTMLVideoElement;
		expect(video.playsInline).toBe(true);
	});

	test("camera source selector stays within a narrow Image", async () => {
		const media_devices_descriptor = Object.getOwnPropertyDescriptor(
			navigator,
			"mediaDevices"
		);
		const play_descriptor = Object.getOwnPropertyDescriptor(
			HTMLMediaElement.prototype,
			"play"
		);
		const root_style = document.documentElement.style;
		const size_4 = root_style.getPropertyValue("--size-4");
		const size_52 = root_style.getPropertyValue("--size-52");

		try {
			root_style.setProperty("--size-4", "1rem");
			root_style.setProperty("--size-52", "13rem");
			const stream = new MediaStream();
			Object.defineProperty(stream, "getTracks", {
				value: () => [
					{
						getSettings: () => ({ deviceId: "front-camera" }),
						stop: () => {}
					}
				]
			});
			Object.defineProperty(navigator, "mediaDevices", {
				configurable: true,
				value: {
					getUserMedia: async () => stream,
					enumerateDevices: async () => [
						{
							deviceId: "front-camera",
							groupId: "mobile-cameras",
							kind: "videoinput",
							label: "Front camera"
						},
						{
							deviceId: "rear-camera",
							groupId: "mobile-cameras",
							kind: "videoinput",
							label: "Rear camera"
						}
					]
				}
			});
			Object.defineProperty(HTMLMediaElement.prototype, "play", {
				configurable: true,
				value: async () => {}
			});

			const { getByRole, getByTestId } = await render(Image, {
				...default_props,
				sources: ["webcam"],
				width: 160
			});

			await fireEvent.click(
				getByRole("button", { name: "Click to Access Webcam" })
			);
			const device_select = await waitFor(() =>
				getByRole("button", { name: "select input source" })
			);
			await fireEvent.click(device_select);

			const selector = getByRole("combobox", {
				name: "select source"
			});
			expect(selector).toBeVisible();

			const component_bounds = getByTestId("image").getBoundingClientRect();
			const selector_bounds = selector.getBoundingClientRect();

			expect(selector_bounds.width).toBeGreaterThan(0);
			expect(selector_bounds.width).toBeLessThanOrEqual(component_bounds.width);
			expect(selector_bounds.left).toBeGreaterThanOrEqual(
				component_bounds.left
			);
			expect(selector_bounds.right).toBeLessThanOrEqual(component_bounds.right);
		} finally {
			if (media_devices_descriptor) {
				Object.defineProperty(
					navigator,
					"mediaDevices",
					media_devices_descriptor
				);
			} else {
				Reflect.deleteProperty(navigator, "mediaDevices");
			}

			if (play_descriptor) {
				Object.defineProperty(
					HTMLMediaElement.prototype,
					"play",
					play_descriptor
				);
			} else {
				Reflect.deleteProperty(HTMLMediaElement.prototype, "play");
			}

			if (size_4) {
				root_style.setProperty("--size-4", size_4);
			} else {
				root_style.removeProperty("--size-4");
			}
			if (size_52) {
				root_style.setProperty("--size-52", size_52);
			} else {
				root_style.removeProperty("--size-52");
			}
		}
	});

	test("switching cameras stops the previous camera", async () => {
		const media_devices_descriptor = Object.getOwnPropertyDescriptor(
			navigator,
			"mediaDevices"
		);
		const play_descriptor = Object.getOwnPropertyDescriptor(
			HTMLMediaElement.prototype,
			"play"
		);
		const streams: MediaStream[] = [];
		try {
			Object.defineProperty(navigator, "mediaDevices", {
				configurable: true,
				value: {
					getUserMedia: async (constraints: MediaStreamConstraints) => {
						const canvas = document.createElement("canvas");
						canvas.getContext("2d")!.fillRect(0, 0, 10, 10);
						const stream = canvas.captureStream(30);
						const video = constraints.video as {
							deviceId?: { exact: string };
						};
						const device_id = video?.deviceId?.exact ?? "front-camera";
						// A canvas track has no deviceId of its own
						Object.defineProperty(stream.getVideoTracks()[0], "getSettings", {
							value: () => ({ deviceId: device_id })
						});
						streams.push(stream);
						return stream;
					},
					enumerateDevices: async () => [
						{
							deviceId: "front-camera",
							groupId: "cameras",
							kind: "videoinput",
							label: "Front camera"
						},
						{
							deviceId: "rear-camera",
							groupId: "cameras",
							kind: "videoinput",
							label: "Rear camera"
						}
					]
				}
			});
			// The camera switch would abort a play() still waiting for a frame
			Object.defineProperty(HTMLMediaElement.prototype, "play", {
				configurable: true,
				value: async () => {}
			});

			const { getByRole } = await render(Image, {
				...default_props,
				sources: ["webcam"]
			});

			await fireEvent.click(
				getByRole("button", { name: "Click to Access Webcam" })
			);
			await fireEvent.click(
				await waitFor(() =>
					getByRole("button", { name: "select input source" })
				)
			);
			await fireEvent.change(getByRole("combobox", { name: "select source" }), {
				target: { value: "rear-camera" }
			});

			await waitFor(() => expect(streams).toHaveLength(2));
			await waitFor(() =>
				expect(streams[0].getVideoTracks()[0].readyState).toBe("ended")
			);
			expect(streams[1].getVideoTracks()[0].readyState).toBe("live");
		} finally {
			if (media_devices_descriptor) {
				Object.defineProperty(
					navigator,
					"mediaDevices",
					media_devices_descriptor
				);
			} else {
				Reflect.deleteProperty(navigator, "mediaDevices");
			}

			if (play_descriptor) {
				Object.defineProperty(
					HTMLMediaElement.prototype,
					"play",
					play_descriptor
				);
			} else {
				Reflect.deleteProperty(HTMLMediaElement.prototype, "play");
			}
		}
	});

	test("Record while the camera switches keeps the stream's camera on", async () => {
		const media_devices_descriptor = Object.getOwnPropertyDescriptor(
			navigator,
			"mediaDevices"
		);
		const play_descriptor = Object.getOwnPropertyDescriptor(
			HTMLMediaElement.prototype,
			"play"
		);
		const streams: MediaStream[] = [];
		const camera = (): MediaStream => {
			const canvas = document.createElement("canvas");
			canvas.getContext("2d")!.fillRect(0, 0, 10, 10);
			const stream = canvas.captureStream(30);
			streams.push(stream);
			return stream;
		};
		// The rear camera opens only when the test says so
		let open_rear: () => void = () => {};
		try {
			Object.defineProperty(navigator, "mediaDevices", {
				configurable: true,
				value: {
					getUserMedia: (constraints: MediaStreamConstraints) => {
						const video = constraints.video as {
							deviceId?: { exact: string };
						};
						if (video?.deviceId?.exact !== "rear-camera") {
							return Promise.resolve(camera());
						}
						return new Promise<MediaStream>((resolve) => {
							open_rear = () => resolve(camera());
						});
					},
					enumerateDevices: async () => [
						{
							deviceId: "front-camera",
							groupId: "cameras",
							kind: "videoinput",
							label: "Front camera"
						},
						{
							deviceId: "rear-camera",
							groupId: "cameras",
							kind: "videoinput",
							label: "Rear camera"
						}
					]
				}
			});
			Object.defineProperty(HTMLMediaElement.prototype, "play", {
				configurable: true,
				value: async () => {}
			});

			const { getByRole, listen } = await render(Image, {
				...default_props,
				sources: ["webcam"],
				streaming: true,
				stream_transport: "webrtc"
			} as any);
			const stream = listen("stream");

			await fireEvent.click(
				getByRole("button", { name: "Click to Access Webcam" })
			);
			await fireEvent.click(
				await waitFor(() =>
					getByRole("button", { name: "select input source" })
				)
			);
			await fireEvent.change(getByRole("combobox", { name: "select source" }), {
				target: { value: "rear-camera" }
			});
			// The first click closes the camera list, the second records
			await fireEvent.click(getByRole("button", { name: "capture photo" }));
			await fireEvent.click(getByRole("button", { name: "capture photo" }));
			await waitFor(() => expect(stream).toHaveBeenCalledTimes(1));
			open_rear();

			await waitFor(() => expect(streams).toHaveLength(2));
			await new Promise((resolve) => setTimeout(resolve, 50));
			// The stream got the front camera, which stays on; the late rear one
			// is not used
			expect(streams[0].getVideoTracks()[0].readyState).toBe("live");
			expect(streams[1].getVideoTracks()[0].readyState).toBe("ended");
		} finally {
			if (media_devices_descriptor) {
				Object.defineProperty(
					navigator,
					"mediaDevices",
					media_devices_descriptor
				);
			} else {
				Reflect.deleteProperty(navigator, "mediaDevices");
			}
			if (play_descriptor) {
				Object.defineProperty(
					HTMLMediaElement.prototype,
					"play",
					play_descriptor
				);
			} else {
				Reflect.deleteProperty(HTMLMediaElement.prototype, "play");
			}
		}
	});

	test("mirror: auto mirrors front cameras but not rear cameras", async () => {
		const media_devices_descriptor = Object.getOwnPropertyDescriptor(
			navigator,
			"mediaDevices"
		);
		const play_descriptor = Object.getOwnPropertyDescriptor(
			HTMLMediaElement.prototype,
			"play"
		);

		const make_stream = (deviceId: string, facingMode: string): MediaStream => {
			const track = {
				getSettings: () => ({ deviceId, facingMode }),
				stop: () => {}
			};
			const stream = new MediaStream();
			Object.defineProperty(stream, "getTracks", { value: () => [track] });
			Object.defineProperty(stream, "getVideoTracks", {
				value: () => [track]
			});
			return stream;
		};

		try {
			Object.defineProperty(navigator, "mediaDevices", {
				configurable: true,
				value: {
					getUserMedia: async (constraints: MediaStreamConstraints) =>
						(constraints.video as any)?.deviceId?.exact === "rear-camera"
							? make_stream("rear-camera", "environment")
							: make_stream("front-camera", "user"),
					enumerateDevices: async () => [
						{
							deviceId: "front-camera",
							groupId: "mobile-cameras",
							kind: "videoinput",
							label: "Front camera"
						},
						{
							deviceId: "rear-camera",
							groupId: "mobile-cameras",
							kind: "videoinput",
							label: "Rear camera"
						}
					]
				}
			});
			Object.defineProperty(HTMLMediaElement.prototype, "play", {
				configurable: true,
				value: async () => {}
			});

			const { getByRole, getByTestId } = await render(Image, {
				...default_props,
				sources: ["webcam"],
				webcam_options: { mirror: "auto", constraints: {} }
			});
			const video = getByTestId("webcam-video");

			await fireEvent.click(
				getByRole("button", { name: "Click to Access Webcam" })
			);
			await waitFor(() => expect(video).toHaveClass("flip"));

			const select_device = async (device_id: string): Promise<void> => {
				await fireEvent.click(
					await waitFor(() =>
						getByRole("button", { name: "select input source" })
					)
				);
				const selector = getByRole("combobox", {
					name: "select source"
				}) as HTMLSelectElement;
				selector.value = device_id;
				await fireEvent.change(selector);
			};

			await select_device("rear-camera");
			await waitFor(() => expect(video).not.toHaveClass("flip"));

			await select_device("front-camera");
			await waitFor(() => expect(video).toHaveClass("flip"));
		} finally {
			if (media_devices_descriptor) {
				Object.defineProperty(
					navigator,
					"mediaDevices",
					media_devices_descriptor
				);
			} else {
				Reflect.deleteProperty(navigator, "mediaDevices");
			}

			if (play_descriptor) {
				Object.defineProperty(
					HTMLMediaElement.prototype,
					"play",
					play_descriptor
				);
			} else {
				Reflect.deleteProperty(HTMLMediaElement.prototype, "play");
			}
		}
	});

	test("denied camera permission dispatches an error", async () => {
		const get_user_media = vi
			.spyOn(navigator.mediaDevices, "getUserMedia")
			.mockRejectedValue(new DOMException("denied", "NotAllowedError"));

		try {
			const { getByRole, listen } = await render(Image, {
				...default_props,
				sources: ["webcam"]
			});
			const error = listen("error");

			await fireEvent.click(
				getByRole("button", { name: "Click to Access Webcam" })
			);

			await waitFor(() =>
				expect(error).toHaveBeenCalledWith("image.allow_webcam_access")
			);
		} finally {
			get_user_media.mockRestore();
		}
	});
});

describe("Props: interactive", () => {
	afterEach(() => cleanup());

	test("interactive=true shows an upload area when value is null", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			interactive: true,
			value: null
		});

		expect(getByLabelText("image.drop_to_upload")).toBeTruthy();
	});

	test("interactive=false renders the image without upload controls", async () => {
		const { container, queryByLabelText } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			buttons: ["fullscreen"]
		});

		const img = container.querySelector("img");
		expect(img).toBeTruthy();
		// No upload area or source selection in static mode
		expect(queryByLabelText("image.drop_to_upload")).toBeNull();
		expect(queryByLabelText("Upload file")).toBeNull();
	});

	test("interactive=false with null value does not show upload area", async () => {
		const { queryByLabelText } = await render(Image, {
			...default_props,
			interactive: false,
			value: null
		});

		expect(queryByLabelText("image.drop_to_upload")).toBeNull();
	});
});

describe("Events: change", () => {
	afterEach(() => cleanup());

	test("setting value triggers change event", async () => {
		const { listen, set_data } = await render(Image, {
			...default_props,
			value: null
		});

		const change = listen("change");

		await set_data({ value: fake_value });

		expect(change).toHaveBeenCalledTimes(1);
	});

	test("change event is not triggered on mount with a default value", async () => {
		const { listen } = await render(Image, {
			...default_props,
			value: fake_value
		});

		const change = listen("change", { retrospective: true });

		expect(change).not.toHaveBeenCalled();
	});

	test("changing value multiple times triggers change each time", async () => {
		const { listen, set_data } = await render(Image, {
			...default_props,
			value: null
		});

		const change = listen("change");

		const value_a = { ...fake_value, url: "https://example.com/a.png" };
		const value_b = { ...fake_value, url: "https://example.com/b.png" };

		await set_data({ value: value_a });
		await set_data({ value: value_b });

		expect(change).toHaveBeenCalledTimes(2);
	});

	test("setting value to null after a value triggers change", async () => {
		const { listen, set_data } = await render(Image, {
			...default_props,
			value: fake_value
		});

		const change = listen("change");

		await set_data({ value: null });

		expect(change).toHaveBeenCalledTimes(1);
	});
});

describe("Props: buttons (static mode)", () => {
	afterEach(() => cleanup());

	test("buttons with download shows download link", async () => {
		const { container } = await render(Image, {
			...default_props,
			interactive: false,
			value: {
				...TEST_JPG,
				is_stream: false
			},
			buttons: ["download"]
		});

		const downloadLink = container.querySelector("a.download-link");
		expect(downloadLink).toBeTruthy();

		const { suggested_filename } = await download_file("a.download-link");
		expect(suggested_filename).toBe("cheetah1.jpg");
	});

	test("buttons with fullscreen shows fullscreen button", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			buttons: ["fullscreen"]
		});

		expect(getByLabelText("Fullscreen")).toBeTruthy();
	});

	test("clicking the fullscreen button toggles fullscreen in interactive mode", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			interactive: true,
			value: fake_value,
			buttons: ["fullscreen"]
		});

		await fireEvent.click(getByLabelText("Fullscreen"));
		await waitFor(() => {
			expect(getByLabelText("Exit fullscreen mode")).toBeVisible();
		});

		await fireEvent.click(getByLabelText("Exit fullscreen mode"));
		await waitFor(() => {
			expect(getByLabelText("Fullscreen")).toBeVisible();
		});
	});

	test("fullscreen block does not extend beneath the window scrollbar", async () => {
		// Reserve a 16px scrollbar gutter so the window scrollbar takes layout
		// space, as classic (non-overlay) scrollbars do on Windows (#11982).
		// The box-sizing rule mirrors the app's global reset.css, which is not
		// loaded in the test environment.
		const style = document.createElement("style");
		style.textContent =
			"html { scrollbar-gutter: stable; } ::-webkit-scrollbar { width: 16px; } * { box-sizing: border-box; }";
		document.head.appendChild(style);
		const filler = document.createElement("div");
		filler.style.height = "5000px";
		document.body.appendChild(filler);
		// A fixed element spanning left:0/right:0 measures the visible viewport
		// width, which excludes the scrollbar gutter.
		const probe = document.createElement("div");
		probe.style.cssText = "position: fixed; left: 0; right: 0; height: 1px;";
		document.body.appendChild(probe);

		try {
			const visible_width = probe.getBoundingClientRect().width;
			expect(visible_width).toBeLessThan(window.innerWidth);

			const { getByLabelText } = await render(Image, {
				...default_props,
				interactive: true,
				value: fake_value,
				buttons: ["fullscreen"]
			});

			await fireEvent.click(getByLabelText("Fullscreen"));
			const block = await waitFor(() => {
				const el = document.querySelector(".block.fullscreen");
				expect(el).toBeTruthy();
				// Wait out the pop-out animation: the block must have reached
				// its final, (at least) full-viewport width before measuring.
				expect(el?.getBoundingClientRect().width).toBeGreaterThanOrEqual(
					visible_width - 1
				);
				return el as HTMLElement;
			});

			expect(block.getBoundingClientRect().right).toBeLessThanOrEqual(
				visible_width
			);
			const wrapper = block.querySelector(
				".icon-button-wrapper"
			) as HTMLElement;
			expect(wrapper).toBeTruthy();
			expect(wrapper.getBoundingClientRect().right).toBeLessThanOrEqual(
				visible_width
			);
		} finally {
			style.remove();
			filler.remove();
			probe.remove();
		}
	});

	test("empty buttons array shows no action buttons", async () => {
		const { queryByLabelText } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			buttons: []
		});

		expect(queryByLabelText("Fullscreen")).toBeNull();
		expect(queryByLabelText("common.download")).toBeNull();
	});

	test("custom button renders and dispatches custom_button_click", async () => {
		const { listen, getByLabelText } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			buttons: [{ value: "Analyze", id: 7, icon: null }]
		});

		const custom = listen("custom_button_click");
		const btn = getByLabelText("Analyze");

		await fireEvent.click(btn);

		expect(custom).toHaveBeenCalledTimes(1);
		expect(custom).toHaveBeenCalledWith({ id: 7 });
	});
});

describe("Props: buttons (interactive mode)", () => {
	afterEach(() => cleanup());

	test("clear button appears when image has a value", async () => {
		const { getByLabelText } = await render(Image, {
			...default_props,
			interactive: true,
			value: fake_value
		});

		const clearBtn = getByLabelText("Remove Image");
		expect(clearBtn).toBeTruthy();
	});

	test("clear button is not present when there is no image value", async () => {
		const { queryByLabelText, getByLabelText } = await render(Image, {
			...default_props,
			interactive: true,
			value: null
		});

		// Smoke test: component rendered
		expect(getByLabelText("image.drop_to_upload")).toBeTruthy();
		expect(queryByLabelText("Remove Image")).toBeNull();
	});

	test("clicking clear button removes the image and dispatches clear and input", async () => {
		const { getByLabelText, listen } = await render(Image, {
			...default_props,
			interactive: true,
			value: fake_value
		});

		const clear = listen("clear");
		const input = listen("input");
		const clearBtn = getByLabelText("Remove Image");

		await fireEvent.click(clearBtn);

		expect(clear).toHaveBeenCalledTimes(1);
		expect(input).toHaveBeenCalledTimes(1);
	});
});

describe("Live media of a WebRTC stream", () => {
	afterEach(() => cleanup());

	test("an interactive output shows the stream it receives, and its own controls after", async () => {
		// e.g. an output that is also the input of another event
		const { getByTestId, queryByTestId, set_data } = await render(Image, {
			...default_props,
			interactive: true
		});
		expect(queryByTestId("live-video")).toBeNull();
		await set_data({ live_stream: new MediaStream() });
		await waitFor(() => expect(getByTestId("live-video")).toBeTruthy());
		await set_data({ live_stream: null });
		await waitFor(() => expect(queryByTestId("live-video")).toBeNull());
	});
});

describe("Outputs that arrive faster than their images load", () => {
	afterEach(() => {
		cleanup();
		vi.unstubAllGlobals();
	});

	test("an image shows once loaded, and only the latest output waiting loads next", async () => {
		const loads: { src: string; finish: () => void }[] = [];
		class SlowImage {
			onload: (() => void) | null = null;
			onerror: (() => void) | null = null;
			set src(url: string) {
				loads.push({ src: url, finish: () => this.onload?.() });
			}
		}
		vi.stubGlobal("Image", SlowImage);
		const output = (name: string): typeof fake_value => ({
			...fake_value,
			url: `https://example.com/${name}.png`
		});
		const { container, set_data } = await render(Image, {
			...default_props,
			interactive: false,
			value: output("a")
		});
		const shown = (): string | null | undefined =>
			container.querySelector("img")?.getAttribute("src");
		expect(shown()).toBe(output("a").url);

		await set_data({ value: output("b") });
		await set_data({ value: output("c") });
		await set_data({ value: output("d") });
		expect(shown()).toBe(output("a").url);
		expect(loads.map((l) => l.src)).toEqual([output("b").url]);

		loads[0].finish();
		await waitFor(() => expect(shown()).toBe(output("b").url));
		expect(loads.map((l) => l.src)).toEqual([output("b").url, output("d").url]);
		loads[1].finish();
		await waitFor(() => expect(shown()).toBe(output("d").url));
	});
});

describe("get_data", () => {
	afterEach(() => cleanup());

	test("get_data returns the current value", async () => {
		const { get_data, set_data } = await render(Image, {
			...default_props,
			value: null
		});

		const initial = await get_data();
		expect(initial.value).toBeNull();

		await set_data({ value: fake_value });

		const updated = await get_data();
		expect(updated.value).toEqual(fake_value);
	});
});

describe("Selectable", () => {
	afterEach(() => cleanup());

	test("selectable mode shows crosshair cursor on the image", async () => {
		const { container } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			_selectable: true,
			buttons: []
		});

		const frame = container.querySelector(".selectable");
		expect(frame).toBeTruthy();
	});

	test("non-selectable mode does not show crosshair cursor", async () => {
		const { container } = await render(Image, {
			...default_props,
			interactive: false,
			value: fake_value,
			_selectable: false,
			buttons: []
		});

		const frame = container.querySelector(".selectable");
		expect(frame).toBeNull();
	});
});

describe("get_coordinates_of_clicked_image", () => {
	function make_mock_event(
		clientX: number,
		clientY: number,
		imgProps: { naturalWidth: number; naturalHeight: number },
		rect: { left: number; top: number; width: number; height: number }
	): MouseEvent {
		const imgEl = document.createElement("img");
		Object.defineProperty(imgEl, "naturalWidth", {
			value: imgProps.naturalWidth
		});
		Object.defineProperty(imgEl, "naturalHeight", {
			value: imgProps.naturalHeight
		});
		imgEl.getBoundingClientRect = () => ({
			left: rect.left,
			top: rect.top,
			width: rect.width,
			height: rect.height,
			right: rect.left + rect.width,
			bottom: rect.top + rect.height,
			x: rect.left,
			y: rect.top,
			toJSON: () => {}
		});

		const container = document.createElement("div");
		container.appendChild(imgEl);

		return {
			currentTarget: container,
			clientX,
			clientY
		} as unknown as MouseEvent;
	}

	test("returns correct coordinates for a 1:1 scale image", () => {
		const evt = make_mock_event(
			50,
			50,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 0,
				top: 0,
				width: 100,
				height: 100
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([50, 50]);
	});

	test("returns correct coordinates when image is scaled down", () => {
		// 200x200 natural, displayed at 100x100, click at (25, 25) in viewport
		const evt = make_mock_event(
			25,
			25,
			{
				naturalWidth: 200,
				naturalHeight: 200
			},
			{
				left: 0,
				top: 0,
				width: 100,
				height: 100
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([50, 50]);
	});

	test("accounts for container offset", () => {
		const evt = make_mock_event(
			60,
			70,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 10,
				top: 20,
				width: 100,
				height: 100
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([50, 50]);
	});

	test("returns null when click is outside image bounds", () => {
		// Click at (-5, 50) relative to image → x = -5 which is < 0
		const evt = make_mock_event(
			-5,
			50,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 0,
				top: 0,
				width: 100,
				height: 100
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toBeNull();
	});

	test("returns null when click is beyond the right edge", () => {
		const evt = make_mock_event(
			105,
			50,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 0,
				top: 0,
				width: 100,
				height: 100
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toBeNull();
	});

	test("handles landscape image with letterboxing (xScale > yScale)", () => {
		// 400x200 natural image displayed in 200x200 container
		// xScale = 400/200 = 2, yScale = 200/200 = 1
		// xScale > yScale, so displayed_height = 200/2 = 100, y_offset = 50
		// Click at (100, 100): x = (100-0)*2 = 200, y = (100-0-50)*2 = 100
		const evt = make_mock_event(
			100,
			100,
			{
				naturalWidth: 400,
				naturalHeight: 200
			},
			{
				left: 0,
				top: 0,
				width: 200,
				height: 200
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([200, 100]);
	});

	test("handles portrait image with pillarboxing (yScale > xScale)", () => {
		// 200x400 natural image displayed in 200x200 container
		// xScale = 200/200 = 1, yScale = 400/200 = 2
		// yScale > xScale, so displayed_width = 200/2 = 100, x_offset = 50
		// Click at (100, 100): x = (100-0-50)*2 = 100, y = (100-0)*2 = 200
		const evt = make_mock_event(
			100,
			100,
			{
				naturalWidth: 200,
				naturalHeight: 400
			},
			{
				left: 0,
				top: 0,
				width: 200,
				height: 200
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([100, 200]);
	});

	test("handles image shown at natural size with empty space on both axes", () => {
		// `object-fit: scale-down` never upscales: a 100x100 natural image in
		// a 400x300 box is drawn at natural size, centered at offset (150, 100).
		// Click at (150, 100) = top-left corner of the drawn image.
		const evt = make_mock_event(
			150,
			100,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 0,
				top: 0,
				width: 400,
				height: 300
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([0, 0]);
	});

	test("returns null when click is in the empty space around a natural-size image", () => {
		// 100x100 natural image in a 1920x1080 box: drawn at natural size,
		// centered at offset (910, 490). A click at (500, 540) is inside the
		// box but left of the drawn image, so no image pixel is under it.
		const evt = make_mock_event(
			500,
			540,
			{
				naturalWidth: 100,
				naturalHeight: 100
			},
			{
				left: 0,
				top: 0,
				width: 1920,
				height: 1080
			}
		);

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toBeNull();
	});

	test("returns [NaN, NaN] when currentTarget is not an Element", () => {
		const evt = {
			currentTarget: {},
			clientX: 50,
			clientY: 50
		} as unknown as MouseEvent;

		const result = get_coordinates_of_clicked_image(evt);
		expect(result).toEqual([NaN, NaN]);
	});
});

const upload_props = {
	...default_props,
	sources: ["upload"] as "upload"[],
	interactive: true,
	value: null,
	root: "https://example.com",
	client: mock_client()
};

describe("Events: upload via file input", () => {
	afterEach(() => cleanup());

	test("selecting a file triggers upload, change, and input events", async () => {
		const { listen } = await render(Image, upload_props);

		const upload = listen("upload");
		const change = listen("change");
		const input = listen("input");

		await upload_file(TEST_JPG);

		await waitFor(() => {
			expect(upload).toHaveBeenCalledTimes(1);
		});
		expect(input).toHaveBeenCalledTimes(1);
		expect(change).toHaveBeenCalledTimes(1);
	});

	test("drag and drop a file triggers upload, change, and input events", async () => {
		const { listen } = await render(Image, upload_props);

		const upload = listen("upload");
		const change = listen("change");
		const input = listen("input");

		await drop_file(TEST_PNG, "[aria-label='image.drop_to_upload']");

		await waitFor(() => {
			expect(upload).toHaveBeenCalledTimes(1);
		});
		expect(input).toHaveBeenCalledTimes(1);
		expect(change).toHaveBeenCalledTimes(1);
	});

	test("dropping a file onto an existing image replaces it", async () => {
		const { listen, getByAltText, get_data } = await render(Image, {
			...upload_props,
			value: fake_value,
			alt_text: "existing image"
		});

		const upload = listen("upload");

		const dt = new DataTransfer();
		dt.items.add(new File(["png"], "new.png", { type: "image/png" }));
		getByAltText("existing image").dispatchEvent(
			new DragEvent("drop", { dataTransfer: dt, bubbles: true })
		);
		// Browsers empty a drop's DataTransfer once the event has been dispatched.
		dt.items.clear();

		await waitFor(() => {
			expect(upload).toHaveBeenCalledTimes(1);
		});
		expect((await get_data()).value.orig_name).toBe("new.png");
	});

	test("upload failure dispatches error event with the message", async () => {
		const failing_upload = vi
			.fn()
			.mockRejectedValue(new Error("File too large"));
		const { listen } = await render(Image, {
			...upload_props,
			client: {
				upload: failing_upload,
				stream: async () => ({ onmessage: null, close: () => {} })
			}
		});

		const error = listen("error");

		await upload_file(TEST_JPG);

		await waitFor(() => {
			expect(failing_upload).toHaveBeenCalled();
		});

		await waitFor(() => {
			expect(error).toHaveBeenCalledTimes(1);
		});
		expect(error).toHaveBeenCalledWith("File too large");
	});
});
