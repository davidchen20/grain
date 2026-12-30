import unittest

import numpy as np

from grain.processing.film import add_grain, response, scatter, tone_and_grade, tone_table
from grain.processing.pipeline import process
from grain.preset import load_preset


class FilmTests(unittest.TestCase):
    def test_presets_repeat(self):
        frame = np.random.default_rng(1).integers(256, size=(140, 90, 3), dtype=np.uint8)
        for name in ("tungsten-800", "cinematic-dream"):
            settings = load_preset(name)
            output = process(frame, settings, 42)
            np.testing.assert_array_equal(output, process(frame, settings, 42))
            self.assertEqual(output.dtype, np.uint8)
            self.assertEqual(output.shape, frame.shape)

    def test_curve_plateau(self):
        points = [0.01, 0.18, 0.18, 0.86, 0.97]
        values = response(np.linspace(0, 1, 1001), points)
        np.testing.assert_allclose(values[::250], points)
        self.assertTrue((np.diff(values) >= -1e-7).all())

    def test_neon_and_threshold(self):
        image = np.zeros((100, 100, 3), np.float32)
        image[:, 50:, 0] = 1
        scatter(image, {"halation": 0.6})
        r, g, b = image[50, 49]
        self.assertGreater(r, g)
        self.assertGreater(g, b)
        self.assertEqual(image[50, 0, 0], 0)
        dark = np.full_like(image, 0.5)
        scatter(dark, {"halation": 1, "bloom": 1})
        np.testing.assert_array_equal(dark, 0.5)

    def test_hue_controls(self):
        block = np.array([[[0.5, 0, 0], [0, 0.5, 0]]], np.float32)
        tone_and_grade(block, {"color_saturation": {"green": 0}}, tone_table({}))
        self.assertEqual(block[0, 0, 1], 0)
        self.assertGreater(block[0, 0, 0], 0.7)
        self.assertAlmostEqual(float(np.ptp(block[0, 1])), 0)

    def test_grain_correlation_and_luminance(self):
        image = np.full((200, 200, 3), 0.5, np.float32)
        image[:100] = 0.95
        add_grain(image, {"grain": 0.03}, 7)
        mid = image[100:, :, 0]
        self.assertGreater(mid.std(), image[:100, :, 0].std())
        self.assertGreater(np.corrcoef(mid[:, 1:].ravel(), mid[:, :-1].ravel())[0, 1], 0.15)

    def test_grain_before_final_color_grading(self):
        settings = {"pipeline": "film", "grain": 0.05, "grain_chroma": 1, "saturation": 0}
        frame = np.full((64, 64, 3), 100, np.uint8)
        output = process(frame, settings, 5)
        np.testing.assert_array_equal(output[..., 0], output[..., 2])
        self.assertGreater(output[..., 1].std(), 0)

    def test_print_softness(self):
        frame = np.zeros((256, 256, 3), np.uint8)
        frame[:, ::2] = 255
        settings = {"pipeline": "film"}
        sharp = process(frame, settings)
        soft = process(frame, dict(settings, print_softness=0.003))
        self.assertLess(soft.std(), sharp.std())
