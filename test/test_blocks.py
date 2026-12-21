import asyncio
import copy
import gc
import io
import json
import os
import pathlib
import random
import sys
import threading
import time
import uuid
import warnings
from concurrent.futures import wait
from contextlib import contextmanager
from functools import partial
from string import capwords
from unittest.mock import mock_open, patch

import gradio_client as grc
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from gradio_client import Client
from PIL import Image

import gradio as gr
from gradio import blocks, helpers
from gradio.components.audio import _stream_encoders
from gradio.context import LocalContext
from gradio.data_classes import GradioModel, GradioRootModel
from gradio.events import SelectData
from gradio.exceptions import ComponentProcessingError, DuplicateBlockError
from gradio.queueing import create_validator_fn, process_validation_response
from gradio.route_utils import API_PREFIX
from gradio.state_holder import SessionState
from gradio.utils import assert_configs_are_equivalent_besides_ids, cancel_tasks

pytest_plugins = ("pytest_asyncio",)

os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"


@contextmanager
def captured_output():
    new_out, new_err = io.StringIO(), io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = new_out, new_err
        yield sys.stdout, sys.stderr
    finally:
        sys.stdout, sys.stderr = old_out, old_err


class TestBlocksMethods:
    maxDiff = None

    def test_set_share_is_false_by_default(self):
        with gr.Blocks() as demo:
            assert not demo.share

    @patch("gradio.networking.setup_tunnel")
    @patch("gradio.utils.colab_check")
    def test_set_share_in_colab(self, mock_colab_check, mock_setup_tunnel):
        mock_colab_check.return_value = True
        mock_setup_tunnel.return_value = "http://localhost:7860/"
        with gr.Blocks() as demo:
            # self.share is False when instantiating the class
            assert not demo.share
            # share default is True, if share is None in colab and queueing
            demo.launch(prevent_thread_lock=True)
            assert demo.share
            demo.close()
            # share is also true, if share is None in colab with queueing
            demo.queue()
            demo.launch(prevent_thread_lock=True)
            assert demo.share
            demo.close()

    def test_load_from_config(self):
        fake_url = "https://fake.hf.space"

        def update(name):
            return f"Welcome to Gradio, {name}!"

        with gr.Blocks() as demo1:
            inp = gr.Textbox(placeholder="What is your name?")
            out = gr.Textbox()

            inp.submit(fn=update, inputs=inp, outputs=out, api_name="greet")

            gr.Image(height=54, width=240)

        config1 = demo1.get_config_file()
        demo2 = gr.Blocks.from_config(config1, [update], "https://fake.hf.space")

        for component in config1["components"]:
            component["props"]["proxy_url"] = f"{fake_url}/"
        config2 = demo2.get_config_file()
        assert assert_configs_are_equivalent_besides_ids(config1, config2)

    def test_load_from_config_proxies_initial_file_values(self):
        proxy_url = "https://private-space.hf.space"
        remote_path = "/tmp/gradio/private-cat.png"
        upstream_url = f"{proxy_url}{API_PREFIX}/file={remote_path}"
        file_data = {
            "path": remote_path,
            "url": upstream_url,
            "meta": {"_type": "gradio.FileData"},
        }

        with gr.Blocks() as demo:
            gallery = gr.Gallery()

        config = demo.get_config_file()
        gallery_config = next(
            component
            for component in config["components"]
            if component["id"] == gallery._id
        )
        gallery_config["props"]["value"] = [
            {"image": file_data, "caption": "Private image"}
        ]

        loaded = gr.Blocks.from_config(config, [], proxy_url)
        loaded_gallery = next(
            block for block in loaded.blocks.values() if isinstance(block, gr.Gallery)
        )
        image = loaded_gallery.value[0]["image"]  # type: ignore
        assert image["path"] == remote_path
        assert image["url"] == (
            f"{API_PREFIX}/proxy={proxy_url}{API_PREFIX}/file={remote_path}"
        )

    def test_load_from_config_ignores_empty_component_proxy_url(self, tmp_path):
        proxy_url = "https://private-space.hf.space"
        remote_path = tmp_path / "private.txt"
        remote_path.write_text("local file must stay private")

        with gr.Blocks() as demo:
            gallery = gr.Gallery()

        config = demo.get_config_file()
        gallery_config = next(
            component
            for component in config["components"]
            if component["id"] == gallery._id
        )
        gallery_config["props"]["proxy_url"] = ""
        gallery_config["props"]["value"] = [
            {
                "image": {
                    "path": str(remote_path),
                    "meta": {"_type": "gradio.FileData"},
                },
                "caption": None,
            }
        ]

        loaded = gr.Blocks.from_config(config, [], proxy_url)
        loaded_gallery = next(
            block for block in loaded.blocks.values() if isinstance(block, gr.Gallery)
        )
        image = loaded_gallery.value[0]["image"]
        assert image["path"] == str(remote_path)
        assert image["url"] == (
            f"{API_PREFIX}/proxy={proxy_url}{API_PREFIX}/file={remote_path}"
        )
        assert not loaded_gallery.temp_files

    @pytest.mark.parametrize("avatar_form", ["path", "file_data"])
    def test_load_from_config_proxies_constructor_file_paths(
        self, tmp_path, avatar_form
    ):
        proxy_url = "https://private-space.hf.space"
        local_path = tmp_path / "private.png"
        local_path.write_bytes(b"local file must stay private")

        with gr.Blocks() as demo:
            chatbot = gr.Chatbot()
            button = gr.Button()

        config = demo.get_config_file()
        for component in config["components"]:
            props = component["props"]
            if component["id"] == chatbot._id:
                avatar = (
                    str(local_path)
                    if avatar_form == "path"
                    else {
                        "path": str(local_path),
                        "url": f"{API_PREFIX}/file={local_path}",
                        "meta": {"_type": "gradio.FileData"},
                    }
                )
                props["avatar_images"] = [avatar, None]
                props["proxy_url"] = ""
            elif component["id"] == button._id:
                props["icon"] = str(local_path)
                props["proxy_url"] = ""

        loaded = gr.Blocks.from_config(config, [], proxy_url)
        loaded_chatbot = next(
            block for block in loaded.blocks.values() if isinstance(block, gr.Chatbot)
        )
        loaded_button = next(
            block for block in loaded.blocks.values() if isinstance(block, gr.Button)
        )
        expected_url = f"{API_PREFIX}/proxy={proxy_url}{API_PREFIX}/file={local_path}"
        assert loaded_chatbot.avatar_images[0]["url"] == expected_url
        assert loaded_button.icon["url"] == expected_url
        assert not loaded_chatbot.temp_files
        assert not loaded_button.temp_files

    def test_from_config_rejects_non_hf_space_proxy_url(self):
        """`Blocks.from_config()` must only register `proxy_url`s whose host
        ends in `.hf.space` — otherwise a malicious config (or a malicious
        `gr.load()` source) could seed `blocks.proxy_urls` with internal /
        SSRF targets that `App.build_proxy_request` would later treat as
        legitimate. Regression coverage for GHSA-jmh7-g254-2cq9.
        """

        def update(name):
            return f"Welcome to Gradio, {name}!"

        with gr.Blocks() as demo:
            inp = gr.Textbox(placeholder="What is your name?")
            out = gr.Textbox()
            inp.submit(fn=update, inputs=inp, outputs=out, api_name="greet")

        config = demo.get_config_file()

        # 1. Top-level non-.hf.space proxy_url must not be registered.
        blocks1 = gr.Blocks.from_config(config, [update], "http://169.254.169.254")
        assert blocks1.proxy_urls == set()

        # 2. Suffix-confusion attempt (`.hf.space.evil.com`) must be rejected
        # by the `str.endswith(".hf.space")` guard.
        blocks2 = gr.Blocks.from_config(
            config, [update], "https://victim.hf.space.evil.com"
        )
        assert blocks2.proxy_urls == set()

        # 3. Child components carrying a malicious `proxy_url` in their
        # props (e.g. via a tampered remote `gr.load()` config) must also
        # be filtered, even when the top-level `proxy_url` is legitimate.
        poisoned_config = copy.deepcopy(config)
        for component in poisoned_config["components"]:
            component["props"]["proxy_url"] = "http://internal-service.local/"
        blocks3 = gr.Blocks.from_config(
            poisoned_config, [update], "https://benign.hf.space"
        )
        assert blocks3.proxy_urls == {"https://benign.hf.space"}
        assert all(
            not url.startswith("http://internal-service.local")
            for url in blocks3.proxy_urls
        )

        # 4. Legitimate `.hf.space` hosts on both top-level and children
        # are registered (positive control).
        good_config = copy.deepcopy(config)
        for component in good_config["components"]:
            component["props"]["proxy_url"] = "https://child.hf.space/"
        blocks4 = gr.Blocks.from_config(good_config, [update], "https://root.hf.space")
        assert "https://root.hf.space" in blocks4.proxy_urls
        assert "https://child.hf.space/" in blocks4.proxy_urls

    def test_load_from_config_with_blocks_events(self):
        fake_url = "https://fake.hf.space"

        def fn():
            return "Hello"

        with gr.Blocks() as demo:
            t = gr.Textbox()
            demo.load(fn, None, t)

        config = demo.get_config_file()
        gr.Blocks.from_config(config, [fn], fake_url)  # Should not raise

    def test_partial_fn_in_config(self):
        def greet(name, formatter):
            return formatter(f"Hello {name}!")

        greet_upper_case = partial(greet, formatter=capwords)
        with gr.Blocks() as demo:
            t = gr.Textbox()
            o = gr.Textbox()
            t.change(greet_upper_case, t, o)

        assert len(demo.fns) == 1
        assert "fn" in str(demo.fns[0])

    @pytest.mark.asyncio
    async def test_dict_inputs_in_config(self):
        with gr.Blocks() as demo:
            first = gr.Textbox()
            last = gr.Textbox()
            btn = gr.Button()
            greeting = gr.Textbox()

            def greet(data):
                return f"Hello {data[first]} {data[last]}"

            btn.click(greet, {first, last}, greeting)

        result = await demo.process_api(
            inputs=["huggy", "face"], block_fn=0, state=None
        )
        assert result["data"] == ["Hello huggy face"]

    @pytest.mark.asyncio
    async def test_async_function(self):
        async def wait(x):
            await asyncio.sleep(0.01)
            return x

        with gr.Blocks() as demo:
            text = gr.Textbox()
            button = gr.Button()
            button.click(wait, [text], [text])

            start = time.time()
            result = await demo.process_api(inputs=[1], block_fn=0, state=None)
            end = time.time()
            difference = end - start
            assert difference >= 0.01
            assert result

    @pytest.mark.asyncio
    async def test_process_api_average_duration_excludes_manual_cache_hits(self):
        def double(x, c=gr.Cache()):
            hit = c.get(x)
            if hit is not None:
                return hit["value"]
            time.sleep(0.02)
            value = x * 2
            c.set(x, value=value)
            return value

        with gr.Blocks() as demo:
            text = gr.Number()
            output = gr.Number()
            button = gr.Button()
            button.click(double, [text], [output])

        first = await demo.process_api(inputs=[3], block_fn=0, state=None)
        second = await demo.process_api(inputs=[3], block_fn=0, state=None)

        assert first["used_cache"] is None
        assert second["used_cache"] == "partial"
        assert first["average_duration"] is not None
        assert second["average_duration"] == pytest.approx(first["average_duration"])
        assert demo.fns[0].total_runs == 1

    @patch("gradio.analytics._do_analytics_request")
    def test_initiated_analytics(self, mock_anlaytics, monkeypatch):
        monkeypatch.setenv("GRADIO_ANALYTICS_ENABLED", "True")
        with gr.Blocks():
            pass
        mock_anlaytics.assert_called_once()

    @patch("gradio.analytics._do_analytics_request")
    def test_launch_analytics_does_not_error_with_invalid_blocks(
        self, mock_anlaytics, monkeypatch
    ):
        monkeypatch.setenv("GRADIO_ANALYTICS_ENABLED", "True")
        with gr.Blocks():
            t1 = gr.Textbox()

        with gr.Blocks() as demo:
            t2 = gr.Textbox()
            t2.change(lambda x: x, t2, t1)

        demo.launch(prevent_thread_lock=True)
        mock_anlaytics.assert_called()

    def test_show_error(self):
        with gr.Blocks() as demo:
            pass

        assert demo.show_error
        demo.launch(prevent_thread_lock=True)
        assert not demo.show_error
        demo.close()
        demo.launch(show_error=True, prevent_thread_lock=True)
        assert demo.show_error
        demo.close()

    def test_custom_css(self):
        css = """
            .gr-button {
                color: white;
                border-color: black;
                background: black;
            }
        """
        css = css * 5  # simulate a long css string
        with gr.Blocks() as block:
            pass
        block.launch(prevent_thread_lock=True, css=css)
        assert block.css == css
        block.close()

    @pytest.mark.asyncio
    async def test_restart_after_close(self, connect):
        io = gr.Interface(
            lambda s: s, gr.Textbox(), gr.Textbox(), api_name="predict"
        ).queue()

        with connect(io) as client:
            assert client.predict("freddy", api_name="/predict") == "freddy"
        # connect launches the interface which is what we need to test
        with connect(io) as client:
            assert client.predict("Victor", api_name="/predict") == "Victor"

    @pytest.mark.asyncio
    async def test_async_generators(self, connect):
        async def async_iteration(count: int):
            for i in range(count):
                yield i
                await asyncio.sleep(0.2)

        def iteration(count: int):
            for i in range(count):
                yield i
                time.sleep(0.2)

        with gr.Blocks() as demo:
            with gr.Row():
                with gr.Column():
                    num1 = gr.Number(value=4, precision=0)
                    o1 = gr.Number()
                    async_iterate = gr.Button(value="Async Iteration")
                    async_iterate.click(
                        async_iteration,
                        num1,
                        o1,
                        concurrency_limit=2,
                        concurrency_id="main",
                    )
                with gr.Column():
                    num2 = gr.Number(value=4, precision=0)
                    o2 = gr.Number()
                    iterate = gr.Button(value="Iterate")
                    iterate.click(iteration, num2, o2, concurrency_id="main")

        with connect(demo) as client:
            job_1 = client.submit(3, fn_index=0)
            job_2 = client.submit(4, fn_index=1)
            wait([job_1, job_2])

            assert job_1.outputs()[-1] == 2
            assert job_2.outputs()[-1] == 3

    def test_async_generators_interface(self, connect):
        async def async_iteration(count: int):
            for i in range(count):
                yield i
                await asyncio.sleep(0.2)

        demo = gr.Interface(
            async_iteration, gr.Number(precision=0), gr.Number(), api_name="predict"
        ).queue()
        outputs = []
        with connect(demo) as client:
            for output in client.submit(3, api_name="/predict"):
                outputs.append(output)
        assert outputs == [0, 1, 2]

    def test_sync_generators(self, connect):
        def generator(string):
            yield from string

        demo = gr.Interface(generator, "text", "text", api_name="predict").queue()
        outputs = []
        with connect(demo) as client:
            for output in client.submit("abc", api_name="/predict"):
                outputs.append(output)
        assert outputs == ["a", "b", "c"]
        demo.queue().launch(prevent_thread_lock=True)

    def test_varying_output_forms_with_generators(self, connect):
        generations = [
            {"a": 1},
            {"a": 1, "b": [1, 3]},
            {"b": [1, 3, 2]},
            1,
            2,
            3,
            [1, 2, {"x": 4, "y": 6}],
            {"data": [1, 2, {"x": 4, "y": 6}]},
            None,
            1.2,
        ]

        def generator():
            yield from generations

        def generator_random():
            indices = list(range(len(generations)))
            random.shuffle(indices)
            for i in indices:
                time.sleep(random.random() / 5)
                yield generations[i]

        with gr.Blocks() as demo:
            btn1 = gr.Button()
            btn2 = gr.Button()
            output_json = gr.JSON()
            btn1.click(generator, None, output_json, api_name="generator")
            btn2.click(generator_random, None, output_json, api_name="generator_random")

        with connect(demo) as client:
            outputs = []
            for output in client.submit(api_name="/generator"):
                outputs.append(output)
            assert outputs == generations

            outputs = []
            for output in client.submit(api_name="/generator_random"):
                outputs.append(output)
            for generation in generations:
                assert generation in outputs

    def test_socket_reuse(self):
        try:
            io = gr.Interface(lambda x: x, gr.Textbox(), gr.Textbox())
            io.launch(server_port=9441, prevent_thread_lock=True)
            io.close()
            io.launch(server_port=9441, prevent_thread_lock=True)
        finally:
            io.close()  # type: ignore

    def test_function_types_documented_in_config(self):
        def continuous_fn():
            return 42

        def generator_function():
            yield from range(10)

        with gr.Blocks() as demo:
            gr.Number(value=lambda: 2, every=2)
            meaning_of_life = gr.Number()
            counter = gr.Number()
            generator_btn = gr.Button(value="Generate")
            greeting = gr.Textbox()
            greet_btn = gr.Button(value="Greet")

            greet_btn.click(lambda: "Hello!", inputs=None, outputs=[greeting])
            generator_btn.click(generator_function, inputs=None, outputs=[counter])
            demo.load(continuous_fn, inputs=None, outputs=[meaning_of_life])

        assert "dependencies" in demo.config
        dependencies = demo.config["dependencies"]
        assert dependencies[0]["types"] == {
            "generator": False,
            "cancel": False,
        }
        assert dependencies[1]["types"] == {
            "generator": True,
            "cancel": False,
        }
        assert dependencies[2]["types"] == {
            "generator": False,
            "cancel": False,
        }
        assert dependencies[3]["types"] == {
            "generator": False,
            "cancel": False,
        }

    @patch(
        "gradio.themes.ThemeClass.from_hub",
        side_effect=ValueError("Something went wrong!"),
    )
    def test_use_default_theme_as_fallback(self, mock_from_hub):
        with pytest.warns(
            UserWarning, match="Cannot load freddyaboulton/this-theme-does-not-exist"
        ):
            with gr.Blocks() as demo:
                pass
            demo.launch(
                prevent_thread_lock=True,
                theme="freddyaboulton/this-theme-does-not-exist",
            )
            assert demo.theme.to_dict() == gr.themes.Default().to_dict()
            demo.close()

    def test_exit_called_at_launch(self):
        with gr.Blocks() as demo:
            gr.Textbox(uuid.uuid4)
        demo.launch(prevent_thread_lock=True)
        config = demo.get_config_file()
        assert "dependencies" in config
        assert len(config["dependencies"]) == 1


class TestTempFile:
    def test_pil_images_hashed(self, connect, gradio_temp_dir):
        images = [
            Image.new("RGB", (512, 512), color) for color in ("red", "green", "blue")
        ]

        def create_images(n_images):
            return random.sample(images, n_images)

        gallery = gr.Gallery()
        demo = gr.Interface(
            create_images,
            inputs="slider",
            outputs=gallery,
            api_name="predict",
        )
        with connect(demo) as client:
            client.predict(3, api_name="/predict")
            _ = client.predict(3, api_name="/predict")
        # only three files created and in temp directory
        assert len([f for f in gradio_temp_dir.glob("**/*") if f.is_file()]) == 3

    def test_no_empty_image_files(self, gradio_temp_dir, connect):
        file_dir = pathlib.Path(__file__).parent / "test_files"
        image = grc.handle_file(str(file_dir / "bus.png"))

        demo = gr.Interface(
            lambda x: x,
            inputs=gr.Image(type="filepath"),
            outputs=gr.Image(),
            api_name="predict",
        )
        with connect(demo) as client:
            _ = client.predict(image, api_name="/predict")
            _ = client.predict(image, api_name="/predict")
            _ = client.predict(image, api_name="/predict")
        # Upload creates a file. image preprocessing creates another one.
        assert len([f for f in gradio_temp_dir.glob("**/*") if f.is_file()]) == 2

    @pytest.mark.parametrize("component", [gr.UploadButton, gr.File])
    def test_file_component_uploads(self, component, connect, gradio_temp_dir):
        code_file = grc.handle_file(str(pathlib.Path(__file__)))
        demo = gr.Interface(
            lambda x: x.name, component(), gr.File(), api_name="predict"
        )
        with connect(demo) as client:
            _ = client.predict(code_file, api_name="/predict")
            _ = client.predict(code_file, api_name="/predict")
        # the upload route hashees the files so we get 1 from there
        # We create two tempfiles (empty) because API says we return
        # preprocess/postprocess will create the same file as the upload route
        # so 1 + 2 = 3
        assert len([f for f in gradio_temp_dir.glob("**/*") if f.is_file()]) == 3

    def test_no_empty_video_files(self, gradio_temp_dir, connect):
        file_dir = pathlib.Path(pathlib.Path(__file__).parent, "test_files")
        video = grc.handle_file(str(file_dir / "video_sample.mp4"))
        demo = gr.Interface(lambda x: x, gr.Video(), gr.Video(), api_name="predict")
        with connect(demo) as client:
            _ = client.predict(video, api_name="/predict")
            _ = client.predict(video, api_name="/predict")
        # Upload route and postprocessing return the same file
        assert len([f for f in gradio_temp_dir.glob("**/*") if f.is_file()]) == 1

    def test_no_empty_audio_files(self, gradio_temp_dir, connect):
        file_dir = pathlib.Path(pathlib.Path(__file__).parent, "test_files")
        audio = grc.handle_file(str(file_dir / "audio_sample.wav"))

        def reverse_audio(audio):
            sr, data = audio
            return (sr, np.flipud(data))

        demo = gr.Interface(
            fn=reverse_audio, inputs=gr.Audio(), outputs=gr.Audio(), api_name="predict"
        )
        with connect(demo) as client:
            _ = client.predict(audio, api_name="/predict")
            _ = client.predict(audio, api_name="/predict")
            # One for upload and one for reversal
            assert len([f for f in gradio_temp_dir.glob("**/*") if f.is_file()]) == 2


class TestComponentsInBlocks:
    def test_slider_random_value_config(self):
        with gr.Blocks() as demo:
            gr.Slider(
                value=11.2,
                minimum=-10.2,
                maximum=15,
                label="Non-random Slider (Static)",
            )
            gr.Slider(
                randomize=True,
                minimum=100,
                maximum=200,
                label="Random Slider (Input 1)",
            )
            gr.Slider(
                randomize=True,
                minimum=10,
                maximum=23.2,
                label="Random Slider (Input 2)",
            )
        for component in demo.blocks.values():
            if isinstance(component, gr.components.Component):
                if "Non-random" in component.label:  # type: ignore
                    assert not component.load_event_to_attach
                else:
                    assert component.load_event_to_attach
        assert "dependencies" in demo.config
        dependencies_on_load = [
            dep["targets"][0][1] == "load" for dep in demo.config["dependencies"]
        ]
        assert all(dependencies_on_load)
        assert len(dependencies_on_load) == 2

    def test_io_components_attach_load_events_when_value_is_fn(self, io_components):
        interface = gr.Interface(
            lambda *args: None,
            inputs=[comp(value=lambda: None, every=1) for comp in io_components],
            outputs=None,
        )
        assert "dependencies" in interface.config
        dependencies_on_load = [
            dep
            for dep in interface.config["dependencies"]
            if "load" in [target[1] for target in dep["targets"]]
        ]
        dependencies_on_tick = [
            dep
            for dep in interface.config["dependencies"]
            if "tick" in [target[1] for target in dep["targets"]]
        ]
        assert len(dependencies_on_load) == len(io_components)
        assert len(dependencies_on_tick) == len(io_components)

    def test_get_load_events(self, io_components):
        components = []
        with gr.Blocks() as demo:
            for component in io_components:
                components.append(component(value=lambda: None, every=1))
        assert "dependencies" in demo.config
        assert all(
            comp.load_event in demo.config["dependencies"] for comp in components
        )

    def test_component_load_events_target_root(self):
        with gr.Blocks() as demo:
            button = gr.Button(value=lambda: "Loaded")

        load_dependencies = [
            dep
            for dep in demo.config["dependencies"]
            if "load" in [target[1] for target in dep["targets"]]
        ]
        assert len(load_dependencies) == 1
        assert load_dependencies[0]["targets"][0][1] == "load"
        assert load_dependencies[0]["outputs"] == [button._id]

    def test_load_events_work_with_builtins(self):
        with gr.Blocks() as demo:
            gr.State(dict)
        demo.get_api_info()


class TestBlocksPostprocessing:
    @pytest.mark.asyncio
    async def test_blocks_do_not_filter_none_values_from_updates(self, io_components):
        io_components = [
            c()
            for c in io_components
            if c
            not in [
                gr.State,
                gr.Button,
                gr.ScatterPlot,
                gr.LinePlot,
                gr.BarPlot,
                gr.components.Fallback,
                gr.FileExplorer,
                gr.ParamViewer,
            ]
        ]
        with gr.Blocks() as demo:
            for component in io_components:
                component.render()
            btn = gr.Button(value="Reset")
            btn.click(
                lambda: [gr.update(value=None) for _ in io_components],
                inputs=[],
                outputs=io_components,
            )

        output = await demo.postprocess_data(
            demo.fns[0], [gr.update(value=None) for _ in io_components], state=None
        )

        def process_and_dump(component):
            output = component.postprocess(None)
            if isinstance(output, (GradioModel, GradioRootModel)):
                output = output.model_dump()
            return output

        assert all(
            o["value"] == process_and_dump(c)
            for o, c in zip(output, io_components, strict=False)
        )

    @pytest.mark.asyncio
    async def test_blocks_does_not_replace_keyword_literal(self):
        with gr.Blocks() as demo:
            text = gr.Textbox()
            btn = gr.Button(value="Reset")
            btn.click(
                lambda: gr.update(value="NO_VALUE"),
                inputs=[],
                outputs=text,
            )

        output = await demo.postprocess_data(
            demo.fns[0], gr.update(value="NO_VALUE"), state=None
        )
        assert output[0]["value"] == "NO_VALUE"

    @pytest.mark.asyncio
    async def test_blocks_does_not_del_dict_keys_inplace(self):
        with gr.Blocks() as demo:
            im_list = [gr.Image() for i in range(2)]

            def change_visibility(value):
                return [gr.update(visible=value)] * 2

            checkbox = gr.Checkbox(value=True, label="Show image")
            checkbox.change(change_visibility, inputs=checkbox, outputs=im_list)

        output = await demo.postprocess_data(
            demo.fns[0], [gr.update(visible=False)] * 2, state=None
        )
        assert output == [
            {"visible": False, "__type__": "update"},
            {"visible": False, "__type__": "update"},
        ]

    @pytest.mark.asyncio
    async def test_blocks_returns_correct_output_dict_single_key(self):
        with gr.Blocks() as demo:
            num = gr.Number()
            num2 = gr.Number()
            update = gr.Button(value="update")

            def update_values(val):
                return {num2: gr.Number(value=42)}

            update.click(update_values, inputs=[num], outputs=[num2])

        output = await demo.postprocess_data(
            demo.fns[0], {num2: gr.Number(value=42)}, state=None
        )
        assert output[0]["value"] == 42

        output = await demo.postprocess_data(demo.fns[0], {num2: 23}, state=None)
        assert output[0] == 23

    @pytest.mark.asyncio
    async def test_blocks_matches_stale_returned_component_by_key(self):
        # If the app is hot-reloaded while a prediction is in flight, the
        # function may return components created by a previous version of
        # the app. They should be matched to the current output components
        # by key. See https://github.com/gradio-app/gradio/issues/8712
        with gr.Blocks():
            stale_num = gr.Number(key="num")
            unkeyed_num = gr.Number()

        with gr.Blocks() as demo:
            num = gr.Number(key="num")
            update = gr.Button(value="update")
            update.click(lambda: {num: 42}, inputs=[], outputs=[num])

        assert stale_num._id != num._id
        output = await demo.postprocess_data(demo.fns[0], {stale_num: 42}, state=None)
        assert output[0] == 42

        with pytest.raises(ValueError, match="not specified as output"):
            await demo.postprocess_data(demo.fns[0], {unkeyed_num: 42}, state=None)

    @pytest.mark.asyncio
    async def test_blocks_update_dict_without_postprocessing(self, media_data):
        def infer(x):
            return media_data.BASE64_IMAGE, gr.update(visible=True)

        with gr.Blocks() as demo:
            prompt = gr.Textbox()
            image = gr.Image()
            run_button = gr.Button()
            share_button = gr.Button("share", visible=False)
            run_button.click(infer, prompt, [image, share_button], postprocess=False)

        output = await demo.process_api(0, ["test"], state=None)
        assert output["data"][0] == media_data.BASE64_IMAGE
        assert output["data"][1] == {"__type__": "update", "visible": True}

    @pytest.mark.asyncio
    async def test_blocks_update_dict_does_not_postprocess_value_if_postprocessing_false(
        self, media_data
    ):
        def infer(x):
            return gr.Image(value=media_data.BASE64_IMAGE)

        with gr.Blocks() as demo:
            prompt = gr.Textbox()
            image = gr.Image()
            run_button = gr.Button()
            run_button.click(infer, [prompt], [image], postprocess=False)

        output = await demo.process_api(0, ["test"], state=None)
        assert output["data"][0] == {
            "__type__": "update",
            "value": media_data.BASE64_IMAGE,
        }

    @pytest.mark.asyncio
    async def test_blocks_update_interactive(
        self,
    ):
        def specific_update():
            return [
                gr.Image(interactive=True),
                gr.Textbox(interactive=True),
            ]

        def generic_update():
            return [gr.update(interactive=True), gr.update(interactive=True)]

        with gr.Blocks() as demo:
            run = gr.Button(value="Make interactive")
            image = gr.Image()
            textbox = gr.Text()
            run.click(specific_update, None, [image, textbox])
            run.click(generic_update, None, [image, textbox])

        for fn_index in range(2):
            output = await demo.process_api(fn_index, [], state=None)
            assert output["data"][0] == {
                "__type__": "update",
                "interactive": True,
            }
            assert output["data"][1] == {"__type__": "update", "interactive": True}

    @pytest.mark.asyncio
    async def test_error_raised_if_num_outputs_is_too_low(self):
        with gr.Blocks() as demo:
            textbox1 = gr.Textbox()
            textbox2 = gr.Textbox()
            button = gr.Button()
            button.click(lambda x: x, textbox1, [textbox1, textbox2])
        with pytest.raises(
            ValueError,
        ):
            await demo.postprocess_data(demo.fns[0], predictions=["test"], state=None)

    @pytest.mark.asyncio
    async def test_warning_raised_if_num_outputs_is_too_high(self):
        with gr.Blocks() as demo:
            textbox1 = gr.Textbox()
            textbox2 = gr.Textbox()
            button = gr.Button()
            button.click(lambda x: (x, x), textbox1, [textbox1, textbox2])
        with pytest.warns(
            UserWarning,
        ):
            await demo.postprocess_data(
                demo.fns[0], predictions=["test", "test2", "test3"], state=None
            )

    @pytest.mark.asyncio
    async def test_no_warning_if_func_has_no_outputs(self):
        """
        Ensures that if a function has no outputs, no warning is raised.
        """
        with gr.Blocks() as demo:
            button = gr.Button()

            def no_return():
                pass

            button.click(
                no_return,
                inputs=None,
                outputs=None,
            )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            await demo.postprocess_data(demo.fns[0], predictions=None, state=None)  # type: ignore

    @pytest.mark.asyncio
    async def test_error_raised_if_num_outputs_mismatch_with_function_name(self):
        def infer(x):
            return x

        with gr.Blocks() as demo:
            textbox1 = gr.Textbox()
            textbox2 = gr.Textbox()
            button = gr.Button()
            button.click(infer, textbox1, [textbox1, textbox2])
        with pytest.raises(
            ValueError,
        ):
            await demo.postprocess_data(demo.fns[0], predictions=["test"], state=None)

    @pytest.mark.asyncio
    async def test_error_raised_if_num_outputs_mismatch_single_output(self):
        with gr.Blocks() as demo:
            num1 = gr.Number()
            num2 = gr.Number()
            btn = gr.Button(value="1")
            btn.click(lambda a: a, num1, [num1, num2])
        with pytest.raises(
            ValueError,
        ):
            await demo.postprocess_data(demo.fns[0], predictions=[1], state=None)

    @pytest.mark.asyncio
    async def test_error_raised_if_num_outputs_mismatch_tuple_output(self):
        def infer(a, b):
            return a, b

        with gr.Blocks() as demo:
            num1 = gr.Number()
            num2 = gr.Number()
            num3 = gr.Number()
            btn = gr.Button(value="1")
            btn.click(infer, num1, [num1, num2, num3])
        with pytest.raises(
            ValueError,
        ):
            await demo.postprocess_data(demo.fns[0], predictions=[1, 2], state=None)

    @pytest.mark.asyncio
    async def test_helpful_error_when_output_is_mistyped(self):
        def process_images(n, t):
            return n, t

        with gr.Blocks() as demo:
            number = gr.Number(precision=0)
            textbox = gr.Textbox()
            btn = gr.Button()
            btn.click(process_images, [number, textbox], [number, textbox])

        with pytest.raises(ComponentProcessingError) as exc_info:
            await demo.postprocess_data(
                demo.fns[0], predictions=[{"foo": "bar"}, "a"], state=None
            )
        message = str(exc_info.value)
        assert "index 0" in message
        assert "number" in message
        assert "process_images" in message
        assert "{'foo': 'bar'}" in message
        assert isinstance(exc_info.value.__cause__, TypeError)

    @pytest.mark.asyncio
    async def test_helpful_error_when_input_is_mistyped(self):
        def process_images(n, s):
            return n, s

        with gr.Blocks() as demo:
            number = gr.Number()
            slider = gr.Slider()
            btn = gr.Button()
            btn.click(process_images, [number, slider], [number, slider])

        with pytest.raises(ComponentProcessingError) as exc_info:
            await demo.preprocess_data(
                demo.fns[0], inputs=[1, {"foo": "bar"}], state=None
            )
        message = str(exc_info.value)
        assert "index 1" in message
        assert "slider" in message
        assert "process_images" in message
        assert isinstance(exc_info.value.__cause__, TypeError)

    @pytest.mark.asyncio
    async def test_dataset_is_updated(self):
        def update(value):
            return value, gr.Dataset(samples=[["New A"], ["New B"]])

        with gr.Blocks() as demo:
            with gr.Row():
                textbox = gr.Textbox()
                dataset = gr.Dataset(
                    components=["text"], samples=[["Original"]], label="Saved Prompts"
                )
                dataset.click(
                    update,
                    inputs=[dataset],
                    outputs=[textbox, dataset],
                    api_name="predict",
                )
        app, _, _ = demo.launch(prevent_thread_lock=True)

        client = TestClient(app)

        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [0], "session_hash": "1", "fn_index": 0},
        )
        assert "Original" in session_1.json()["data"][0]
        session_2 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [0], "session_hash": "1", "fn_index": 0},
        )
        assert "New" in session_2.json()["data"][0]


class TestStateHolder:
    @pytest.mark.asyncio
    async def test_state_stored_up_to_capacity(self):
        with gr.Blocks() as demo:
            num = gr.Number()
            state = gr.State(value=0)

            def run(x, s):
                return s, s + 1

            num.submit(
                run,
                inputs=[num, state],
                outputs=[num, state],
                api_name="predict",
            )
        app, _, _ = demo.launch(prevent_thread_lock=True, state_session_capacity=2)
        client = TestClient(app)

        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "1", "fn_index": 0},
        )
        assert session_1.json()["data"][0] == 0
        session_2 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "2", "fn_index": 0},
        )
        assert session_2.json()["data"][0] == 0
        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "1", "fn_index": 0},
        )
        assert session_1.json()["data"][0] == 1
        session_2 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "2", "fn_index": 0},
        )
        assert session_2.json()["data"][0] == 1
        session_3 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "3", "fn_index": 0},
        )
        assert session_3.json()["data"][0] == 0
        session_2 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "2", "fn_index": 0},
        )
        assert session_2.json()["data"][0] == 2
        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [1, None], "session_hash": "1", "fn_index": 0},
        )
        assert (
            session_1.json()["data"][0] == 0
        )  # state was lost for session 1 when session 3 was added, since state_session_capacity=2

    @pytest.mark.asyncio
    async def test_updates_stored_up_to_capacity(self):
        with gr.Blocks() as demo:
            min = gr.Number()
            num = gr.Number()

            def run(min, num):
                return min, gr.Number(value=num, minimum=min)

            num.submit(
                run,
                inputs=[min, num],
                outputs=[min, num],
                api_name="predict",
            )
        app, _, _ = demo.launch(prevent_thread_lock=True, state_session_capacity=2)
        client = TestClient(app)

        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [5, 5], "session_hash": "1", "fn_index": 0},
        )
        assert session_1.json()["data"][0] == 5
        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [2, 2], "session_hash": "1", "fn_index": 0},
        )
        assert "error" in session_1.json()  # error because min is 5 and num is 2
        session_2 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [5, 5], "session_hash": "2", "fn_index": 0},
        )
        assert session_2.json()["data"][0] == 5
        session_3 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [5, 5], "session_hash": "3", "fn_index": 0},
        )
        assert session_3.json()["data"][0] == 5
        session_1 = client.post(
            f"{API_PREFIX}/api/predict/",
            json={"data": [2, 2], "session_hash": "1", "fn_index": 0},
        )
        assert (
            "error" not in session_1.json()
        )  # no error because sesssion 1 block config was lost when session 3 was added

    def test_state_holder_is_used_in_postprocess(self, connect):
        with gr.Blocks() as demo:
            dropdown = gr.Dropdown(label="list", choices=["Choice 1"], interactive=True)
            button = gr.Button("Get dropdown value")
            button2 = gr.Button("Convert dropdown to multiselect")
            button.click(
                lambda x: x, inputs=dropdown, outputs=dropdown, api_name="predict"
            )
            button2.click(
                lambda: gr.Dropdown(multiselect=True),
                outputs=dropdown,
                api_name="set_multiselect",
            )

        client: Client
        with connect(demo) as client:
            assert client.predict("Choice 1", api_name="/predict") == "Choice 1"
            client.predict(api_name="/set_multiselect")
            assert client.predict("Choice 1", api_name="/predict") == ["Choice 1"]


class TestCallFunction:
    @pytest.mark.asyncio
    async def test_call_function_with_keyword_inputs(self):
        def greet(first_name: str, *, last_name: str):
            return f"Hello, {first_name} {last_name}!"

        with gr.Blocks() as demo:
            first_name = gr.Textbox()
            last_name = gr.Textbox()
            output = gr.Textbox()
            gr.Button().click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                outputs=output,
            )

        assert demo.fns[0].inputs == [first_name, last_name]
        assert demo.fns[0].input_keyword_names == ["last_name"]
        result = await demo.call_function(0, ["Ada", "Lovelace"])
        assert result["prediction"] == "Hello, Ada Lovelace!"

    @pytest.mark.asyncio
    async def test_keyword_inputs_support_async_and_generator_functions(self):
        async def async_greet(*, name: str):
            return f"Hello, {name}!"

        def count(*, maximum: int):
            yield from range(maximum)

        with gr.Blocks() as demo:
            name = gr.Textbox()
            maximum = gr.Number()
            output = gr.Textbox()
            gr.Button().click(
                async_greet,
                inputs_kwargs={"name": name},
                outputs=output,
            )
            gr.Button().click(
                count,
                inputs_kwargs={"maximum": maximum},
                outputs=output,
            )

        result = await demo.call_function(0, ["Ada"])
        assert result["prediction"] == "Hello, Ada!"

        result = await demo.call_function(1, [2])
        assert result["prediction"] == 0
        result = await demo.call_function(1, [2], iterator=result["iterator"])
        assert result["prediction"] == 1

    @pytest.mark.asyncio
    async def test_keyword_inputs_support_positional_or_keyword_parameters(self):
        def greet(first_name: str, last_name: str):
            return f"{first_name} {last_name}"

        with gr.Blocks() as demo:
            first_name = gr.Textbox()
            last_name = gr.Textbox()
            output = gr.Textbox()
            gr.Button().click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                outputs=output,
            )

        result = await demo.call_function(0, ["Ada", "Lovelace"])
        assert result["prediction"] == "Ada Lovelace"

    @pytest.mark.asyncio
    async def test_keyword_inputs_preserve_special_argument_injection(self):
        default_progress = gr.Progress()

        def request_after_keyword(first, last, request: gr.Request):
            return f"{first} {last}: {request.headers['x-test']}"

        def event_after_keyword(first, last, event: SelectData):
            return f"{first} {last}: {event.value}"

        def request_between_inputs(first, request: gr.Request, last):
            return f"{first} {last}: {request.headers['x-test']}"

        def progress_after_keyword(first, last, progress=default_progress):
            return f"{first} {last}: {progress is not default_progress}"

        with gr.Blocks() as demo:
            first = gr.Textbox()
            last = gr.Textbox()
            output = gr.Textbox()
            for fn in (
                request_after_keyword,
                event_after_keyword,
                request_between_inputs,
                progress_after_keyword,
            ):
                gr.Button().click(
                    fn,
                    inputs=[first],
                    inputs_kwargs={"last": last},
                    outputs=output,
                )

        request = gr.Request(headers={"x-test": "injected request"})
        event_data = SelectData(
            target=first, data={"index": 0, "value": "injected event"}
        )
        request_after = await demo.call_function(
            0, ["Ada", "Lovelace"], requests=request
        )
        event_after = await demo.call_function(
            1, ["Ada", "Lovelace"], event_data=event_data
        )
        request_between = await demo.call_function(
            2, ["Ada", "Lovelace"], requests=request
        )
        progress_after = await demo.call_function(3, ["Ada", "Lovelace"])

        assert request_after["prediction"] == "Ada Lovelace: injected request"
        assert event_after["prediction"] == "Ada Lovelace: injected event"
        assert request_between["prediction"] == "Ada Lovelace: injected request"
        assert progress_after["prediction"] == "Ada Lovelace: True"

    @pytest.mark.asyncio
    async def test_keyword_positional_input_preserves_skipped_default(self):
        def greet(first, title="Mx.", last=""):
            return f"{title} {first} {last}"

        with gr.Blocks() as demo:
            first = gr.Textbox()
            last = gr.Textbox()
            output = gr.Textbox()
            gr.Button().click(
                greet,
                inputs=[first],
                inputs_kwargs={"last": last},
                outputs=output,
            )

        result = await demo.call_function(0, ["Ada", "Lovelace"])
        assert result["prediction"] == "Mx. Ada Lovelace"

    def test_keyword_input_names_are_preserved_in_api_info(self):
        def greet(first_name: str, title: str | None = None, *, last_name: str):
            return f"{title or ''} {first_name} {last_name}".strip()

        with gr.Blocks() as demo:
            first_name = gr.Textbox()
            last_name = gr.Textbox()
            output = gr.Textbox()
            gr.Button().click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                outputs=output,
            )

        parameter_names = [
            parameter["parameter_name"]
            for parameter in demo.get_api_info()["named_endpoints"]["/greet"][
                "parameters"
            ]
        ]
        assert parameter_names == ["first_name", "last_name"]

    def test_keyword_input_names_follow_variadic_positional_inputs_in_api_info(self):
        def variadic(*args, **kwargs):
            return args, kwargs

        with gr.Blocks() as demo:
            first = gr.Textbox(label="First")
            second = gr.Textbox(label="Second")
            third = gr.Textbox(label="Third")
            gr.Button().click(
                variadic,
                inputs=[first, second],
                inputs_kwargs={"third": third},
            )

        parameters = demo.get_api_info()["named_endpoints"]["/variadic"]["parameters"]
        assert [parameter["parameter_name"] for parameter in parameters] == [
            "param_0",
            "param_1",
            "third",
        ]
        assert [parameter["label"] for parameter in parameters] == [
            "First",
            "Second",
            "Third",
        ]

    @pytest.mark.asyncio
    async def test_validator_receives_the_same_keyword_inputs(self):
        received = {}

        def greet(first_name, *, last_name):
            return f"{first_name} {last_name}"

        def validate(first_name, *, last_name):
            received["first_name"] = first_name
            received["last_name"] = last_name
            return [gr.validate(True, ""), gr.validate(False, "bad last name")]

        with gr.Blocks() as demo:
            first_name = gr.Textbox()
            last_name = gr.Textbox()
            output = gr.Textbox()
            gr.Button().click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                outputs=output,
                validator=validate,
            )

        validator_fn = create_validator_fn(demo.fns[0])
        assert validator_fn.inputs == [first_name, last_name]
        result = await demo.call_function(validator_fn, ["Ada", "Lovelace"])
        assert received == {"first_name": "Ada", "last_name": "Lovelace"}

        is_valid, validation_data = process_validation_response(
            result["prediction"], demo.fns[0]
        )
        assert is_valid is False
        assert [data.get("parameter_name") for data in validation_data] == [
            "first_name",
            "last_name",
        ]

    def test_validation_parameter_names_follow_input_order(self):
        def fn(a, b, c):
            return a

        def validate(a, b, c):
            return None

        with gr.Blocks() as demo:
            t_a, t_b, t_c = gr.Textbox(), gr.Textbox(), gr.Textbox()
            gr.Button().click(
                fn,
                inputs=[t_a],
                inputs_kwargs={"c": t_c, "b": t_b},
                outputs=gr.Textbox(),
                validator=validate,
            )

        # The frontend paints validation result `i` onto `dep.inputs[i]`, so the names
        # must follow `fn.inputs` order rather than the signature order of `fn`.
        assert demo.fns[0].inputs == [t_a, t_c, t_b]
        _, validation_data = process_validation_response(
            [
                {"__type__": "validate", "is_valid": True, "message": ""},
                {"__type__": "validate", "is_valid": False, "message": "bad"},
                {"__type__": "validate", "is_valid": True, "message": ""},
            ],
            demo.fns[0],
        )
        assert [data.get("parameter_name") for data in validation_data] == [
            "a",
            "c",
            "b",
        ]

    @pytest.mark.asyncio
    async def test_validator_does_not_write_its_verdicts_into_the_inputs(self):
        def greet(state_val, text_val):
            return f"{state_val} {text_val}"

        def validate(state_val, text_val):
            assert state_val == "original"
            return [gr.validate(False, "bad state"), gr.validate(True, "")]

        with gr.Blocks() as demo:
            state = gr.State("original")
            textbox = gr.Textbox(value="initial")
            gr.Button().click(
                greet,
                inputs=[state, textbox],
                outputs=gr.Textbox(),
                validator=validate,
            )

        session = SessionState(demo)
        response = await demo.process_api(
            create_validator_fn(demo.fns[0]), inputs=[None, "hello"], state=session
        )

        assert session[state._id] == "original"
        assert session.config_values[textbox._id]["props"]["value"] == "hello"

        is_valid, validation_data = process_validation_response(
            response["data"], demo.fns[0]
        )
        assert is_valid is False
        assert validation_data == [
            {
                "__type__": "validate",
                "is_valid": False,
                "message": "bad state",
                "parameter_name": "state_val",
            },
            {
                "__type__": "validate",
                "is_valid": True,
                "message": "",
                "parameter_name": "text_val",
            },
        ]

    def test_validator_signature_mismatch_raises_at_definition_time(self):
        def greet(first_name, *, last_name):
            return f"{first_name} {last_name}"

        with gr.Blocks():
            first_name = gr.Textbox()
            last_name = gr.Textbox()
            button = gr.Button()

            with pytest.raises(ValueError, match="Unexpected keyword arguments"):
                button.click(
                    greet,
                    inputs=[first_name],
                    inputs_kwargs={"last_name": last_name},
                    validator=lambda first, second: None,
                )

            # A validator that takes the keyword name is accepted, whether the name
            # lands in a positional-or-keyword slot or a keyword-only one.
            button.click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                validator=lambda first_name, last_name: None,
            )
            button.click(
                greet,
                inputs=[first_name],
                inputs_kwargs={"last_name": last_name},
                validator=lambda *args, **kwargs: None,
            )

    def test_positional_inputs_skip_gradio_owned_parameters_consistently(self):
        progress_default = gr.Progress()

        def with_progress(a, progress=progress_default, b=""):
            return a, b

        with gr.Blocks() as demo:
            x, w, z = gr.Textbox(), gr.Textbox(), gr.Textbox()
            button = gr.Button()
            button.click(with_progress, inputs=[x, w], outputs=gr.Textbox())

            # The definition-time check knows Gradio injects `progress` itself, so it
            # sees `w` filling `b` and catches the clash with `inputs_kwargs={"b": z}`
            # here rather than on the first click.
            with pytest.raises(ValueError, match="both `inputs` and `inputs_kwargs`"):
                button.click(with_progress, inputs=[x, w], inputs_kwargs={"b": z})

        # The API metadata uses that same accounting: `w` is `b`, not `progress`.
        parameters = demo.get_api_info()["named_endpoints"]["/with_progress"][
            "parameters"
        ]
        assert [p["parameter_name"] for p in parameters] == ["a", "b"]

    def test_gradio_owned_parameters_cannot_be_passed_as_keyword_inputs(self):
        def needs_request(a, request: gr.Request):
            return a

        def needs_progress(a, progress=gr.Progress()):
            return a

        with gr.Blocks():
            x, z = gr.Textbox(), gr.Textbox()
            button = gr.Button()
            for fn in (needs_request, needs_progress):
                with pytest.raises(ValueError, match="Gradio fills in itself"):
                    button.click(
                        fn,
                        inputs=[x],
                        inputs_kwargs={
                            "request" if fn is needs_request else "progress": z
                        },
                    )

    @pytest.mark.asyncio
    async def test_component_props_follow_keyword_inputs_to_their_parameter(self):
        def show(tb: gr.Textbox, b: str):
            return f"{type(tb).__name__}:{getattr(tb, 'label', None)}|{type(b).__name__}:{b}"

        # The keys are deliberately in the opposite order to the signature.
        with gr.Blocks() as demo:
            t1 = gr.Textbox(value="x", label="First")
            t2 = gr.Textbox(value="y", label="Second")
            gr.Button().click(
                show, None, gr.Textbox(), inputs_kwargs={"b": t2, "tb": t1}
            )

        with gr.Blocks() as positional_demo:
            u1 = gr.Textbox(value="x", label="First")
            u2 = gr.Textbox(value="y", label="Second")
            gr.Button().click(show, [u1, u2], gr.Textbox())

        # `component_prop_inputs` indexes `fn.inputs`, which is how both the frontend
        # and `preprocess_data()` read it, so it must point at `t1` (the `tb` argument)
        # even though `tb` is the first parameter and `t1` is the second input.
        assert demo.fns[0].inputs == [t2, t1]
        assert demo.fns[0].component_prop_inputs == [1]
        assert positional_demo.fns[0].component_prop_inputs == [0]

        def payload(block_fn):
            return [
                {"label": component.label, "value": component.value}
                if index in block_fn.component_prop_inputs
                else component.value
                for index, component in enumerate(block_fn.inputs)
            ]

        expected = "SimpleNamespace:First|str:y"
        for demo_to_call in (demo, positional_demo):
            block_fn = demo_to_call.fns[0]
            result = await demo_to_call.process_api(
                block_fn, payload(block_fn), state=None, explicit_call=True
            )
            assert result["data"][0] == expected

    def test_component_props_account_for_gradio_injected_parameters(self):
        def with_request(request: gr.Request, tb: gr.Textbox):
            return tb

        with gr.Blocks() as demo:
            textbox = gr.Textbox()
            gr.Button().click(with_request, [textbox], gr.Textbox())

        # `request` is injected by Gradio, so the single input is `tb` at index 0 of
        # `fn.inputs`, not index 1 of the signature.
        assert demo.fns[0].component_prop_inputs == [0]

    def test_keyword_only_component_parameters_receive_plain_values(self):
        def keyword_only(a, *, tb: gr.Textbox):
            return tb

        with gr.Blocks() as demo:
            first = gr.Textbox()
            second = gr.Textbox()
            gr.Button().click(
                keyword_only,
                inputs=[first],
                inputs_kwargs={"tb": second},
                outputs=gr.Textbox(),
            )

        # Documented limitation: `special_args()` does not look past `*`, so a
        # keyword-only parameter gets the value rather than the component.
        assert demo.fns[0].component_prop_inputs == []

    def test_dict_passed_as_inputs_points_at_inputs_kwargs(self):
        with gr.Blocks():
            tb = gr.Textbox()
            with pytest.raises(ValueError, match="use `inputs_kwargs` instead"):
                gr.Button().click(
                    lambda last_name: last_name,
                    inputs={"last_name": tb},  # type: ignore[arg-type]
                )
            # gr.on() infers its triggers from `inputs` before set_event_trigger runs,
            # so it needs the same guard.
            with pytest.raises(ValueError, match="use `inputs_kwargs` instead"):
                gr.on(
                    fn=lambda last_name: last_name,
                    inputs={"last_name": tb},  # type: ignore[arg-type]
                )

    def test_invalid_keyword_input_configurations_raise_at_definition_time(self):
        def named(first, second):
            return first, second

        def positional_only(first, second, /):
            return first, second

        with gr.Blocks():
            first = gr.Textbox()
            second = gr.Textbox()
            button = gr.Button()

            with pytest.raises(ValueError, match="both `inputs` and `inputs_kwargs`"):
                button.click(
                    named,
                    inputs=[first, second],
                    inputs_kwargs={"second": second},
                )

            with pytest.raises(ValueError, match="Positional-only arguments"):
                button.click(
                    positional_only,
                    inputs=[first],
                    inputs_kwargs={"second": second},
                )

            with pytest.raises(ValueError, match="must be Gradio components"):
                button.click(
                    named,
                    inputs=[first],
                    inputs_kwargs={"second": "not a component"},  # type: ignore[dict-item]
                )

            with pytest.raises(ValueError, match="Unexpected keyword arguments"):
                button.click(
                    named,
                    inputs=[first],
                    inputs_kwargs={"unknown": second},
                )

    @pytest.mark.asyncio
    async def test_call_regular_function(self):
        with gr.Blocks() as demo:
            text = gr.Textbox()
            btn = gr.Button()
            btn.click(
                lambda x: f"Hello, {x}",
                inputs=text,
                outputs=text,
            )

        output = await demo.call_function(0, ["World"])
        assert output["prediction"] == "Hello, World"
        output = demo("World")
        assert output == "Hello, World"

        output = await demo.call_function(0, ["Abubakar"])
        assert output["prediction"] == "Hello, Abubakar"

    @pytest.mark.asyncio
    async def test_call_multiple_functions(self):
        with gr.Blocks() as demo:
            text = gr.Textbox()
            text2 = gr.Textbox()
            btn = gr.Button()
            btn.click(
                lambda x: f"Hello, {x}",
                inputs=text,
                outputs=text,
            )
            text.change(
                lambda x: f"Hi, {x}",
                inputs=text,
                outputs=text2,
            )

        output = await demo.call_function(0, ["World"])
        assert output["prediction"] == "Hello, World"
        output = demo("World")
        assert output == "Hello, World"

        output = await demo.call_function(1, ["World"])
        assert output["prediction"] == "Hi, World"
        output = demo("World", fn_index=1)  # fn_index must be a keyword argument
        assert output == "Hi, World"

    @pytest.mark.asyncio
    async def test_call_decorated_functions(self):
        with gr.Blocks() as demo:
            name = gr.Textbox(value="Abubakar")
            output = gr.Textbox(label="Output Box")

            @name.submit(inputs=name, outputs=output)
            @demo.load(inputs=name, outputs=output)
            def test(x):
                return "Hello " + x

        output = await demo.call_function(0, ["Adam"])
        assert output["prediction"] == "Hello Adam"
        output = await demo.call_function(1, ["Adam"])
        assert output["prediction"] == "Hello Adam"

    @pytest.mark.asyncio
    async def test_call_generator(self):
        def generator(x):
            yield from range(x)

        with gr.Blocks() as demo:
            inp = gr.Number()
            out = gr.Number()
            btn = gr.Button()
            btn.click(
                generator,
                inputs=inp,
                outputs=out,
            )

        demo.queue()
        assert demo.config["enable_queue"]

        output = await demo.call_function(0, [3])
        assert output["prediction"] == 0
        output = await demo.call_function(0, [3], iterator=output["iterator"])
        assert output["prediction"] == 1
        output = await demo.call_function(0, [3], iterator=output["iterator"])
        assert output["prediction"] == 2
        output = await demo.call_function(0, [3], iterator=output["iterator"])
        assert output["prediction"] == gr.components._Keywords.FINISHED_ITERATING
        assert output["iterator"] is None
        output = await demo.call_function(0, [3], iterator=output["iterator"])
        assert output["prediction"] == 0

    @pytest.mark.asyncio
    async def test_call_both_generator_and_function(self):
        def generator(x):
            for i in range(x):
                yield i, x

        with gr.Blocks() as demo:
            inp = gr.Number()
            out1 = gr.Number()
            out2 = gr.Number()
            btn = gr.Button()
            inp.change(lambda x: x + x, inp, out1)
            btn.click(
                generator,
                inputs=inp,
                outputs=[out1, out2],
            )

        demo.queue()

        output = await demo.call_function(0, [2])
        assert output["prediction"] == 4
        output = await demo.call_function(0, [-1])
        assert output["prediction"] == -2

        output = await demo.call_function(1, [3])
        assert output["prediction"] == (0, 3)
        output = await demo.call_function(1, [3], iterator=output["iterator"])
        assert output["prediction"] == (1, 3)
        output = await demo.call_function(1, [3], iterator=output["iterator"])
        assert output["prediction"] == (2, 3)
        output = await demo.call_function(1, [3], iterator=output["iterator"])
        assert output["prediction"] == (gr.components._Keywords.FINISHED_ITERATING,) * 2
        assert output["iterator"] is None
        output = await demo.call_function(1, [3], iterator=output["iterator"])
        assert output["prediction"] == (0, 3)


class TestBatchProcessing:
    @pytest.mark.asyncio
    async def test_call_regular_function(self):
        def batch_fn(x):
            results = []
            for word in x:
                results.append(f"Hello {word}")
            return (results,)

        with gr.Blocks() as demo:
            text = gr.Textbox()
            btn = gr.Button()
            btn.click(batch_fn, inputs=text, outputs=text, batch=True)

        output = await demo.call_function(0, [["Adam", "Yahya"]])
        assert output["prediction"][0] == ["Hello Adam", "Hello Yahya"]
        output = demo("Abubakar")
        assert output == "Hello Abubakar"

    @pytest.mark.asyncio
    async def test_functions_multiple_parameters(self):
        def regular_fn(word1, word2):
            return len(word1) > len(word2)

        def batch_fn(words, lengths):
            comparisons = []
            trim_words = []
            for word, length in zip(words, lengths, strict=False):
                trim_words.append(word[:length])
                comparisons.append(len(word) > length)
            return trim_words, comparisons

        with gr.Blocks() as demo:
            text1 = gr.Textbox()
            text2 = gr.Textbox()
            leng = gr.Number(precision=0)
            bigger = gr.Checkbox()
            btn1 = gr.Button("Check")
            btn2 = gr.Button("Trim")
            btn1.click(regular_fn, inputs=[text1, text2], outputs=bigger)
            btn2.click(
                batch_fn,
                inputs=[text1, leng],
                outputs=[text1, bigger],
                batch=True,
            )

        output = await demo.call_function(0, ["Adam", "Yahya"])
        assert output["prediction"] is False
        output = demo("Abubakar", "Abid")
        assert output

        output = await demo.call_function(1, [["Adam", "Mary"], [3, 5]])
        assert output["prediction"] == (
            ["Ada", "Mary"],
            [True, False],
        )
        output = demo("Abubakar", 3, fn_index=1)
        assert output == ["Abu", True]

    @pytest.mark.asyncio
    async def test_invalid_batch_generator(self):
        with pytest.raises(ValueError):

            def batch_fn(x):
                results = []
                for word in x:
                    results.append(f"Hello {word}")
                    yield (results,)

            with gr.Blocks() as demo:
                text = gr.Textbox()
                btn = gr.Button()
                btn.click(batch_fn, inputs=text, outputs=text, batch=True)

            await demo.process_api(0, [["Adam", "Yahya"]], state=None)

    @pytest.mark.asyncio
    async def test_exceeds_max_batch_size(self):
        with pytest.raises(ValueError):

            def batch_fn(x):
                results = []
                for word in x:
                    results.append(f"Hello {word}")
                return (results,)

            with gr.Blocks() as demo:
                text = gr.Textbox()
                btn = gr.Button()
                btn.click(
                    batch_fn, inputs=text, outputs=text, batch=True, max_batch_size=2
                )

            await demo.process_api(0, [["A", "B", "C"]], state=None)

    @pytest.mark.asyncio
    async def test_unequal_batch_sizes(self):
        with pytest.raises(ValueError):

            def batch_fn(x, y):
                results = []
                for word1, word2 in zip(x, y, strict=False):
                    results.append(f"Hello {word1}{word2}")
                return (results,)

            with gr.Blocks() as demo:
                t1 = gr.Textbox()
                t2 = gr.Textbox()
                btn = gr.Button()
                btn.click(batch_fn, inputs=[t1, t2], outputs=t1, batch=True)

            await demo.process_api(0, [["A", "B", "C"], ["D", "E"]], state=None)


class TestUpdate:
    @pytest.mark.asyncio
    async def test_accordion_update(self):
        with gr.Blocks() as demo:
            with gr.Accordion(label="Open for greeting", open=False) as accordion:
                gr.Textbox("Hello!")
            open_btn = gr.Button("Open Accordion")
            close_btn = gr.Button("Close Accordion")
            open_btn.click(
                lambda: gr.Accordion(open=True, label="Open Accordion"),
                inputs=None,
                outputs=[accordion],
            )
            close_btn.click(
                lambda: gr.Accordion(open=False, label="Closed Accordion"),
                inputs=None,
                outputs=[accordion],
            )
        result = await demo.process_api(
            block_fn=0, inputs=[None], request=None, state=None
        )
        assert result["data"][0] == {
            "open": True,
            "label": "Open Accordion",
            "__type__": "update",
        }
        result = await demo.process_api(
            block_fn=1, inputs=[None], request=None, state=None
        )
        assert result["data"][0] == {
            "open": False,
            "label": "Closed Accordion",
            "__type__": "update",
        }


@pytest.mark.asyncio
async def test_root_path():
    image_file = pathlib.Path(__file__).parent / "test_files" / "bus.png"
    demo = gr.Interface(lambda x: image_file, "textbox", "image")
    result = await demo.process_api(block_fn=0, inputs=[""], request=None, state=None)
    result_url = result["data"][0]["url"]
    assert result_url.startswith(f"{API_PREFIX}/file=")
    assert result_url.endswith("bus.png")

    result = await demo.process_api(
        block_fn=0, inputs=[""], request=None, state=None, root_path="abidlabs.hf.space"
    )
    result_url = result["data"][0]["url"]
    assert result_url.startswith(f"abidlabs.hf.space{API_PREFIX}/file=")
    assert result_url.endswith("bus.png")


class TestRender:
    def test_duplicate_error(self):
        with pytest.raises(DuplicateBlockError):
            t = gr.Textbox()
            with gr.Blocks():
                t.render()
                gr.Number()
                t.render()

        with pytest.raises(DuplicateBlockError):
            with gr.Blocks():
                t = gr.Textbox()
                t.render()

        with pytest.raises(DuplicateBlockError):
            io = gr.Interface(lambda x: x, gr.Textbox(), gr.Textbox())
            with gr.Blocks():
                io.render()
                io.render()

        with pytest.raises(DuplicateBlockError):
            t = gr.Textbox()
            io = gr.Interface(lambda x: x, t, gr.Textbox())
            with gr.Blocks():
                io.render()
                t.render()

    def test_no_error(self):
        t = gr.Textbox()
        t2 = gr.Textbox()
        with gr.Blocks():
            t.render()
            t3 = t2.render()
        assert t2 == t3

        t = gr.Textbox()
        io = gr.Interface(lambda x: x, t, gr.Textbox())
        with gr.Blocks():
            io.render()
            gr.Textbox()

        io = gr.Interface(lambda x: x, gr.Textbox(), gr.Textbox())
        io2 = gr.Interface(lambda x: x, gr.Textbox(), gr.Textbox())
        with gr.Blocks():
            io.render()
            io3 = io2.render()
        assert io2 == io3

    def test_is_rendered(self):
        t = gr.Textbox()
        with gr.Blocks():
            pass
        assert not t.is_rendered

        t = gr.Textbox()
        with gr.Blocks():
            t.render()
        assert t.is_rendered

        t = gr.Textbox()
        with gr.Blocks():
            t.render()
            t.unrender()
        assert not t.is_rendered

        with gr.Blocks():
            t = gr.Textbox()
        assert t.is_rendered

        with gr.Blocks():
            t = gr.Textbox()
        with gr.Blocks():
            pass
        assert t.is_rendered

        t = gr.Textbox()
        gr.Interface(lambda x: x, "textbox", t)
        assert t.is_rendered

    def test_no_error_if_state_rendered_multiple_times(self):
        state = gr.State("")
        gr.TabbedInterface(
            [
                gr.Interface(
                    lambda _, x: (x, "I don't know"),
                    inputs=[state, gr.Textbox()],
                    outputs=[state, gr.Textbox()],
                ),
                gr.Interface(
                    lambda s: (s, f"User question: {s}"),
                    inputs=[state],
                    outputs=[state, gr.Textbox(interactive=False)],
                ),
            ],
            ["Ask question", "Show question"],
        )

    def test_unrender_in_different_blocks_context(self):
        def count_key_value(obj, key, value):
            """
            Recursively count how many times `obj[key] == value` appears in a nested structure.
            """
            count = 0
            if isinstance(obj, dict):
                if obj.get(key) == value:
                    count += 1
                for v in obj.values():
                    count += count_key_value(v, key, value)
            elif isinstance(obj, list):
                for item in obj:
                    count += count_key_value(item, key, value)
            return count

        with gr.Blocks() as demo:
            with gr.Row() as row1:
                textbox = gr.Textbox()
                assert textbox.parent == row1
            with gr.Row() as row2:  # noqa: F841
                textbox.unrender()
                assert textbox.parent is None
            with gr.Row() as row3:
                textbox.render()
                assert textbox.parent == row3

        # The textbox should be rendered only once
        config = demo.get_config_file()
        assert config and "layout" in config
        assert count_key_value(config["layout"], "id", textbox._id) == 1


class TestCancel:
    @pytest.mark.asyncio
    async def test_cancel_function(self, capsys):
        async def long_job():
            await asyncio.sleep(10)
            print("HELLO FROM LONG JOB")

        with gr.Blocks():
            button = gr.Button(value="Start")
            click = button.click(long_job, None, None)
            cancel = gr.Button(value="Cancel")
            cancel.click(None, None, None, cancels=[click])

        task = asyncio.create_task(long_job())
        task.set_name("foo_0<gradio-sep>event")
        # If cancel_fun didn't cancel long_job the message would be printed to the console
        # The test would also take 10 seconds
        await asyncio.gather(task, cancel_tasks({"foo_0"}), return_exceptions=True)
        captured = capsys.readouterr()
        assert "HELLO FROM LONG JOB" not in captured.out

    @pytest.mark.asyncio
    async def test_cancel_function_with_multiple_blocks(self, capsys):
        async def long_job():
            await asyncio.sleep(10)
            print("HELLO FROM LONG JOB")

        with gr.Blocks() as demo1:
            textbox = gr.Textbox()
            button1 = gr.Button(value="Start")
            button1.click(lambda x: x, textbox, textbox)
        with gr.Blocks() as demo2:
            button2 = gr.Button(value="Start")
            click = button2.click(long_job, None, None)
            cancel = gr.Button(value="Cancel")
            cancel.click(None, None, None, cancels=[click])

        with gr.Blocks():
            with gr.Tab("Demo 1"):
                demo1.render()
            with gr.Tab("Demo 2"):
                demo2.render()

        task = asyncio.create_task(long_job())
        task.set_name("foo_1<gradio-sep>event")
        await asyncio.gather(task, cancel_tasks({"foo_1"}), return_exceptions=True)
        captured = capsys.readouterr()
        assert "HELLO FROM LONG JOB" not in captured.out

    def test_raise_exception_if_cancelling_an_event_thats_not_queued(self):
        def iteration(a):
            yield a

        msg = "Queue needs to be enabled!"

        with pytest.raises(ValueError, match=msg):
            with gr.Blocks() as demo:
                button = gr.Button(value="Predict")
                click = button.click(None, None, None)
                cancel = gr.Button(value="Cancel")
                cancel.click(None, None, None, cancels=[click], queue=False)
            demo.launch(prevent_thread_lock=True)

        with pytest.raises(ValueError, match=msg):
            with gr.Blocks() as demo:
                button = gr.Button(value="Predict")
                click = button.click(None, None, None, queue=False)
                cancel = gr.Button(value="Cancel")
                cancel.click(None, None, None, cancels=[click])
            demo.queue().launch(prevent_thread_lock=True)

    def test_cancel_closes_generator(self):
        """The /cancel endpoint must call close() on server-side generators."""
        from gradio.routes import App
        from gradio.utils import SyncToAsyncIterator

        closed = []

        def gen():
            try:
                while True:
                    yield "running"
            finally:
                closed.append(True)

        with gr.Blocks() as demo:
            out = gr.Textbox()
            btn = gr.Button()
            btn.click(gen, None, out, api_name="predict")

        app = App.create_app(demo)

        event_id = "test_event"
        g = gen()
        next(g)  # advance so GeneratorExit/finally will fire on close
        iterator = SyncToAsyncIterator(g, limiter=None)
        app.iterators[event_id] = iterator

        client = TestClient(app)
        resp = client.post(
            f"{API_PREFIX}/cancel",
            json={
                "session_hash": "test",
                "fn_index": 0,
                "event_id": event_id,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["success"]
        assert closed, "Generator was not closed by /cancel endpoint"
        assert event_id not in app.iterators
        assert event_id in app.iterators_to_reset


def streaming_audio_demo():
    """A Blocks whose button streams two audio chunks into a streaming Audio."""
    chunk = (
        pathlib.Path(__file__).parent / "test_files" / "audio_sample.wav"
    ).read_bytes()

    def stream():
        yield chunk
        yield chunk

    with gr.Blocks() as demo:
        audio = gr.Audio(streaming=True)
        gr.Button().click(stream, None, audio)

    return demo, next(iter(demo.fns.values())), audio


async def drive_streaming_run(demo, block_fn, session_hash, event_id):
    """Run a generator to completion the way the queue does, one call per chunk.

    Returns the playlist URL from the first chunk.
    """
    iterator, url = None, None
    for _ in range(10):
        output = await demo.process_api(
            block_fn=block_fn,
            inputs=[],
            state=None,
            iterator=iterator,
            session_hash=session_hash,
            event_id=event_id,
        )
        iterator = output["iterator"]
        if url is None:
            url = output["data"][0]["url"]
        if not output["is_generating"]:
            # The final chunk carries the whole value again, so its URL has to
            # still be the first chunk's. A key that changed mid-run would have
            # opened a second stream under a second URL. The chunks in between
            # carry a diff, so there is nothing to compare there.
            final = output["data"][0]
            assert isinstance(final, dict) and final.get("url") == url, (
                "the run key changed mid-run"
            )
            return url
    raise AssertionError("the generator never stopped generating")


class TestHandleStreamingOutputs:
    @pytest.mark.asyncio
    async def test_final_chunk_with_no_open_stream_leaves_nothing_behind(self):
        # The session's streams may be gone by the time the final chunk lands —
        # a disconnect drops them — and a generator that sends only prop updates
        # never opens one at all. Neither should cost the caller their output.
        with gr.Blocks() as demo:
            box = gr.Textbox()
            audio = gr.Audio(streaming=True, autoplay=True)
            box.submit(lambda x: x, box, audio)

        block_fn = next(iter(demo.fns.values()))
        data = await demo.handle_streaming_outputs(
            block_fn, [b"final"], session_hash="s", run="run-1", final=True
        )

        assert data == [b"final"]
        # and the run leaves nothing behind, since nothing can fetch it
        assert "s" not in demo.pending_streams

    @pytest.mark.asyncio
    async def test_sequential_runs_get_distinct_run_keys(self):
        # A later run used to land on the address a finished run had just freed
        # and inherit the stream that run had already ended.
        # See https://github.com/gradio-app/gradio/issues/13809
        def stream():
            yield None
            yield None

        with gr.Blocks() as demo:
            audio = gr.Audio(streaming=True)
            gr.Button().click(stream, None, audio)

        block_fn = next(iter(demo.fns.values()))
        urls = [
            await drive_streaming_run(demo, block_fn, "s", f"event-{i}")
            for i in range(100)
        ]

        assert len(set(urls)) == 100

    def test_run_keys_are_released_with_their_iterator(self):
        # Holding the keys strongly would also give every run its own key, by
        # keeping every iterator alive, which is a leak rather than a fix.
        from gradio.utils import SyncToAsyncIterator

        demo = gr.Blocks()
        for _ in range(100):
            iterator = SyncToAsyncIterator(iter([1]), None)
            demo._stream_run_key(iterator)
            del iterator

        gc.collect()
        assert len(demo._stream_run_ids) == 0

    @pytest.mark.requires_ffmpeg
    @pytest.mark.asyncio
    async def test_each_run_gets_its_own_stream(self):
        demo, block_fn, audio = streaming_audio_demo()

        first = await drive_streaming_run(demo, block_fn, "s", "event-1")
        second = await drive_streaming_run(demo, block_fn, "s", "event-2")

        streams = demo.pending_streams["s"]
        assert first != second
        assert {first, second} == {
            f"{API_PREFIX}/stream/s/{key}/{audio._id}/playlist.m3u8" for key in streams
        }
        # The same input encodes to the same bytes, so equal and non-empty
        # totals mean neither run appended to the other's stream. Segment
        # counts would not do: how many a run has depends on when the encoder
        # emitted its frames.
        totals = [
            sum(len(segment["data"]) for segment in streams[key][audio._id].segments)
            for key in streams
        ]
        assert totals[0] == totals[1] > 0

    @pytest.mark.requires_ffmpeg
    @pytest.mark.asyncio
    async def test_a_first_call_that_fails_ends_the_streams_it_opened(self):
        # `call_process_api` and the queue find a run through
        # `app.iterators[event_id]`, which is assigned only after `process_api`
        # returns, so on a first call neither can end its streams.
        from pydub.exceptions import CouldntDecodeError

        chunk = (
            pathlib.Path(__file__).parent / "test_files" / "audio_sample.wav"
        ).read_bytes()

        def stream():
            yield chunk, b"not audio"

        with gr.Blocks() as demo:
            first, second = gr.Audio(streaming=True), gr.Audio(streaming=True)
            gr.Button().click(stream, None, [first, second])
        block_fn = next(iter(demo.fns.values()))
        registered_before = set(_stream_encoders)

        with pytest.raises(CouldntDecodeError):
            await demo.process_api(
                block_fn=block_fn,
                inputs=[],
                state=None,
                iterator=None,
                session_hash="s",
                event_id="event-1",
            )

        (streams,) = demo.pending_streams["s"].values()
        assert streams[first._id].ended
        assert set(_stream_encoders) <= registered_before

    @pytest.mark.requires_ffmpeg
    @pytest.mark.asyncio
    async def test_runs_are_keyed_by_iterator_not_event_id(self):
        # An event id is not a run id. Cancelling an event drops
        # `app.iterators[event_id]`, so the next call for that event id starts
        # the generator over, and keying the run on the event id would hand the
        # restart the streams the first run had already ended. This drives
        # `process_api` directly, so it pins the keying, not the cancel path.
        demo, block_fn, audio = streaming_audio_demo()

        first = await drive_streaming_run(demo, block_fn, "s", "event-1")
        second = await drive_streaming_run(demo, block_fn, "s", "event-1")

        streams = demo.pending_streams["s"]
        assert first != second
        totals = [
            sum(len(segment["data"]) for segment in streams[key][audio._id].segments)
            for key in streams
        ]
        assert totals[0] == totals[1] > 0


class TestGetAPIInfo:
    def test_many_endpoints(self):
        with gr.Blocks() as demo:
            t1 = gr.Textbox()
            t2 = gr.Textbox()
            t3 = gr.Textbox()
            t4 = gr.Textbox()
            t5 = gr.Textbox()
            t1.change(lambda x: x, t1, t2, api_name="change1")
            t2.change(lambda x: x, t2, t3, api_name="change2")
            t3.change(lambda x: x, t3, t4, api_visibility="private")
            t4.change(lambda x: x, t4, t5, api_visibility="private")

        api_info = demo.get_api_info()
        assert api_info
        assert len(api_info["named_endpoints"]) == 2
        assert len(api_info["unnamed_endpoints"]) == 0

    def test_no_endpoints(self):
        with gr.Blocks() as demo:
            t1 = gr.Textbox()
            t2 = gr.Textbox()
            t1.change(lambda x: x, t1, t2, api_visibility="private")

        api_info = demo.get_api_info()
        assert api_info
        assert len(api_info["named_endpoints"]) == 0
        assert len(api_info["unnamed_endpoints"]) == 0

    def test_no_instructions_outside_spaces(self, monkeypatch):
        monkeypatch.delenv("SYSTEM", raising=False)
        with gr.Blocks() as demo:
            gr.Textbox().change(lambda x: x, None, None)

        assert "instructions" not in demo.get_api_info()

    @pytest.mark.parametrize("zero_gpu", [False, True])
    def test_instructions_on_spaces(self, monkeypatch, zero_gpu):
        monkeypatch.setenv("SYSTEM", "spaces")
        monkeypatch.setenv("SPACE_ID", "owner/space")
        monkeypatch.setenv("SPACES_ZERO_GPU", "true" if zero_gpu else "false")
        with gr.Blocks() as demo:
            gr.Textbox().change(lambda x: x, None, None)

        instructions = demo.get_api_info()["instructions"]
        assert '"X-HF-Authorization: Bearer $HF_TOKEN"' in instructions
        assert "https://huggingface.co/spaces/owner/space/agents.md" in instructions
        assert ("ZeroGPU" in instructions) == zero_gpu
        assert "oauth_token" not in instructions

    def test_instructions_mention_oauth_token_body_field(self, monkeypatch):
        monkeypatch.setenv("SYSTEM", "spaces")
        monkeypatch.setenv("SPACE_ID", "owner/space")

        def greet(name: str, token: gr.OAuthToken) -> str:
            return name

        with gr.Blocks() as demo:
            text = gr.Textbox()
            text.change(greet, text, text, api_name="greet")

        api_info = demo.get_api_info()
        assert api_info["named_endpoints"]["/greet"]["oauth_token"] == "required"
        assert '"oauth_token" in the JSON request body' in api_info["instructions"]


class TestAddRequests:
    def test_no_type_hints(self):
        def moo(a, b):
            return a + b

        inputs = [1, 2]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs

        boo = partial(moo, a=1)
        inputs = [2]
        inputs_ = helpers.special_args(boo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs

    def test_no_type_hints_with_request(self):
        def moo(a: str, b: int):
            return a + str(b)

        inputs = ["abc", 2]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs

        boo = partial(moo, a="def")
        inputs = [2]
        inputs_ = helpers.special_args(boo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs

    def test_type_hints_with_request(self):
        def moo2(a: str, b: gr.Request):
            return a

        inputs = ["abc"]
        request = gr.Request()
        inputs_ = helpers.special_args(moo2, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs + [request]

        def moo(a: gr.Request, b, c: int):
            return c

        inputs = ["abc", 5]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == [request] + inputs

    def test_type_hints_with_multiple_requests(self):
        def moo2(a: str, b: gr.Request, c: gr.Request):
            return a

        inputs = ["abc"]
        request = gr.Request()
        inputs_ = helpers.special_args(moo2, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs + [request, request]

        def moo(a: gr.Request, b, c: int, d: gr.Request):
            return c

        inputs = ["abc", 5]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == [request] + inputs + [request]

    def test_default_args(self):
        def moo(a, b, c=42):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs + [42]

        inputs = [1, 2, 24]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs

    def test_default_args_with_progress(self):
        pr = gr.Progress()

        def moo2(a, b, c=42, pr=pr):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_, progress_index, *_ = helpers.special_args(
            moo2, copy.deepcopy(inputs), request
        )
        assert inputs_ == inputs + [42, pr]
        assert progress_index == 3

        inputs = [1, 2, 24]
        request = gr.Request()
        inputs_, progress_index, *_ = helpers.special_args(
            moo2, copy.deepcopy(inputs), request
        )
        assert inputs_ == inputs + [pr]
        assert progress_index == 3

        def moo(a, b, pr=pr, c=42):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_, progress_index, *_ = helpers.special_args(
            moo, copy.deepcopy(inputs), request
        )
        assert inputs_ == inputs + [pr, 42]
        assert progress_index == 2

    def test_default_args_with_request(self):
        pr = gr.Progress()

        def moo2(a, b, req: gr.Request, c=42):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_ = helpers.special_args(moo2, copy.deepcopy(inputs), request)[0]
        assert inputs_ == inputs + [request, 42]

        def moo(a, b, req: gr.Request, c=42, pr=pr):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_, progress_index, *_ = helpers.special_args(
            moo, copy.deepcopy(inputs), request
        )
        assert inputs_ == inputs + [request, 42, pr]
        assert progress_index == 4

    def test_default_args_with_event_data(self):
        pr = gr.Progress()
        target = gr.Textbox()

        def moo(a, b, ed: SelectData, c=42):
            return a + b + c

        event_data = SelectData(target=target, data={"index": 24, "value": "foo"})
        inputs = [1, 2]
        request = gr.Request()
        inputs_ = helpers.special_args(moo, copy.deepcopy(inputs), request, event_data)[
            0
        ]
        assert len(inputs_) == 4
        new_event_data = inputs_[2]
        assert inputs_ == inputs + [new_event_data, 42]
        assert isinstance(new_event_data, SelectData)
        assert new_event_data.target == target
        assert new_event_data.index == 24
        assert new_event_data.value == "foo"

        def moo2(a, b, ed: SelectData, c=42, pr=pr):
            return a + b + c

        inputs = [1, 2]
        request = gr.Request()
        inputs_, progress_index, *_ = helpers.special_args(
            moo2, copy.deepcopy(inputs), request, event_data
        )
        assert len(inputs_) == 5
        new_event_data = inputs_[2]
        assert inputs_ == inputs + [new_event_data, 42, pr]
        assert progress_index == 4
        assert isinstance(new_event_data, SelectData)
        assert new_event_data.target == target
        assert new_event_data.index == 24
        assert new_event_data.value == "foo"


@pytest.mark.asyncio
async def test_queue_when_using_auth():
    sleep_time = 1

    async def say_hello(name):
        await asyncio.sleep(sleep_time)
        return f"Hello {name}!"

    with gr.Blocks() as demo:
        _input = gr.Textbox()
        _output = gr.Textbox()
        button = gr.Button()
        button.click(say_hello, _input, _output)
    demo.queue()
    app, _, _ = demo.launch(auth=("abc", "123"), prevent_thread_lock=True)

    with pytest.raises(ValueError):
        grc.Client(f"http://localhost:{demo.server_port}")

    client = grc.Client(f"http://localhost:{demo.server_port}", auth=("abc", "123"))
    jobs = []
    for i in range(3):
        jobs.append(client.submit(f"World {i}", fn_index=0))

    for i, job in enumerate(jobs):
        assert job.result() == f"Hello World {i}!"


def test_temp_file_sets_get_extended():
    test_file_dir = pathlib.Path(pathlib.Path(__file__).parent, "test_files")

    with gr.Blocks() as demo1:
        gr.Video(str(test_file_dir / "video_sample.mp4"))

    with gr.Blocks() as demo2:
        gr.Audio(str(test_file_dir / "audio_sample.wav"))

    with gr.Blocks() as demo3:
        demo1.render()
        demo2.render()
    # The upload_set is empty so we remove it from the check
    demo_3_no_empty = [s for s in demo3.temp_file_sets if len(s)]
    demo_1_and_2_no_empty = [
        s for s in demo1.temp_file_sets + demo2.temp_file_sets if len(s)
    ]
    assert demo_3_no_empty == demo_1_and_2_no_empty


def test_recover_kwargs():
    audio = gr.Audio(format="wav", autoplay=True)
    props = audio.recover_kwargs(
        {"format": "wav", "value": "foo.wav", "autoplay": False, "foo": "bar"}
    )
    assert props == {"format": "wav", "value": "foo.wav", "autoplay": False}
    props = audio.recover_kwargs(
        {"format": "wav", "value": "foo.wav", "autoplay": False, "foo": "bar"},
        ["value"],
    )
    assert props == {"format": "wav", "autoplay": False}


def test_postprocess_update_dict():
    block = gr.Textbox()
    update_dict = {"value": 2.0, "visible": True, "invalid_arg": "hello"}
    assert blocks.postprocess_update_dict(block, update_dict, True) == {
        "__type__": "update",
        "value": "2.0",
        "visible": True,
    }

    block = gr.Textbox(lines=10)
    update_dict = {"value": 2.0, "lines": 10}
    assert blocks.postprocess_update_dict(block, update_dict, False) == {
        "__type__": "update",
        "value": 2.0,
        "lines": 10,
    }

    block = gr.Dropdown(choices=["New Country A", "New Country B"])
    update_dict = {
        "value": "New Country A",
        "choices": ["New Country A", "New Country B"],
    }
    assert blocks.postprocess_update_dict(block, update_dict, False) == {
        "__type__": "update",
        "value": "New Country A",
        "choices": [
            ("New Country A", "New Country A"),
            ("New Country B", "New Country B"),
        ],
    }


def test_async_iterator_update_with_new_component(connect):
    async def get_number_stream():
        for i in range(10):
            yield gr.Number(value=i, label="Number (updates every second)")

            await asyncio.sleep(0.1)

    demo = gr.Interface(
        fn=get_number_stream, inputs=None, outputs=["number"], api_name="predict"
    )
    demo.queue()

    with connect(demo) as client:
        job = client.submit(api_name="/predict")
        job.result()
        assert [r["value"] for r in job.outputs()] == list(range(10))


def test_emptry_string_api_name_gets_set_as_fn_name():
    def test_fn(x):
        return x

    with gr.Blocks() as demo:
        t1 = gr.Textbox()
        t2 = gr.Textbox()
        t1.change(test_fn, t1, t2, api_name="")

    assert demo.fns[0].api_name == "test_fn"


@pytest.mark.asyncio
async def test_blocks_postprocessing_with_copies_of_component_instance():
    # Test for: https://github.com/gradio-app/gradio/issues/6608
    with gr.Blocks() as demo:
        chatbot = gr.Chatbot()
        chatbot2 = gr.Chatbot()
        chatbot3 = gr.Chatbot()
        clear = gr.Button("Clear")

        def clear_func():
            return tuple([gr.Chatbot(value=[])] * 3)

        clear.click(
            fn=clear_func, outputs=[chatbot, chatbot2, chatbot3], api_name="clear"
        )

        output = await demo.postprocess_data(
            demo.fns[0], [gr.Chatbot(value=[])] * 3, None
        )
        assert output == [{"value": [], "__type__": "update"}] * 3


def test_static_files_single_app(connect, gradio_temp_dir):
    gr.set_static_paths(
        paths=["test/test_files/cheetah1.jpg", "test/test_files/bus.png"]
    )
    demo = gr.Interface(
        lambda s: s.rotate(45),
        gr.Image(value="test/test_files/cheetah1.jpg", type="pil"),
        gr.Image(),
        examples=["test/test_files/bus.png"],
    )

    # Nothing got saved to cache
    assert len(list(gradio_temp_dir.glob("**/*.*"))) == 0

    with connect(demo) as client:
        client.predict(grc.handle_file("test/test_files/bus.png"))

    # Input/Output got saved to cache
    assert len(list(gradio_temp_dir.glob("**/*.*"))) == 2


def test_static_files_multiple_apps(gradio_temp_dir):
    gr.set_static_paths(paths=["test/test_files/cheetah1.jpg"])
    demo = gr.Interface(
        lambda s: s.rotate(45),
        gr.Image(value="test/test_files/cheetah1.jpg"),
        gr.Image(),
    )

    gr.set_static_paths(paths=["test/test_files/images"])
    demo_2 = gr.Interface(
        lambda s: s.rotate(45),
        gr.Image(value="test/test_files/images/bus.png"),
        gr.Image(),
    )

    with gr.Blocks():
        demo.render()
        demo_2.render()

    # Input/Output got saved to cache
    assert len(list(gradio_temp_dir.glob("**/*.*"))) == 0


def test_time_to_live_and_delete_callback_for_state(capsys, monkeypatch):
    monkeypatch.setenv("GRADIO_IS_E2E_TEST", "1")

    def test_fn(x):
        return x + 1, x + 1

    def delete_fn(v):
        print(f"deleted {v}")

    with gr.Blocks() as demo:
        n1 = gr.Number(value=0)
        state = gr.State(
            value=0, time_to_live=1, delete_callback=lambda v: delete_fn(v)
        )
        button = gr.Button("Increment")
        button.click(test_fn, [state], [n1, state], api_name="increment")

    app, url, _ = demo.launch(prevent_thread_lock=True)

    try:
        client_1 = grc.Client(url)
        client_2 = grc.Client(url)

        client_1.predict(api_name="/increment")
        client_1.predict(api_name="/increment")
        client_1.predict(api_name="/increment")

        client_2.predict(api_name="/increment")
        client_2.predict(api_name="/increment")

        time.sleep(3)

        captured = capsys.readouterr()
        assert "deleted 2" in captured.out
        assert "deleted 3" in captured.out
        for client in [client_1, client_2]:
            assert (
                len(app.state_holder.session_data[client.session_hash].state_data) == 0  # type: ignore
            )
    finally:
        demo.close()


def test_post_process_file_blocked(connect):
    dotfile = pathlib.Path(".foo.txt")
    file = pathlib.Path(os.getcwd()) / ".." / "file.txt"

    try:
        demo = gr.Interface(lambda s: s, "text", "file")
        with connect(demo, show_error=True) as client:
            _ = client.predict("test/test_files/bus.png")
            with pytest.raises(
                ValueError,
                match="to the gradio cache dir because it was not created by",
            ):
                file.write_text("Hi")
                client.predict(str(file))

        with connect(demo, allowed_paths=[str(file)]) as client:
            _ = client.predict(str(file))

        dotfile.write_text("foo")
        with connect(demo, show_error=True) as client:
            with pytest.raises(ValueError, match="Dotfiles located"):
                _ = client.predict(str(dotfile))

        with connect(demo, allowed_paths=[str(dotfile)]) as client:
            _ = client.predict(str(dotfile))

    finally:
        try:
            dotfile.unlink()
        except FileNotFoundError:
            pass


def test_render_when_mounted_sets_root_path_for_files():
    app = FastAPI()
    test_video_path = "test/test_files/video_sample.mp4"

    with gr.Blocks() as demo:
        text = gr.Text()
        gr.Video(test_video_path)

        @gr.render(inputs=text)
        def show_video(data):
            gr.Video(test_video_path)

    app = gr.mount_gradio_app(app, demo, path="/test")

    with TestClient(app) as client:
        r = client.post(
            f"/test{API_PREFIX}/queue/join",
            json={
                "data": [""],
                "fn_index": 0,
                "event_data": None,
                "session_hash": "foo",
                "trigger_id": None,
            },
        )
        assert r.status_code == 200
        r = client.get(f"/test{API_PREFIX}/queue/data?session_hash=foo")
        checked_component = False
        for msg in r.iter_lines():
            if "data" in msg:
                data = json.loads(msg[5:])
                if data["msg"] == "process_completed":
                    render_config = data["output"]["render_config"]
                    for component in render_config["components"]:
                        if "value" in component.get("props", {}):
                            assert component["props"]["value"]["url"].startswith(
                                f"http://testserver/test{API_PREFIX}/file="
                            )
                            checked_component = True
        assert checked_component


@pytest.fixture
def mock_css_files():
    css_contents = {
        "file1.css": "h1 { font-size: 20px; }",
        "file2.css": ".class { margin: 10px; }",
    }

    def mock_open_file(filename, encoding):
        return mock_open(read_data=css_contents[filename])()

    with patch("builtins.open", side_effect=mock_open_file):
        yield


def test_css_and_css_paths_parameters(gradio_temp_dir):
    (gradio_temp_dir / "file1.css").write_text("h1 { font-size: 20px; }")
    (gradio_temp_dir / "file2.css").write_text(".class { margin: 10px; }")
    css_paths = [str(gradio_temp_dir / "file1.css"), str(gradio_temp_dir / "file2.css")]
    expected_css = """
body { color: red; }
h1 { font-size: 20px; }
.class { margin: 10px; }
        """
    with gr.Blocks() as instance:
        pass
    instance.launch(
        prevent_thread_lock=True, css="body { color: red; }", css_paths=css_paths
    )
    assert instance.css is not None
    assert instance.css.strip() == expected_css.strip()
    instance.close()


def test_navbar_config():
    """
    Test that navbar component produces the correct config
    """
    with gr.Blocks() as demo:
        gr.Navbar([("About2", "/about2")], visible=True, main_page_name="My Custom App")
        gr.Textbox(label="Main page content")

    with demo.route("About"):
        gr.Markdown("About page")

    config = demo.get_config_file()
    navbar_component = None
    for component in config["components"]:
        if component["type"] == "navbar":
            navbar_component = component
            break

    assert navbar_component is not None
    assert navbar_component["props"]["value"] == [["About2", "/about2"]]
    assert navbar_component["props"]["visible"]
    assert navbar_component["props"]["main_page_name"] == "My Custom App"


def test_multiple_navbar_components_in_same_page_raise_error():
    # This SHOULD raise an error since we have multiple navbar components in the same page
    with pytest.raises(ValueError):
        with gr.Blocks() as demo:
            gr.Navbar()
            gr.Textbox()
            gr.Navbar()  # This should raise an error
            gr.Textbox()

    # This should NOT raise an error since each navbar is on a different page
    with gr.Blocks() as demo:
        gr.Navbar()
        gr.Textbox()
    with demo.route("Page 2"):
        gr.Navbar()
        gr.Textbox()


@pytest.mark.flaky
def test_blocks_close_closes_thread_properly():
    a = gr.Blocks()

    def poll():
        start = time.time()
        while time.time() - start < 0.5:
            time.sleep(0.1)
        print("Closing...")
        a.close()

    t = threading.Thread(target=poll, daemon=True)
    t.start()

    with a:
        gr.Markdown("Testing close")
    a.launch(prevent_thread_lock=True)

    time.sleep(1.2)
    assert not t.is_alive()
    assert not a.is_running


def test_render_apply_does_not_raise_keyerror_when_fns_are_popped():
    """
    `Renderable.apply` snapshots `fns_from_last_render` *before* running the user
    render function. If the user render function (or anything it calls -- e.g.
    `gr.Examples` -- which transiently appends and then pops a function in
    `gradio/helpers.py`) leaves `blocks_config.fns` without an entry for one of
    the previously-rendered ids, the cleanup loop in `Renderable.apply` must
    treat that absent entry as "already cleaned up" rather than raising.

    Reproduces issue #12081 deterministically without spinning up an HTTP
    server.
    """

    captured = {}

    with gr.Blocks() as demo:
        with gr.Tab(key="tab", label="Tab"):
            dropdown = gr.Dropdown(["a", "b", "c"])

            @gr.render(inputs=[dropdown])
            def _render(value):  # noqa: D401
                gr.Textbox(key="text", label="Text")
                gr.Examples(
                    examples=["a1", "a2", "a3"],
                    example_labels=["First", "Second", "Third"],
                    inputs=[gr.Textbox(visible=False)],
                )

            for renderable in demo.renderables:
                captured["renderable"] = renderable

    renderable = captured["renderable"]

    blocks_config = demo.default_config

    class _StubBlockFn:
        rendered_in = renderable
        render_iteration = renderable.render_iteration  # current iteration
        _id = max(blocks_config.fns.keys(), default=-1) + 1_000

    stub = _StubBlockFn()
    blocks_config.fns[stub._id] = stub  # type: ignore[assignment]

    token = LocalContext.blocks_config.set(blocks_config)
    try:
        # Concurrently pop the stub mid-render to simulate gr.Examples' fake-
        # event cleanup (`gradio/helpers.py:580`).
        original_fn = renderable.fn

        def _user_fn_that_pops(*args, **kwargs):
            blocks_config.fns.pop(stub._id, None)
            return original_fn(*args, **kwargs)

        renderable.fn = _user_fn_that_pops
        try:
            # Should NOT raise KeyError -- this is the fix for #12081.
            renderable.apply("a")
        finally:
            renderable.fn = original_fn
    finally:
        LocalContext.blocks_config.reset(token)


def test_nested_render_uses_local_blocks_context():
    def create_nested_app(user):
        with gr.Blocks():
            gr.Textbox(user, label="User Profile")
            search_box = gr.Textbox(label="Search Bar")

            @gr.render(inputs=search_box)
            def render_words(search):
                for word in search.split():
                    gr.Button(word, key=word)

    with gr.Blocks() as demo:
        user = gr.State("User1")

        @gr.render(inputs=user)
        def render_user(user):
            create_nested_app(user)

    outer_render = next(
        renderable for renderable in demo.renderables if renderable.fn is render_user
    )
    root_renderable_count = len(demo.renderables)
    blocks_config = copy.copy(demo.default_config)
    token = LocalContext.blocks_config.set(blocks_config)
    try:
        outer_render.apply("User1")

        inner_render = next(
            renderable
            for renderable in blocks_config.renderables
            if renderable is not outer_render
        )
        outer_config = blocks_config.get_config(outer_render)
        assert any(
            dependency["render_id"] == inner_render._id
            for dependency in outer_config["dependencies"]
        )

        inner_render.apply("hello world")
        inner_config = blocks_config.get_config(inner_render)
        assert [
            component["props"].get("value")
            for component in inner_config["components"]
            if component["type"] == "button"
        ] == ["hello", "world"]

        outer_render.apply("User2")
        assert len(demo.renderables) == root_renderable_count
    finally:
        LocalContext.blocks_config.reset(token)


def test_blocks_render_inside_reactive_render_registers_components():
    with gr.Blocks() as prebuilt:
        markdown = gr.Markdown("Prebuilt content")

    with gr.Blocks() as demo:

        @gr.render()
        def render_prebuilt():
            prebuilt.render()

    renderable = next(
        renderable
        for renderable in demo.renderables
        if renderable.fn is render_prebuilt
    )
    blocks_config = copy.copy(demo.default_config)
    token = LocalContext.blocks_config.set(blocks_config)
    try:
        renderable.apply()
        config = blocks_config.get_config(renderable)
    finally:
        LocalContext.blocks_config.reset(token)

    component_ids = {component["id"] for component in config["components"]}
    assert markdown._id in component_ids
