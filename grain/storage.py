from pathlib import Path
from threading import Lock

import cv2
import numpy as np

# Gallery readers can run concurrently with the JPEG writer.
_writing = set()
_write_lock = Lock()

PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
               ".heic", ".heif", ".avif", ".dng"}


def save_jpeg(path: Path, rgb: np.ndarray, quality: int) -> None:
    if path.suffix.lower() not in {".jpg", ".jpeg"}:
        raise ValueError("Output must end in .jpg or .jpeg")
    if not 1 <= quality <= 100:
        raise ValueError("JPEG quality must be 1–100")
    ok, data = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                            [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encoding failed")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Only clean up a file we created, including failures on buffered close.
    with _write_lock:
        stream = path.open("xb")
        _writing.add(path.absolute())
    try:
        with stream:
            if stream.write(data) != data.nbytes:
                raise OSError("Incomplete JPEG write")
    except OSError:
        path.unlink(missing_ok=True)
        raise
    finally:
        with _write_lock:
            _writing.discard(path.absolute())


def photos():
    entries = {path.name: path for path in Path("prints").glob("grain-*.jpg")
               if not path.is_symlink() and path.is_file()}
    with _write_lock:
        return {name: path for name, path in entries.items() if path.absolute() not in _writing}
