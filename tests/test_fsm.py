import unittest

from grain.core.fsm import Event, PreviewMode, State, StateMachine


class StateMachineTests(unittest.TestCase):
    def test_transitions(self):
        transitions = {
            State.VIEWFINDER: {
                Event.SHUTTER: State.CAPTURING,
                Event.GALLERY: State.GALLERY,
                Event.ENCODER_HOLD: State.MENU,
            },
            State.CAPTURING: {
                Event.FRAME_READY: State.VIEWFINDER,
                Event.CAPTURE_FAILED: State.ERROR,
            },
            State.REVIEW: {
                Event.BACK: State.VIEWFINDER,
                Event.REVIEW_TIMEOUT: State.VIEWFINDER,
                Event.SHUTTER: State.CAPTURING,
                Event.GALLERY: State.GALLERY,
            },
            State.GALLERY: {
                Event.BACK: State.VIEWFINDER,
                Event.SHUTTER: State.CAPTURING,
            },
            State.MENU: {
                Event.BACK: State.VIEWFINDER,
                Event.SHUTTER: State.CAPTURING,
                Event.GALLERY: State.GALLERY,
                Event.POWER_OFF: State.SHUTDOWN,
            },
            State.ERROR: {
                Event.ERROR_ACKNOWLEDGED: State.VIEWFINDER,
                Event.FATAL_ERROR: State.SHUTDOWN,
            },
            State.SHUTDOWN: {},
        }
        transitions[State.VIEWFINDER][Event.CAPTURE_SUCCESS] = State.REVIEW
        for state in (State.VIEWFINDER, State.GALLERY, State.MENU, State.REVIEW):
            transitions[state][Event.CAPTURE_FAILED] = State.ERROR
        for state in (State.VIEWFINDER, State.GALLERY, State.MENU, State.REVIEW, State.ERROR):
            transitions[state][Event.IDLE_TIMEOUT] = State.SHUTDOWN
        for state in State:
            transitions[state][Event.STOP] = State.SHUTDOWN
            for event in Event:
                with self.subTest(state=state, event=event):
                    machine = StateMachine(preset_count=5)
                    machine.current_state = state
                    machine.handle_event(event)
                    self.assertEqual(machine.current_state, transitions[state].get(event, state))

    def test_duplicate_shutter_preserves_snapshot(self):
        machine = StateMachine(preset_count=5)
        machine.selected_preset_index = 2
        machine.handle_event(Event.SHUTTER)
        machine.selected_preset_index = 3
        machine.handle_event(Event.SHUTTER)
        self.assertEqual(machine.capture_preset_index, 2)

    def test_independent_toggles(self):
        machine = StateMachine(preset_count=5)
        machine.handle_event(Event.ENCODER_PRESS)
        machine.handle_event(Event.GALLERY)
        machine.handle_event(Event.ENCODER_PRESS)
        self.assertTrue(machine.show_photo_details)
        self.assertEqual(machine.preview_mode, PreviewMode.FILTERED)
        machine.handle_event(Event.ENCODER_PRESS)
        self.assertFalse(machine.show_photo_details)
        machine.handle_event(Event.BACK)
        machine.handle_event(Event.ENCODER_PRESS)
        self.assertEqual(machine.preview_mode, PreviewMode.UNFILTERED)

    def test_preset_wraparound(self):
        machine = StateMachine(preset_count=5)
        for event, indices in (
            (Event.ENCODER_CW, [1, 2, 3, 4, 0]),
            (Event.ENCODER_CCW, [4, 3, 2, 1, 0]),
        ):
            for index in indices:
                machine.handle_event(event)
                self.assertEqual(machine.selected_preset_index, index)

    def test_rotation_only_changes_presets_in_viewfinder(self):
        for state in State:
            if state == State.VIEWFINDER:
                continue
            for event in (Event.ENCODER_CW, Event.ENCODER_CCW):
                with self.subTest(state=state, event=event):
                    machine = StateMachine(preset_count=5)
                    machine.current_state = state
                    machine.handle_event(event)
                    self.assertEqual(machine.selected_preset_index, 0)

    def test_nonpositive_preset_count(self):
        for count in (0, -1):
            with self.assertRaises(ValueError):
                StateMachine(preset_count=count)

    def test_gallery_navigation(self):
        for count, expected in ((0, [0, 0, 0]), (1, [0, 0, 0]), (5, [4, 0, 1])):
            with self.subTest(count=count):
                machine = StateMachine(preset_count=5)
                machine.photo_count = count
                machine.handle_event(Event.GALLERY)
                for event, index in zip(
                    (Event.ENCODER_CCW, Event.ENCODER_CW, Event.ENCODER_CW), expected
                ):
                    machine.handle_event(event)
                    self.assertEqual(machine.selected_photo_index, index)

    def test_gallery_resets_selection_only_on_entry(self):
        machine = StateMachine(preset_count=5)
        machine.photo_count = 5
        machine.handle_event(Event.GALLERY)
        machine.handle_event(Event.ENCODER_CW)
        machine.handle_event(Event.GALLERY)
        self.assertEqual(machine.selected_photo_index, 1)
        machine.handle_event(Event.BACK)
        machine.handle_event(Event.GALLERY)
        self.assertEqual(machine.selected_photo_index, 0)
