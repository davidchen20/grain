import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from grain.core.app import CameraApp
from grain.devices.camera import SimulatedCamera
from grain.camera_test import run_preview
from grain.ui.display import DesktopDisplay, ST7789Display
from grain.core.fsm import State


class DisplayTests(unittest.TestCase):
    @patch("grain.ui.display.cv2.namedWindow")
    @patch("grain.ui.display.cv2.imshow")
    def test_integer_scale(self, show, window):
        frame = np.zeros((240, 320, 3), np.uint8)
        DesktopDisplay().show(frame)
        self.assertIs(show.call_args.args[1], frame)
        DesktopDisplay(3).show(frame)
        self.assertEqual(show.call_args.args[1].shape, (720, 960, 3))

    @patch("grain.ui.display.sleep")
    def test_landscape_spi(self, sleep):
        gpio, spi = MagicMock(), MagicMock()
        with patch.dict(sys.modules, gpiozero=gpio, spidev=spi):
            display = ST7789Display()
        device = spi.SpiDev.return_value
        self.assertEqual(device.max_speed_hz, 8_000_000)
        self.assertTrue(device.no_cs)
        self.assertEqual([c.args[0] for c in gpio.DigitalOutputDevice.call_args_list], [16, 5, 6])
        device.writebytes2.assert_any_call(b"\x60")
        frame = np.zeros((240, 320, 3), np.uint8)
        frame[0, :3] = [[0, 0, 255], [0, 255, 0], [255, 0, 0]]
        display.show(frame)
        data = device.writebytes2.call_args.args[0]
        self.assertEqual(len(data), 153600)
        self.assertEqual(bytes(data[:6]), bytes.fromhex("f800 07e0 001f"))
        display.close()
        device.close.assert_called_once()

    def test_simulated_session(self):
        camera = SimulatedCamera()
        camera.start_preview()
        display = Mock()
        app = CameraApp({"raw": None}, camera=camera, webcam=True, display=display,
                        list_photos=dict)
        self.addCleanup(app.close)
        states = []

        def poll(delay):
            state = app.snapshot().state
            states.append(state)
            if state == State.CAPTURING:
                app.worker.result(timeout=3)
            return ord("mbabf_bc_bq"[len(states)-1])

        display.poll.side_effect = poll
        with patch("grain.core.app.save_capture", return_value=("shot.jpg", None)) as save, \
                patch("grain.camera_test.load_photo", return_value=np.zeros((240, 320, 3), np.uint8)):
            run_preview(app, display)
        self.assertEqual(save.call_args.args[0].shape, (960, 1280, 3))
        self.assertEqual(set(states), set(State) - {State.SHUTDOWN})
        for call in display.show.call_args_list:
            self.assertEqual(call.args[0].shape, (240, 320, 3))
        app.close()
        display.close.assert_called_once()
