from pathlib import Path
from threading import Event as Signal
import unittest
from unittest.mock import Mock, patch

from grain.core.app import CameraApp
from grain.core.fsm import Event, State
from grain.core.menu import MenuOption


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.camera = Mock()
        self.app = CameraApp({"a": {}, "b": {}}, camera=self.camera, now=0)
        self.addCleanup(self.app.close)

    def test_static_snapshots_and_gallery(self):
        original = self.app.snapshot()
        self.assertIs(original, self.app.step(1))
        with self.assertRaises(TypeError):
            original.settings[MenuOption.GRID] = True
        self.app.photos = Mock(return_value={})
        self.app.post(Event.GALLERY)
        self.assertIsNone(self.app.step(2).photo)
        self.app.post(Event.BACK)
        self.app.photos.return_value = {"a": Path("a.jpg"), "b": Path("b.jpg")}
        self.app.post(Event.GALLERY)
        self.assertEqual(self.app.step(3).photo, Path("b.jpg"))
        self.app.post(Event.ENCODER_CW)
        self.assertEqual(self.app.step(4).photo, Path("a.jpg"))
        self.assertEqual(self.app.photos.call_count, 2)

    def test_close_waits_for_write_and_releases_in_order(self):
        calls = []
        started = Signal()
        release = Signal()

        def save(*args, **kwargs):
            started.set()
            if not release.wait(3):
                raise TimeoutError()
            calls.append("saved")
            return Path("photo.jpg"), None

        self.camera.end_preview.side_effect = lambda: calls.append("camera")
        self.app.gpio = Mock()
        self.app.gpio.close.side_effect = lambda: calls.append("gpio")
        self.app.display = Mock()
        self.app.display.close.side_effect = lambda: calls.append("display")
        with patch("grain.core.app.save_capture", side_effect=save):
            self.app.post(Event.SHUTTER)
            self.assertEqual(self.app.step(1).state, State.CAPTURING)
            self.assertTrue(started.wait(2))
            self.app.post(Event.SHUTTER)
            self.app.step(2)
            release.set()
            self.app.close()
            self.app.post(Event.SHUTTER)
            self.assertEqual(self.app.step(3).state, State.SHUTDOWN)
        self.assertEqual(calls, ["saved", "camera", "gpio", "display"])

    def test_failure_recovery_and_disabled_review(self):
        self.camera.capture_still.side_effect = RuntimeError("busy")
        self.app.post(Event.SHUTTER)
        self.app.step(0)
        self.app.worker.result(timeout=3)
        self.assertEqual(self.app.step(1).error, "busy")
        self.app.post(Event.BACK)
        self.assertEqual(self.app.step(2).state, State.VIEWFINDER)
        self.app.machine.settings[MenuOption.REVIEW] = 0
        self.camera.capture_still.side_effect = None
        with patch("grain.core.app.save_capture", return_value=(Path("shot.jpg"), None)):
            self.app.post(Event.SHUTTER)
            self.app.step(3)
            self.app.worker.result(timeout=3)
            snap = self.app.step(4)
            self.assertEqual(snap.state, State.VIEWFINDER)
            self.assertEqual(snap.latest, Path("shot.jpg"))
