import unittest

import numpy as np

from grain.preset import load_preset
from grain.processing.film import tone_table
from grain.processing.noise import _preview_fields
from grain.processing.pipeline import process


class ProcessingTests(unittest.TestCase):
    def test_raw_reuses_input(self):
        frame = np.arange(256, dtype=np.uint8).reshape(8, 32, 1).repeat(3, axis=2)
        self.assertIs(process(frame, load_preset("raw")), frame)

    def test_tone_curve_tracks_values(self):
        settings = {"curve": [0, 0.5, 1]}
        table = tone_table(settings)
        self.assertIs(table, tone_table(settings))
        self.assertFalse(table.flags.writeable)
        settings["curve"][1] = 0.3
        self.assertFalse(np.array_equal(table, tone_table(settings)))

    def test_preview_noise_matches_fresh_render_for_changing_scenes(self):
        for name in ("tungsten-800", "modern-digicam"):
            settings = load_preset(name)
            dark = np.full((80, 100, 3), 40, np.uint8)
            bright = np.full_like(dark, 200)
            process(dark, settings, 42)
            hits = _preview_fields.cache_info().hits
            cached = process(bright, settings, 42)
            self.assertEqual(_preview_fields.cache_info().hits, hits + 1)
            _preview_fields.cache_clear()
            np.testing.assert_array_equal(cached, process(bright, settings, 42))
            self.assertFalse(np.array_equal(cached, process(bright, settings, 43)))
            self.assertFalse(np.array_equal(process(dark, settings), process(dark, settings)))

    def test_large_frames_do_not_enter_noise_cache(self):
        frame = np.full((241, 320, 3), 120, np.uint8)
        before = _preview_fields.cache_info()
        process(frame, load_preset("cinematic-dream"), seed=42)
        self.assertEqual(before, _preview_fields.cache_info())
