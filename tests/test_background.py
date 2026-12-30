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
        self.assertEqual(snap.photo, Path("frame1.jpg"))
        self.assertEqual(snap.latest, Path("frame2.jpg"))
        self.assertEqual(snap.review_look, "a")
        first_deadline = self.app.review_until
        snap = self.app.step(first_deadline)
        self.assertEqual(snap.photo, Path("frame2.jpg"))
        self.assertEqual(snap.review_look, "b")
        self.assertEqual(self.app.review_until, first_deadline + 3)
        self.assertEqual(self.app.step(first_deadline + 3).state, State.VIEWFINDER)
        self.assertTrue(snap.can_shoot)

    def test_browser_keeps_current_review_when_next_save_finishes(self):
        session = BrowserCamera(self.camera, self.presets, dict)
        second_started = Signal()
        second_release = Signal()

        def save(frame, *args, **kwargs):
            if frame == "frame1":
                self.started.set()
                self.release.wait(3)
            else:
                second_started.set()
                second_release.wait(3)
            return Path(frame + ".jpg"), None

        try:
            with patch("grain.core.app.save_capture", side_effect=save):
                session.status("SHUTTER")
                self.assertTrue(self.started.wait(2))
                self.assertEqual(session.status()["saving"], 1)
                session.status("SHUTTER")
                self.release.set()
                self.assertTrue(second_started.wait(2))
                first = session.status()
                self.assertEqual(first["photo"], "frame1.jpg")
                self.assertEqual(first["saving"], 1)
                deadline = session.review_until
                second_release.set()
                session.worker.result(2)
                data = session.status()
                self.assertEqual(data["photo"], "frame1.jpg")
                self.assertEqual(data["latest"], "frame2.jpg")
                self.assertEqual(session.review_until, deadline)
                self.assertEqual(session.status("BACK")["photo"], "frame2.jpg")
                self.assertEqual(session.status("BACK")["state"], "VIEWFINDER")
        finally:
            self.release.set()
            second_release.set()
            session.close()

    def test_gallery_cancels_queued_reviews(self):
        self.app.photos = dict
        self.hold_first()
        self.step(Event.SHUTTER)
        self.release.set()
        self.app.worker.result(2)
        self.assertEqual(self.step().photo, Path("frame1.jpg"))
        self.assertEqual(self.step(Event.GALLERY).state, State.GALLERY)
        self.assertEqual(self.step(Event.BACK).state, State.VIEWFINDER)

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
