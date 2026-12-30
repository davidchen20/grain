import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

from grain.devices.camera import Arducam


class ArducamTests(unittest.TestCase):
    def setUp(self):
        self.pi = Mock()
        self.controls = Mock()
        modules = patch.dict(sys.modules, {
            "picamera2": self.pi,
            "libcamera": Mock(controls=self.controls),
        })
        modules.start()
        self.addCleanup(modules.stop)
        self.device = self.pi.Picamera2.return_value
        self.device.camera_controls = {"AfMode": None}
        self.camera = Arducam(1)

    def test_rgb_preview_and_cleanup(self):
        frame = np.array([[[255, 0, 0]]], dtype=np.uint8)
        self.device.capture_array.return_value = frame
        self.assertIs(self.camera.capture(), frame)
        self.camera.capture()
        self.pi.Picamera2.assert_called_once_with(1)
        self.device.create_preview_configuration.assert_called_once_with(main={"format": "BGR888", "size": (640, 360)})
        self.device.set_controls.assert_called_once_with({"AfMode": self.controls.AfModeEnum.Continuous})
        self.device.start.assert_called_once()
        self.camera.end_preview()
        self.camera.end_preview()
        self.device.close.assert_called_once()

    def test_native_still(self):
        self.device.sensor_resolution = (4608, 2592)
        still = self.camera.capture_still()
        self.device.create_still_configuration.assert_called_once_with(
            main={"format": "BGR888", "size": (4608, 2592)}, buffer_count=1)
        self.device.switch_mode_and_capture_array.assert_called_once_with(
            self.device.create_still_configuration.return_value)
        self.assertIs(still, self.device.switch_mode_and_capture_array.return_value)

    def test_failed_start_releases_camera(self):
        self.device.camera_controls = {}
        self.device.start.side_effect = RuntimeError("busy")
        with self.assertRaisesRegex(RuntimeError, "busy"):
            self.camera.capture()
        self.device.set_controls.assert_not_called()
        self.device.close.assert_called_once()
        self.assertIsNone(self.camera.device)

    def test_shooting_controls_survive_still_switch(self):
        self.device.camera_controls = {"AnalogueGain": None, "ExposureValue": None, "AwbMode": None}
        config = {"controls": {}}
        self.device.create_still_configuration.return_value = config
        self.camera.start_preview()
        self.camera.set_shooting(0.5, 400, "Cloudy")
        self.camera.capture_still()
        expected = {"AnalogueGain": 4, "ExposureValue": 0.5,
                    "AwbMode": self.controls.AwbModeEnum.Cloudy}
        self.assertEqual(config["controls"], expected)
        self.device.set_controls.assert_called_with(expected)
