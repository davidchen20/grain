from datetime import date
import tempfile
import unittest
from itertools import product
from pathlib import Path

import cv2
import numpy as np

from grain.__main__ import main
from grain.devices.camera import FileCamera
from grain.processing.framing import instant_frame, square_crop
from grain.processing.pipeline import glow, process
from grain.preset import PRESETS, load_preset
from grain.storage import save_jpeg


class GrainTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rgb = np.random.default_rng(0).integers(256, size=(160, 80, 3), dtype=np.uint8)

    def test_neutral(self):
        np.testing.assert_array_equal(process(self.rgb, load_preset("neutral")), self.rgb)

    def test_grain(self):
        preset = load_preset("modern-digicam")
        result = process(self.rgb, preset, 42)
        np.testing.assert_array_equal(result, process(self.rgb, preset, 42))
        self.assertFalse(np.array_equal(result, process(self.rgb, preset, 43)))

    def test_monochrome(self):
        result = process(self.rgb, load_preset("polaroid-bw"))
        np.testing.assert_array_equal(result[..., 0], result[..., 2])

    def test_custom_lut(self):
        rows = [f"{b} {g} {r}" for b, g, r in product(range(2), repeat=3)]
        (self.root / "swap.cube").write_text("LUT_3D_SIZE 2\n" + "\n".join(rows))
        preset = self.root / "swap.json"
        preset.write_text('{"lut":"swap.cube"}')
        result = process(self.rgb, load_preset(preset))
        np.testing.assert_array_equal(result, self.rgb[..., ::-1])

    def test_invalid_presets(self):
        path = self.root / "bad.json"
        for data in ['{"grain":-1}', '{"contrast":NaN}', '{"typo":1}', '{"curve":[]}']:
            path.write_text(data)
            with self.assertRaises(ValueError):
                load_preset(path)

    def test_cli(self):
        source = self.root / "red.png"
        target = self.root / "out" / "red.jpg"
        cv2.imwrite(str(source), np.full_like(self.rgb, [0, 0, 255]))
        main(["-i", str(source), "-o", str(target), "-p", "neutral"])
        result = FileCamera(target).capture()
        self.assertEqual(result.shape, self.rgb.shape)
        self.assertGreater(result[..., 0].min(), 250)
        with self.assertRaises(FileExistsError):
            save_jpeg(target, self.rgb, 95)

    def test_classic_diffusion(self):
        settings = dict(bloom=0.8, bloom_radius=0.025, bloom_threshold=0.55,
                        bloom_softness=1.2, halation=0.5, halation_radius=0.008)
        rgb = np.full((256, 256, 3), 0.4, np.float32)
        np.testing.assert_array_equal(glow(rgb, settings), rgb)
        rgb[:, 128:] = 0.7
        result = glow(rgb, settings)
        self.assertGreater(result[128, 127, 0], result[128, 127, 2])
        self.assertGreater(result[128, 110, 2], 0.4)
        np.testing.assert_array_equal(glow(rgb, dict(settings, bloom_threshold=0.8)), rgb)
        softer = glow(rgb, dict(settings, bloom_softness=0.6))
        self.assertGreater(softer[128, 127, 0], result[128, 127, 0])

    def test_invalid_glow_controls(self):
        path = self.root / "invalid.json"
        for key in ("bloom_threshold", "bloom_radius", "halation_radius", "bloom_softness"):
            path.write_text('{"%s": -1}' % key)
            with self.assertRaises(ValueError):
                load_preset(path)

    def test_instant_presets(self):
        names = {path.stem for path in PRESETS.glob("polaroid*.json")}
        self.assertTrue({"polaroid", "polaroid-expired", "polaroid-bw"} <= names)
        for name in names:
            settings = load_preset(name)
            result = process(self.rgb, settings, 42)
            self.assertEqual(result.shape, self.rgb.shape)
            np.testing.assert_array_equal(result, process(self.rgb, settings, 42))
            if name == "polaroid-bw":
                np.testing.assert_array_equal(result[..., 0], result[..., 2])

    def test_instant_frame(self):
        for source in (self.rgb, self.rgb.transpose(1, 0, 2)):
            square = square_crop(source)
            np.testing.assert_array_equal(square, source[40:120] if len(source) == 160 else source[:, 40:120])
            plain = instant_frame(square, seed=42)
            dated = instant_frame(square, date(2026, 12, 19), 42)
            self.assertEqual(plain.shape, (106, 92, 3))
            np.testing.assert_array_equal(plain[:86], dated[:86])
            np.testing.assert_array_equal(dated[6:86, 6:86], square)
            self.assertFalse(np.array_equal(plain[86:], dated[86:]))

    def test_frame_with_neutral(self):
        source = self.root / "source.png"
        target = self.root / "print.jpg"
        cv2.imwrite(str(source), self.rgb)
        main(["-i", str(source), "-o", str(target), "-p", "neutral",
              "--frame", "instant", "--date", "2026-12-19"])
        self.assertEqual(FileCamera(target).capture().shape, (106, 92, 3))

    def test_digicam_presets(self):
        modern = load_preset("modern-digicam")
        self.assertEqual(modern, load_preset("nostalgia-400"))
        sony = load_preset("sony-cyber-shot")
        self.assertFalse(np.array_equal(process(self.rgb, modern, 42), process(self.rgb, sony, 42)))
