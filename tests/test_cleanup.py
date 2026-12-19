import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from grain.__main__ import main


class CleanupTests(unittest.TestCase):
    def test_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("grain.cleanup.ROOT", root), redirect_stdout(StringIO()) as output:
                for name in ("input", "prints"):
                    folder = root / name
                    folder.mkdir()
                    (folder / "test.JPG").touch()
                photo = root / "prints/test.JPG"
                original = root / "input/test.JPG"
                note = root / "prints/note.txt"
                note.touch()
                link = root / "prints/link.jpg"
                link.symlink_to(original)
                nested = root / "prints/sub/photo.png"
                nested.parent.mkdir()
                nested.touch()
                main(["clear", "prints"])
                self.assertIn(str(photo), output.getvalue())
                self.assertTrue(photo.exists())
                main(["clear", "prints", "--yes"])
                self.assertFalse(photo.exists())
                self.assertTrue(all(p.exists() for p in (original, link, note, nested)))
                main(["clear", "input", "--yes"])
                self.assertFalse(original.exists())
                original.parent.rmdir()
                original.parent.symlink_to(root / "prints")
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    main(["clear", "input", "--yes"])
