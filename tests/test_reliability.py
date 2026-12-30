import errno
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from grain.camera_test import load_photo, run_preview
from grain.core.app import CameraApp
from grain.core.fsm import Event, State
from grain.devices.camera import SimulatedCamera
from grain.imaging import LOOKS
from grain.storage import save_jpeg
from grain.ui.display import SIZE


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.camera = SimulatedCamera()
        self.camera.start_preview()
        self.app = CameraApp(dict.fromkeys(LOOKS, {}), camera=self.camera, webcam=True, now=0)
        self.addCleanup(self.app.close)

    def test_burst_locks_shutter_look(self):
        app = self.app
        for _ in range(1003):
            app.post(Event.ENCODER_CW)
        app.post(Event.SHUTTER)
        for _ in range(500):
            app.post(Event.ENCODER_CCW)
            app.post(Event.SHUTTER)
        with patch.object(app, "_develop", return_value=self.root / "photo.jpg") as shoot:
            self.assertEqual(app.step(1).state, State.CAPTURING)
            app.worker.result(timeout=3)
            for _ in range(500):
                app.post(Event.SHUTTER)
            self.assertEqual(app.step(2).state, State.REVIEW)
            shoot.assert_called_once()
            self.assertEqual(shoot.call_args.args[1], LOOKS[1003 % len(LOOKS)])

    def test_disk_full_removes_partial_and_retry_succeeds(self):
        app = self.app
        path = self.root / "shot.jpg"
        real_open = Path.open

        def fail_open(target, mode):
            stream = real_open(target, mode)
            stream.write(b"partial")
            stream.write = Mock(side_effect=OSError(errno.ENOSPC, "Disk full"))
            return stream

        def save(_, rgb, quality):
            save_jpeg(path, rgb, quality)

        with patch("grain.imaging.save_jpeg", save):
            with patch.object(Path, "open", fail_open):
                app.post(Event.SHUTTER)
                app.step(1)
                app.worker.result(timeout=3)
            snap = app.step(2)
            self.assertEqual(snap.state, State.ERROR)
            self.assertIn("Disk full", snap.error)
            self.assertIsNone(snap.latest)
            self.assertFalse(path.exists())
            app.post(Event.BACK)
            app.post(Event.SHUTTER)
            app.step(3)
            app.worker.result(timeout=3)
            self.assertEqual(app.step(4).state, State.REVIEW)
            self.assertIsNotNone(load_photo(path, SIZE))

    def test_broken_gallery_photo_can_be_skipped(self):
        bad = self.root / "z.jpg"
        bad.write_bytes(b"broken JPEG")
        good = self.root / "a.jpg"
        save_jpeg(good, self.camera.capture_preview(), 95)
        self.app.photos = lambda: {p.name: p for p in (bad, good)}
        self.app.last_input = monotonic()
        display = Mock()
        display.poll.side_effect = list(map(ord, "asbq"))
        run_preview(self.app, display)
        self.assertEqual(self.app.snapshot().state, State.VIEWFINDER)
        error, photo = [call.args[0] for call in display.show.call_args_list[1:3]]
        self.assertFalse(np.any(error[80:]))
        self.assertTrue(np.any(photo[80:]))
        with patch("grain.camera_test.cv2.imread", side_effect=cv2.error("decoder failure")):
            self.assertIsNone(load_photo(bad, SIZE))
