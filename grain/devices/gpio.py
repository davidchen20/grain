"""Active-low camera controls using BCM pin numbers and internal pull-ups."""

from contextlib import ExitStack
from threading import Lock
from time import monotonic

from ..core.fsm import Event


class GPIOControls:
    def __init__(self, post, *, hold_time=0.6, pin_factory=None):
        try:
            from gpiozero import Button, RotaryEncoder
        except ImportError as error:
            raise RuntimeError("--gpio requires GPIO Zero. Install python3-gpiozero on the Pi.") from error

        self._post = post
        self._hold_time = hold_time
        self._pressed_at = None
        self._press_lock = Lock()
        self._closed = False

        # Unwind already-open pins if a later device fails to initialize.
        with ExitStack() as devices:
            encoder = devices.enter_context(RotaryEncoder(17, 27, max_steps=0,
                                                          pin_factory=pin_factory))
            encoder.when_rotated_clockwise = lambda: self._emit(Event.ENCODER_CW)
            encoder.when_rotated_counter_clockwise = lambda: self._emit(Event.ENCODER_CCW)

            def button(pin):
                return devices.enter_context(Button(pin, pull_up=True, bounce_time=0.02,
                                                    hold_time=hold_time, pin_factory=pin_factory))

            push = button(22)
            push.when_pressed = self._press
            push.when_held = self._hold
            push.when_released = self._release
            button(23).when_pressed = lambda: self._emit(Event.SHUTTER)
            button(24).when_pressed = lambda: self._emit(Event.GALLERY)
            button(25).when_pressed = lambda: self._emit(Event.BACK)
            self._devices = devices.pop_all()

    def _emit(self, event):
        if not self._closed:
            self._post(event)

    def _press(self):
        with self._press_lock:
            self._pressed_at = monotonic()

    def _hold(self):
        # GPIO Zero runs hold callbacks on a separate thread from edge callbacks.
        with self._press_lock:
            if self._pressed_at is not None:
                self._pressed_at = None
                self._emit(Event.ENCODER_HOLD)

    def _release(self):
        with self._press_lock:
            if self._pressed_at is not None:
                elapsed = monotonic() - self._pressed_at
                self._pressed_at = None
                self._emit(Event.ENCODER_HOLD if elapsed >= self._hold_time else Event.ENCODER_PRESS)

    def close(self):
        self._closed = True
        self._devices.close()
