from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from grain.camera_test import benchmark
from grain.core.app import CameraApp
from grain.devices.camera import SimulatedCamera
from grain.imaging import LOOKS, prepare_preview, save_capture
from grain.preset import load_preset
from grain.processing.preview import fast_preview, _color_table


class FastPreviewTests(unittest.TestCase):
    def test_presets_keep_framing_and_leave_sources_unchanged(self):
        camera = SimulatedCamera()
        camera.start_preview()
        self.addCleanup(camera.end_preview)
        frame = camera.capture_preview()
        original = frame.copy()
        for name in LOOKS:
            with self.subTest(name=name):
                settings = load_preset(name)
                before = deepcopy(settings)
                instant = name.startswith("polaroid")
                live = prepare_preview(frame, (320, 240), settings, instant, fast=True)
                self.assertEqual(live.shape, (240, 240 if instant else 320, 3))
                self.assertEqual(live.dtype, np.uint8)
                self.assertEqual(settings, before)
                if name == "polaroid-bw":
                    np.testing.assert_array_equal(live[..., 0], live[..., 2])
                if name == "raw":
                    np.testing.assert_array_equal(live, frame[..., ::-1])
        np.testing.assert_array_equal(frame, original)

    def test_color_order_endpoints_and_reuse(self):
        colors = np.array([[[255, 0, 0], [0, 255, 0], [0, 0, 255],
                            [0, 0, 0], [255, 255, 255]]], np.uint8)
        settings = {"contrast": 1}
        np.testing.assert_array_equal(fast_preview(colors, settings), colors)
        hits = _color_table.cache_info().hits
        fast_preview(colors, dict(settings, grain=0.05))
        self.assertEqual(_color_table.cache_info().hits, hits + 1)
        settings["saturation"] = 0
        gray = fast_preview(colors, settings)
        np.testing.assert_array_equal(gray[..., 0], gray[..., 1])

    def test_fast_preview_preserves_capture_bytes(self):
        frame = np.random.default_rng(17).integers(256, size=(240, 320, 3), dtype=np.uint8)
        with TemporaryDirectory() as folder:
            for name in LOOKS:
                with self.subTest(name=name):
                    instant = name.startswith("polaroid")
                    settings = load_preset(name)
                    args = (frame, (320, 240), settings, instant)
                    first, _ = save_capture(*args, date_stamp=False, directory=Path(folder))
                    prepare_preview(*args, fast=True)
                    second, _ = save_capture(*args, date_stamp=False, directory=Path(folder))
                    self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_preview_only_never_requests_still(self):
        camera = SimulatedCamera()
        camera.start_preview()
        app = CameraApp({"tungsten-800": load_preset("tungsten-800")}, camera=camera, webcam=True)
        self.addCleanup(app.close)
        output = StringIO()
        with patch.object(app, "shoot") as shoot, redirect_stdout(output), redirect_stderr(StringIO()), \
                patch("grain.camera_test.faulthandler"):
            benchmark(app, 2, look="tungsten-800", fast=True, preview_only=True)
        shoot.assert_not_called()
        self.assertIn("tungsten-800 fast", output.getvalue())
        self.assertNotIn("JPEG", output.getvalue())
