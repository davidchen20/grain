from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from grain.__main__ import main
from grain.preset import PRESETS
from grain.processing.pipeline import process


class CompareTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "sheets"

    def compare(self, source):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            main(["compare", "-i", str(source), "-o", str(self.out), "--seed", "7"])

    def test_single_file_all_presets_repeatable_no_overwrite(self):
        source = self.root / "scene.png"
        cv2.imwrite(str(source), np.full((480, 800, 3), (10, 50, 200), np.uint8))
        before = source.read_bytes()
        with patch("grain.compare.process", wraps=process) as render:
            self.compare(source)
        self.assertEqual(render.call_count, len(list(PRESETS.glob("*.json"))))
        self.assertEqual(render.call_args_list[0].args[1], {})
        for call in render.call_args_list:
            self.assertEqual(call.args[0].shape, (384, 640, 3))
            self.assertEqual(call.kwargs["seed"], 7)
        self.compare(source)
        first, second = sorted(self.out.glob("*.jpg"))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(source.read_bytes(), before)
        sheet = cv2.imread(str(first))
        np.testing.assert_allclose(sheet[100, 100], [10, 50, 200], atol=3)

    def test_folder_skips_unreadable_and_distinguishes_extensions(self):
        (self.root / "broken.jpg").write_bytes(b"bad")
        with self.assertRaises(SystemExit):
            self.compare(self.root)
        for suffix in ("png", "JPG"):
            cv2.imwrite(str(self.root / f"portrait.{suffix}"), np.zeros((160, 120, 3), np.uint8))
        self.compare(self.root)
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"portrait.png-compare.jpg", "portrait.JPG-compare.jpg"})
