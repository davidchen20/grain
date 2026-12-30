from queue import SimpleQueue
from unittest import TestCase, skipIf
from unittest.mock import patch

from grain.core.app import CameraApp
from grain.core.fsm import Event, State
from grain.devices.gpio import GPIOControls

try:
    from gpiozero.pins.mock import MockFactory
except ImportError:
    MockFactory = None


@skipIf(MockFactory is None, "Install gpiozero to run simulated pin tests")
class GPIOTests(TestCase):
    def setUp(self):
        self.factory = MockFactory()
        self.events = SimpleQueue()
        self.controls = GPIOControls(self.events.put, hold_time=0.1, pin_factory=self.factory)
        self.addCleanup(self.controls.close)

    def tap(self, number):
        pin = self.factory.pin(number)
        pin.drive_low()
        pin.drive_high()

    def test_buttons(self):
        for pin, expected in ((23, Event.SHUTTER), (24, Event.GALLERY), (25, Event.BACK)):
            self.tap(pin)
            self.assertEqual(self.events.get_nowait(), expected)
        self.assertTrue(self.events.empty())

    def test_short_press_fires_only_on_release(self):
        pin = self.factory.pin(22)
        pin.drive_low()
        self.assertTrue(self.events.empty())
        pin.drive_high()
        self.assertEqual(self.events.get_nowait(), Event.ENCODER_PRESS)
        self.assertTrue(self.events.empty())

    def test_hold_fires_before_release_and_suppresses_press(self):
        pin = self.factory.pin(22)
        pin.drive_low()
        self.assertEqual(self.events.get(timeout=2), Event.ENCODER_HOLD)
        pin.drive_high()
        self.assertTrue(self.events.empty())

    def test_release_before_delayed_hold_callback(self):
        with patch("grain.devices.gpio.monotonic", side_effect=[1, 1.2]):
            self.tap(22)
        self.assertEqual(self.events.get_nowait(), Event.ENCODER_HOLD)
        self.assertTrue(self.events.empty())

    def test_both_directions_and_partial_turn(self):
        a, b = self.factory.pin(17), self.factory.pin(27)
        a.drive_low()
        a.drive_high()
        self.assertTrue(self.events.empty())
        for first, second, expected in ((a, b, Event.ENCODER_CW), (b, a, Event.ENCODER_CCW)):
            first.drive_low()
            second.drive_low()
            first.drive_high()
            second.drive_high()
            self.assertEqual(self.events.get_nowait(), expected)
        self.assertTrue(self.events.empty())

    def test_controller_and_pin_release(self):
        self.controls.close()
        app = CameraApp(("a", "b"), now=0, list_photos=dict)
        self.addCleanup(app.close)
        app.gpio = GPIOControls(app.post, pin_factory=self.factory)
        self.tap(24)
        self.assertEqual(app.snapshot().state, State.VIEWFINDER)
        self.assertEqual(app.step(1).state, State.GALLERY)
        self.tap(25)
        self.assertEqual(app.step(2).state, State.VIEWFINDER)
        app.close()
        replacement = GPIOControls(self.events.put, pin_factory=self.factory)
        replacement.close()
