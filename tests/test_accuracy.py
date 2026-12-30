from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from grain.accuracy import differences, reference
from grain.devices.camera import SimulatedCamera
from grain.imaging import prepare_preview, preview_settings, save_capture
from grain.preset import load_preset


class AccuracyTests(unittest.TestCase):
    def test_identical_images(self):
        frame = np.arange(108, dtype=np.uint8).reshape(6, 6, 3)
        self.assertEqual(differences(frame, frame), (0, 0, 0))

    def test_settings_preserve_still_and_native_size(self):
        settings = load_preset("sony-cyber-shot")
        size = (320, 240)
        self.assertEqual(preview_settings(settings, size, False, size), settings)
        adjusted = preview_settings(settings, size, False, (1280, 960))
        self.assertLess(adjusted["sharpening"], settings["sharpening"])
        self.assertEqual(settings, load_preset("sony-cyber-shot"))

    def test_preview_improves_against_jpeg(self):
        camera = SimulatedCamera()
        camera.start_preview()
        self.addCleanup(camera.end_preview)
        for name in ("polaroid-bw", "sony-cyber-shot"):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                instant = name.startswith("polaroid")
                settings = load_preset(name)
                path, _ = save_capture(camera.capture(), (4, 3), settings, instant,
                                       directory=Path(tmp), date_stamp=False)
                args = (camera.capture_preview(), (320, 240), settings, instant)
                original = prepare_preview(*args, capture_size=(320, 240))
                live = prepare_preview(*args, capture_size=camera.capture_size)
                saved = reference(path, live.shape[1::-1], 960 if instant else None)
                self.assertLess(differences(live, saved)[0], differences(original, saved)[0])
