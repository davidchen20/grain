import unittest
from unittest.mock import patch

import numpy as np

from grain.camera_test import develop_print, print_preview, render, save_capture
from grain.preset import load_preset


class ViewfinderTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((240, 360, 3), 120, np.uint8)
        self.size = (320, 240)

    @patch("grain.camera_test.save_jpeg")
    def test_still_keeps_every_pixel_inside_center_crop(self, save):
        frame = np.arange(360 * 640 * 3, dtype=np.uint8).reshape(360, 640, 3)
        _, photo = save_capture(frame, self.size, {}, still=True)
        np.testing.assert_array_equal(photo, frame[:, 80:560])
        self.assertTrue(np.shares_memory(photo, frame))

    @patch("grain.camera_test.save_jpeg")
    def test_instant_print(self, save):
        for name in ("polaroid", "polaroid-bw"):
            settings = load_preset(name)
            live = render(self.frame, self.size, settings, "", True, instant=True)
            self.assertTrue((live[:, :40] == 16).all())
            _, photo = save_capture(self.frame, self.size, settings, True)
            self.assertEqual(photo.shape, (318, 276, 3))
            self.assertIs(save.call_args.args[1], photo)
            preview = print_preview(photo, self.size)
            start = develop_print(preview, self.size, 0)
            end = develop_print(preview, self.size, 1.5)
            self.assertEqual(end.shape, live.shape)
            self.assertFalse(np.array_equal(start, end))

    @patch("grain.camera_test.save_jpeg")
    def test_raw_capture(self, save):
        _, photo = save_capture(self.frame, self.size, None)
        np.testing.assert_array_equal(photo, self.frame[:, 20:340])

    @patch("grain.camera_test.save_jpeg")
    def test_automatic_date_inside_photo(self, save):
        _, photo = save_capture(self.frame, self.size, None, instant=True)
        square = photo[18:258, 18:258]
        stamp = square[-18:, -54:]
        self.assertTrue((stamp[..., 0] > stamp[..., 1] + 60).any())
        self.assertLess(stamp[..., 0].max(), 200)
        self.assertTrue((square[:-24] == 120).all())
        self.assertTrue((photo[258:, :, 1] > 230).all())
        self.assertTrue((self.frame == 120).all())
