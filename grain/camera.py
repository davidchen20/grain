from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np


class Camera(Protocol):
    def capture(self) -> np.ndarray:
        """Return an H x W x 3 uint8 RGB frame."""
        ...


@dataclass
class FileCamera:
    path: Path

    def capture(self) -> np.ndarray:
        frame = cv2.imread(str(self.path), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError(f"Cannot read image {self.path}")
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

@dataclass
class WebCamera:
    index: int = 0
    device: cv2.VideoCapture | None = field(
        default=None, init=False, repr=False
    )

    def start_preview(self):
        if self.device is not None:
            return
        
        self.device = cv2.VideoCapture(self.index)

        if not self.device.isOpened():
            self.end_preview()
            raise RuntimeError("Cannot open the webcam")

    def capture(self) -> np.ndarray:
        if self.device is None:
            self.start_preview()

        success, frame = self.device.read()

        if not success:
            raise RuntimeError("Cannot capture frame")

        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def end_preview(self):
        if self.device is not None:
            self.device.release()
            self.device = None