from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import cv2
import numpy as np

from ..storage import PHOTO_TYPES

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


def _preview_size(frame):
    h, w = frame.shape[:2]
    scale = max(320 / w, 240 / h)
    if scale >= 1:
        return frame
    return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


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
        return self._read(False)

    def capture_preview(self):
        return self._read(True)

    def _read(self, preview):
        if self.device is None:
            self.start_preview()

        success, frame = self.device.read()

        if not success:
            raise RuntimeError("Cannot capture frame")

        if preview:
            self.capture_size = frame.shape[1::-1]
            frame = _preview_size(frame)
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


class SimulatedCamera:
    """Cache one scene at capture and preview resolutions."""

    def __init__(self, source: Path | None = None):
        self.source = source
        self.paths = []
        self.index = -1
        self.fail_next = False

    def start_preview(self):
        if self.source is None:
            self._set_frame(self._chart())
            return
        if self.source.is_dir():
            self.paths = sorted(p for p in self.source.iterdir()
                                if p.suffix.lower() in PHOTO_TYPES and p.is_file())
        elif self.source.is_file():
            self.paths = [self.source]
        else:
            raise ValueError(f"Photo or folder not found: {self.source}")
        self.index = -1
        self.change_scene(1)

    def change_scene(self, step):
        # Skip broken files once, keeping only the selected photo in memory.
        while self.paths:
            index = (self.index + step) % len(self.paths)
            if index == self.index:
                return
            path = self.paths[index]
            try:
                frame = FileCamera(path).capture()
            except (ValueError, cv2.error):
                print(f"Skipping unreadable photo: {path}")
                self.paths.pop(index)
                if index < self.index:
                    self.index -= 1
                continue
            self._set_frame(frame)
            self.index = index
            print(f"Scene {index + 1}/{len(self.paths)}: {path.name}")
            return
        raise ValueError(f"No readable photos in {self.source}")

    def _set_frame(self, frame):
        self.full = frame
        self.capture_size = frame.shape[1::-1]
        self.small = _preview_size(frame)

    @staticmethod
    def _chart():
        chart = np.zeros((960, 1280, 3), np.uint8)
        for i, color in enumerate(((230, 190, 120), (196, 78, 60), (40, 124, 118),
                                   (55, 72, 106), (230, 223, 206))):
            chart[:, i*256:(i+1)*256] = color
        for radius in range(240, 0, -30):
            shade = radius // 30 * 30
            cv2.circle(chart, (640, 480), radius, (shade,) * 3, -1)
        return chart

    def capture(self):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("Simulated shutter failure")
        return self.full

    def capture_preview(self):
        return self.small

    def end_preview(self):
        self.full = self.small = None
