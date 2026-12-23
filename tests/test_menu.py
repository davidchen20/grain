import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from grain import camera_test as app
from grain.fsm import Event, State, StateMachine, PreviewMode
from grain.menu import MENU, MenuOption


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.machine = StateMachine(5)
        self.machine.handle_event(Event.ENCODER_HOLD)

    def test_cycle_all_settings(self):
        m = self.machine
        for item in MENU:
            self.assertIs(MENU[m.selected_menu_index], item)
            self.assertEqual(app.draw_menu(m.selected_menu_index, m.settings, "3 GiB free").shape,
                             (240, 320, 3))
            for expected in item.choices[1:] + item.choices[:1]:
                m.handle_event(Event.ENCODER_PRESS)
                self.assertEqual(m.settings[item], expected)
            m.handle_event(Event.ENCODER_CW)
        self.assertEqual(m.selected_menu_index, 0)
        m.handle_event(Event.ENCODER_CCW)
        m.handle_event(Event.ENCODER_PRESS)
        self.assertEqual(m.current_state, State.SHUTDOWN)

    def test_preview_shared(self):
        m = self.machine
        m.selected_menu_index = MENU.index(MenuOption.EFFECTS)
        m.handle_event(Event.ENCODER_PRESS)
        m.handle_event(Event.BACK)
        self.assertEqual(m.preview_mode, PreviewMode.FILTERED)
        m.handle_event(Event.ENCODER_PRESS)
        self.assertFalse(m.settings[MenuOption.EFFECTS])

    def simulate(self, keys, times):
        camera = Mock()
        camera.capture.return_value = np.zeros((240, 320, 3), np.uint8)
        args = SimpleNamespace(size=(320, 240), scale=1, arducam=False)
        with patch.object(app.cv2, "imshow"), patch.object(app.cv2, "waitKey", side_effect=keys), \
                patch.object(app.cv2, "getWindowProperty", return_value=1), \
                patch.object(app, "monotonic", side_effect=times), \
                patch.object(app, "save_capture", return_value=("test.jpg", camera.capture.return_value)) as save:
            app.run_preview(camera, self.machine, ["preset"], args)
        return save

    def test_timer_capture_and_review(self):
        self.machine.settings[MenuOption.TIMER] = 2
        save = self.simulate([ord("c"), 255, 255, ord("q")], [0, 0, 0, 1, 2, 2, 3, 5, 5])
        save.assert_called_once()
        self.assertEqual(save.call_args.args[1:3], ((4, 3), "preset"))
        self.assertEqual(self.machine.current_state, State.VIEWFINDER)

    def test_idle(self):
        self.simulate([], [0, 300])
        self.assertEqual(self.machine.current_state, State.SHUTDOWN)
