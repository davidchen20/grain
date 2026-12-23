import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


from grain import camera_test as app
from grain.app import CameraApp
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

    def test_timer_capture_and_review(self):
        self.machine.settings[MenuOption.TIMER] = 2
        camera = Mock()
        controller = CameraApp({"look": "preset"}, camera=camera, machine=self.machine, now=0)
        self.addCleanup(controller.close)
        with patch("grain.app.save_capture", return_value=("test.jpg", None)) as save:
            controller.post(Event.SHUTTER)
            self.assertEqual(controller.step(0).countdown, 2)
            controller.post(Event.SHUTTER)
            self.assertEqual(controller.step(1).countdown, 1)
            camera.capture_still.assert_not_called()
            controller.step(2)
            controller.worker.result(timeout=3)
            save.assert_called_once()
            self.assertEqual(save.call_args.args[1:3], ((4, 3), "preset"))
            self.assertEqual(controller.step(3).state, State.REVIEW)
            self.assertEqual(controller.step(5).state, State.REVIEW)
            self.assertEqual(controller.step(6).state, State.VIEWFINDER)

    def test_idle(self):
        camera = Mock()
        args = SimpleNamespace(size=(320, 240), scale=1, arducam=False)
        with patch.object(app, "monotonic", side_effect=[0, 300]):
            app.run_preview(camera, self.machine, ["preset"], args)
        self.assertEqual(self.machine.current_state, State.SHUTDOWN)
        camera.end_preview.assert_called_once()
