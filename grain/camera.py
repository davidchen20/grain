from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import cv2
import numpy as np
if TYPE_CHECKING:
    from picamera2 import Picamera2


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

@dataclass
class Arducam:
    """Raspberry Pi CSI camera supported by Picamera2."""

    index: int = 0
    shooting: dict = field(default_factory=dict, init=False)
    device: "Picamera2 | None" = field(default=None, init=False, repr=False)

    def start_preview(self):
        if self.device is not None:
            return
        try:
            from picamera2 import Picamera2
        except ImportError as error:
            raise RuntimeError("Arducam CSI capture requires Picamera2 on Raspberry Pi OS") from error

        device = Picamera2(self.index)
        try:
            # Picamera2's BGR888 stores bytes in RGB order in NumPy.
            config = device.create_preview_configuration(
                main={"format": "BGR888", "size": (640, 360)}
            )
            device.configure(config)
            if "AfMode" in device.camera_controls:
                from libcamera import controls

                device.set_controls({"AfMode": controls.AfModeEnum.Continuous})
            device.start()
        except Exception:
            device.close()
            raise
        self.device = device

    def capture(self) -> np.ndarray:
        self.start_preview()
        assert self.device is not None
        return self.device.capture_array("main")

    def set_shooting(self, exposure, iso, white_balance):
        from libcamera import controls

        device = self.device
        requested = {
            "ExposureValue": exposure,
            "AnalogueGain": 0.0 if iso == "Auto" else iso / 100,
            "AwbMode": getattr(controls.AwbModeEnum, white_balance),
        }
        self.shooting = {k: v for k, v in requested.items() if k in device.camera_controls}
        if self.shooting:
            device.set_controls(self.shooting)
        return requested.keys() - self.shooting.keys()

    def capture_still(self) -> np.ndarray:
        """Switch to native sensor resolution for one RGB still, then resume preview."""
        self.start_preview()
        device = self.device
        assert device is not None
        config = device.create_still_configuration(
            main={"format": "BGR888", "size": device.sensor_resolution},
            buffer_count=1,
        )
        if self.shooting:
            config["controls"].update(self.shooting)
        try:
            return device.switch_mode_and_capture_array(config)
        finally:
            if self.shooting:
                device.set_controls(self.shooting)

    def end_preview(self):
        if self.device is not None:
            self.device.close()
            self.device = None
