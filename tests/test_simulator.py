from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from grain.camera_test import benchmark, prepare, run_preview
from grain.core.fsm import Event
from grain.imaging import LOOKS
from grain.preset import load_preset
from grain.core.app import CameraApp
from grain.devices.camera import SimulatedCamera


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def photo(self, name, color):
        path = self.root / name
        self.assertTrue(cv2.imwrite(str(path), np.full((480, 640, 3), color, np.uint8)))
        return path

    def test_single_photo_and_full_size_capture(self):
        path = self.photo("scene.png", (12, 64, 200))
        original = path.read_bytes()
        camera = SimulatedCamera(path)
        app = CameraApp({"raw": None}, camera=camera, webcam=True)
        self.addCleanup(app.close)
        camera.start_preview()
        preview = app.preview()
        self.assertEqual(preview.shape, (240, 320, 3))
        np.testing.assert_array_equal(preview[0, 0], [200, 64, 12])
        camera.change_scene(1)
        self.assertIs(camera.capture_preview(), preview)
        output = app.shoot("raw", app.snapshot().settings, directory=self.root / "prints")
        self.assertEqual(cv2.imread(str(output)).shape, (480, 640, 3))
        self.assertEqual(path.read_bytes(), original)

    def test_scene_keys_skip_corrupt_files_and_wrap(self):
        self.photo("c.PNG", 200)
        self.photo("a.png", 100)
        (self.root / "b.jpg").write_bytes(b"broken")
        (self.root / "notes.txt").write_text("ignored")
        camera = SimulatedCamera(self.root)
        app = CameraApp({"raw": None}, camera=camera, webcam=True)
        self.addCleanup(app.close)
        camera.start_preview()
        display = Mock()
        keys = iter("]][q")
        seen = []

        def poll(delay):
            seen.append(int(camera.capture_preview()[0, 0, 0]))
            return ord(next(keys))

        display.poll.side_effect = poll
        run_preview(app, display)
        self.assertEqual(seen, [100, 200, 100, 200])
        self.assertEqual(app.snapshot().preset, "raw")

    def test_cycle_live_filters(self):
        camera = SimulatedCamera()
        camera.start_preview()
        presets = {name: load_preset(name) for name in LOOKS}
        app = CameraApp(presets, camera=camera, webcam=True, now=0)
        self.addCleanup(app.close)
        app.post(Event.ENCODER_PRESS)
        for name in ("modern-digicam", "sony-cyber-shot", "tungsten-800", "cinematic-dream",
                     "polaroid", "polaroid-bw", "polaroid-expired", "raw"):
            snap = app.step(0)
            self.assertEqual(snap.preset, name)
            image = prepare(app.preview(), snap, presets)
            width = 240 if name.startswith("polaroid") else 320
            self.assertEqual(image.shape, (240, width, 3))
            app.post(Event.ENCODER_CW)
        self.assertEqual(app.step(0).preset, "modern-digicam")

    def test_benchmark_selected_look_and_warmup(self):
        camera = SimulatedCamera(self.photo("scene.png", 100))
        camera.start_preview()
        presets = {name: load_preset(name) for name in ("raw", "polaroid-expired")}
        app = CameraApp(presets, camera=camera, webcam=True)
        self.addCleanup(app.close)
        panel = Mock()
        output = StringIO()
        progress = StringIO()
        with redirect_stdout(output), redirect_stderr(progress), patch("grain.camera_test.faulthandler") as timer:
            benchmark(app, 2, panel, "polaroid-expired")
        self.assertEqual(timer.dump_traceback_later.call_count, 3)
        self.assertEqual(timer.cancel_dump_traceback_later.call_count, 3)
        self.assertIn("polaroid-expired: warmup", progress.getvalue())
        self.assertIn("polaroid-expired: sample 2/2", progress.getvalue())
        self.assertEqual(panel.transfer.call_count, 3)
        self.assertEqual(app.snapshot().preset, "polaroid-expired")
        for text in ("JPEG (552, 636)", "Still processing", "Simulated LCD",
                     "Preview ceiling", "Peak RSS"):
            self.assertIn(text, output.getvalue())

    def test_invalid_inputs(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            SimulatedCamera(self.root / "missing").start_preview()
        with self.assertRaisesRegex(ValueError, "No readable photos"):
            SimulatedCamera(self.root).start_preview()
        (self.root / "bad.png").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "No readable photos"):
            SimulatedCamera(self.root).start_preview()
