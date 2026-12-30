from pathlib import Path
from threading import Event as Signal
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from grain.browser import BrowserCamera
from grain.core.app import CameraApp
from grain.core.fsm import Event, State


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.camera = Mock()
        self.camera.capture_still.side_effect = ["frame1", "frame2"]
        self.presets = {"a": {"grain": 0.1}, "b": {"grain": 0.2}}
        self.app = CameraApp(self.presets, camera=self.camera)
        self.started = Signal()
        self.release = Signal()
        self.calls = []

        def save(frame, size, preset, *args, **kwargs):
            self.calls.append((frame, preset))
            self.started.set()
            if not self.release.wait(5):
                raise TimeoutError("test save never released")
            return Path(frame + ".jpg"), None

        mock = patch("grain.core.app.save_capture", side_effect=save)
        mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(self.app.close)
        self.addCleanup(self.release.set)

    def step(self, event=None):
        if event:
            self.app.post(event)
        return self.app.step(monotonic())

    def hold_first(self):
        self.assertEqual(self.step(Event.SHUTTER).state, State.CAPTURING)
        self.assertTrue(self.started.wait(2))
        snap = self.step()
        self.assertEqual(snap.state, State.VIEWFINDER)
        self.assertEqual(snap.saving, 1)
        self.assertTrue(snap.can_shoot)
        self.assertIsNotNone(self.app.preview(snap.revision))

    def test_two_outstanding_shots_and_filter_lock(self):
        self.hold_first()
        first = self.app.worker
        self.step(Event.ENCODER_CW)
        self.step(Event.SHUTTER)
        deadline = monotonic() + 2
        while self.step().state == State.CAPTURING and monotonic() < deadline:
            sleep(.001)
        snap = self.step()
        self.assertEqual(snap.saving, 2)
        self.assertFalse(snap.can_shoot)
        self.assertIsNotNone(self.app.preview())
        self.assertEqual(self.calls, [("frame1", self.presets["a"])])
        for _ in range(100):
            self.step(Event.SHUTTER)
        self.release.set()
        self.assertEqual(first.result(2), Path("frame1.jpg"))
        self.assertEqual(self.app.worker.result(2), Path("frame2.jpg"))
        self.assertEqual(self.calls[1], ("frame2", self.presets["b"]))
        self.assertEqual(self.camera.capture_still.call_count, 2)
        snap = self.step()
        self.assertEqual(snap.saving, 0)
        self.assertEqual(snap.photo, Path("frame2.jpg"))
        self.assertTrue(snap.can_shoot)

    def test_review_does_not_interrupt_menu(self):
        self.hold_first()
        self.step(Event.ENCODER_HOLD)
        self.release.set()
        self.app.worker.result(2)
        snap = self.step()
        self.assertEqual(snap.state, State.MENU)
        self.assertEqual(snap.latest, Path("frame1.jpg"))
        self.assertEqual(self.step(Event.BACK).state, State.VIEWFINDER)

    def test_browser_filter_change_during_write(self):
        session = BrowserCamera(self.camera, self.presets, dict)
        try:
            session.status("SHUTTER")
            self.assertTrue(self.started.wait(2))
            data = session.status()
            self.assertTrue(data["can_shoot"])
            self.assertEqual(data["saving"], 1)
            self.assertIsNotNone(session.preview(data["revision"]))
            session.status("look/b")
            self.release.set()
            session.worker.result(2)
            data = session.status()
            self.assertEqual(data["state"], "VIEWFINDER")
            self.assertEqual(data["look"], "b")
            self.assertEqual(data["saving"], 0)
        finally:
            self.release.set()
            session.close()

    def test_gallery_refresh_keeps_current_photo(self):
        old = Path("earlier.jpg")
        album = {old.name: old}
        self.app.photos = lambda: album
        self.hold_first()
        self.assertEqual(self.step(Event.GALLERY).photo, old)
        self.release.set()
        new = self.app.worker.result(2)
        album[new.name] = new
        snap = self.step()
        self.assertEqual(snap.state, State.GALLERY)
        self.assertEqual(snap.photo_count, 2)
        self.assertEqual(snap.photo, old)
        self.assertEqual(self.step(Event.ENCODER_CCW).photo, new)

    def test_failed_write_during_next_exposure_does_not_drop_second_frame(self):
        expose = Signal()
        self.addCleanup(expose.set)

        def capture():
            if self.camera.capture_still.call_count == 2:
                expose.wait(3)
            return "frame"

        def develop(*args, **kwargs):
            if not self.started.is_set():
                self.started.set()
                self.release.wait(3)
                raise OSError("write failed")
            return Path("ok.jpg")

        self.camera.capture_still.side_effect = capture
        with patch.object(self.app, "_develop", side_effect=develop):
            self.hold_first()
            first = self.app.worker
            self.step(Event.SHUTTER)
            self.release.set()
            self.assertIsNone(first.result(2))
            self.assertEqual(self.step().state, State.CAPTURING)
            expose.set()
            self.assertEqual(self.app.worker.result(2), Path("ok.jpg"))
            snap = self.step()
            self.assertEqual(snap.state, State.ERROR)
            self.assertEqual(snap.error, "write failed")
            self.assertEqual(snap.latest, Path("ok.jpg"))
            self.assertEqual(snap.saving, 0)
            self.assertTrue(self.step(Event.BACK).can_shoot)

    def test_shutdown_drains_both_writes(self):
        self.hold_first()
        self.step(Event.SHUTTER)
        self.release.set()
        self.app.close()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.app.worker.result(), Path("frame2.jpg"))
        self.camera.end_preview.assert_called_once()
