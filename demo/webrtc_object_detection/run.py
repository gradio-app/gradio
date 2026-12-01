import cv2  # type: ignore
from huggingface_hub import hf_hub_download
from inference import YOLOv10

import gradio as gr

model_file = hf_hub_download(
    repo_id="onnx-community/yolov10n", filename="onnx/model.onnx"
)

model = YOLOv10(model_file)


def detection(image, conf_threshold=0.3):
    image = cv2.resize(image, (model.input_width, model.input_height))
    return model.detect_objects(image, conf_threshold)


css = """.my-group {max-width: 600px !important; max-height: 600px !important;}
         .my-column {display: flex !important; justify-content: center !important; align-items: center !important;}"""

with gr.Blocks() as demo:
    gr.HTML(
        """
        <h1 style='text-align: center'>
        YOLOv10 Webcam Stream (Powered by WebRTC ⚡️)
        </h1>
        """
    )
    with gr.Column(elem_classes=["my-column"]):
        with gr.Group(elem_classes=["my-group"]):
            webcam = gr.Image(label="Stream", sources=["webcam"], streaming=True)
            conf_threshold = gr.Slider(
                label="Confidence Threshold",
                minimum=0.0,
                maximum=1.0,
                step=0.05,
                value=0.30,
            )

        webcam.stream(
            fn=detection,
            inputs=[webcam, conf_threshold],
            outputs=[webcam],
            transport="webrtc",
            time_limit=10,
        )

if __name__ == "__main__":
    demo.launch(css=css)
