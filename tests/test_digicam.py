import unittest

import numpy as np

from grain.processing.pipeline import process
from grain.preset import load_preset


class DigicamTests(unittest.TestCase):
    def test_camera_presets(self):
        frame = np.full((80, 100, 3), 128, np.uint8)
        for name in ("sony-cyber-shot", "modern-digicam"):
            settings = load_preset(name)
            self.assertEqual(settings["pipeline"], "digicam")
            np.testing.assert_array_equal(process(frame, settings, 7), process(frame, settings, 7))

    def test_white_point(self):
        frame = np.full((2, 2, 3), 255, np.uint8)
        self.assertEqual(process(frame, {"pipeline": "digicam"}).min(), 255)
        self.assertLess(process(frame, {"pipeline": "film"}).max(), 255)

    def test_sharpening(self):
        frame = np.full((32, 32, 3), 80, np.uint8)
        frame[:, 16:] = 160
        result = process(frame, {"pipeline": "digicam", "sharpening": 0.6})
        self.assertLess(result[0, 15, 0], 80)
        self.assertGreater(result[0, 16, 0], 160)

    def test_shadow_noise(self):
        frame = np.full((128, 128, 3), 50, np.uint8)
        frame[64:] = 200
        result = process(frame, {"pipeline": "digicam", "grain": 0.05}, 13)
        self.assertGreater(result[:64].std(), 2 * result[64:].std())

    def test_denoise_reduces_noise_and_preserves_edge(self):
        frame = np.full((128, 128, 3), 50, np.uint8)
        frame[:, 64:] = 200
        settings = {"pipeline": "digicam", "grain": 0.05}
        noisy = process(frame, settings, 42)
        quiet = process(frame, dict(settings, denoise=0.8), 42)
        self.assertLess(quiet[:, :60].std(), noisy[:, :60].std())
        self.assertGreater(quiet[:, 64].mean() - quiet[:, 63].mean(), 140)

    def test_noise_before_white_balance(self):
        settings = {"pipeline": "digicam", "white_balance": [0, 1, 1], "grain": 0.05}
        frame = np.full((64, 64, 3), 100, np.uint8)
        output = process(frame, settings, 5)
        self.assertEqual(output[..., 0].max(), 0)
        self.assertGreater(output[..., 1].std(), 0)
