import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from grain import camera_test
from grain.browser import BrowserCamera
from grain.camera_test import LOOKS
from grain.fsm import StateMachine, State
from grain.menu import MenuOption as Option
from grain.settings import SettingsStore


class SettingsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "grain" / "settings.json"
        self.store = SettingsStore(LOOKS, self.path)
        self.machine = StateMachine(len(LOOKS))
        self.store.load(self.machine)

    def test_round_trip(self):
        self.store.save_if_changed(self.machine)
        self.assertFalse(self.path.exists())
        for option in self.machine.settings:
            self.machine.cycle_setting(option)
        self.machine.current_state = State.MENU
        self.store.save_if_changed(self.machine)
        fresh = StateMachine(len(LOOKS))
        SettingsStore(LOOKS[::-1], self.path).load(fresh)
        self.assertEqual(fresh.selected_preset_index, len(LOOKS) - 1)
        self.assertEqual(fresh.settings, self.machine.settings)
        self.assertEqual(fresh.current_state, State.VIEWFINDER)

    def test_invalid_preferences(self):
        self.path.parent.mkdir()
        self.path.write_text("{")
        with self.assertLogs(level="WARNING"):
            self.store.load(self.machine)
        self.path.write_text(json.dumps(dict(preset="gone", GRID=True, TIMER=True,
                                            ASPECT=[0, 0], ISO=123, unknown=1)))
        self.store.load(self.machine)
        self.assertTrue(self.machine.settings[Option.GRID])
        self.assertEqual(self.machine.settings[Option.TIMER], 0)
        self.assertEqual(self.machine.settings[Option.ASPECT], (4, 3))
        self.assertEqual(self.machine.settings[Option.ISO], "Auto")
        self.assertEqual(self.machine.selected_preset_index, 0)

    def test_failed_replace_keeps_old_file_and_retries(self):
        self.machine.cycle_setting(Option.DATE)
        self.store.save_if_changed(self.machine)
        original = self.path.read_bytes()
        self.machine.cycle_setting(Option.GRID)
        with patch.object(Path, "replace", side_effect=OSError), self.assertLogs(level="WARNING"):
            self.store.save_if_changed(self.machine)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.store.save_if_changed(self.machine)
        self.assertTrue(json.loads(self.path.read_text())["GRID"])

    def test_browser_to_desktop_and_back(self):
        session = BrowserCamera(Mock(), {}, dict, self.store)
        session.status("look/raw")
        session.status("ENCODER_HOLD")
        session.status("ENCODER_PRESS")
        desktop = SettingsStore(LOOKS, self.path)
        desktop.load(self.machine)
        self.assertEqual(LOOKS[self.machine.selected_preset_index], "raw")
        self.assertEqual(self.machine.settings[Option.EXPOSURE], 0.5)
        camera = Mock()
        camera.capture.return_value = np.zeros((240, 320, 3), np.uint8)
        args = SimpleNamespace(arducam=False, size=(320, 240), scale=1)
        with patch.object(camera_test.cv2, "imshow"), patch.object(
            camera_test.cv2, "waitKey", side_effect=[ord("g"), ord("q")]
        ), patch.object(camera_test.cv2, "getWindowProperty", return_value=1):
            camera_test.run_preview(camera, self.machine, [None]*len(LOOKS), args, desktop)
        restarted = BrowserCamera(Mock(), {}, dict, SettingsStore(LOOKS, self.path))
        self.assertTrue(restarted.machine.settings[Option.GRID])
        self.assertEqual(restarted.status()["look"], "raw")
