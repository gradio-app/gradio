"""YOLOv10 object detection with ONNX Runtime."""

import cv2  # type: ignore
import numpy as np
import onnxruntime  # type: ignore

# The 80 COCO classes the model detects, in the order of its class ids
CLASS_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
    "truck", "boat", "traffic light", "fire hydrant", "stop sign",
    "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag",
    "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon",
    "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
]  # fmt: skip
COLORS = [
    tuple(int(c) for c in color)
    for color in np.random.default_rng(0).integers(0, 256, (len(CLASS_NAMES), 3))
]


class YOLOv10:
    def __init__(self, path: str):
        # The GPU when onnxruntime-gpu can use it, otherwise the CPU
        available = onnxruntime.get_available_providers()
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        self.session = onnxruntime.InferenceSession(
            path, providers=[p for p in providers if p in available]
        )
        model_input = self.session.get_inputs()[0]
        self.input_name = model_input.name
        _, _, self.input_height, self.input_width = model_input.shape

    def detect_objects(
        self, image: np.ndarray, conf_threshold: float = 0.3
    ) -> np.ndarray:
        """Returns a copy of an RGB image with the objects found drawn on it."""
        height, width = image.shape[:2]
        # Letterbox: scaled to fit the model's input with its aspect ratio
        # kept, centered on gray padding
        scale = min(self.input_width / width, self.input_height / height)
        new_width, new_height = round(width * scale), round(height * scale)
        pad_x = (self.input_width - new_width) // 2
        pad_y = (self.input_height - new_height) // 2
        padded = np.full((self.input_height, self.input_width, 3), 114, np.uint8)
        padded[pad_y : pad_y + new_height, pad_x : pad_x + new_width] = cv2.resize(
            image, (new_width, new_height)
        )
        pixels = (padded.astype(np.float32) / 255.0).transpose(2, 0, 1)
        # One row per detection, best first: the box corners in the model's
        # input pixels (x1, y1, x2, y2), the score and the class id
        (detections,) = self.session.run(None, {self.input_name: pixels[None]})
        output = image.copy()
        for *box, score, class_id in detections[0]:
            if score < conf_threshold:
                break
            # Back to the image's pixels
            box = (np.array(box) - [pad_x, pad_y, pad_x, pad_y]) / scale
            x1, y1, x2, y2 = box.round().astype(int)
            color = COLORS[int(class_id)]
            label = f"{CLASS_NAMES[int(class_id)]} {score:.0%}"
            cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)
            (text_width, text_height), _ = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1
            )
            top = max(y1 - text_height - 6, 0)
            cv2.rectangle(
                output,
                (x1, top),
                (x1 + text_width + 4, top + text_height + 6),
                color,
                -1,
            )
            cv2.putText(
                output,
                label,
                (x1 + 2, top + text_height + 2),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
        return output
