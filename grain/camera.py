from dataclasses import dataclass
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
