"""Run on the Pi with /usr/bin/python3 camera_check.py. No pictures are saved."""

import faulthandler
import os
from pathlib import Path
import sys
from time import monotonic, sleep

os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:WARN")
# Also allow launching a downloaded copy from outside the repository.
if not (Path(__file__).resolve().parent / "grain" / "devices").is_dir():
    sys.path.insert(0, str(Path.home() / "grain"))

from grain.devices.camera import Arducam


def timed(label, operation):
    print(f"{label} ...", flush=True)
    faulthandler.dump_traceback_later(15, repeat=True)
    try:
        start = monotonic()
        result = operation()
        elapsed = monotonic() - start
        shape = "" if result is None else f"  {result.shape}"
        print(f"{label} completed in {elapsed:.2f}s{shape}", flush=True)
    finally:
        faulthandler.cancel_dump_traceback_later()


def main():
    camera = Arducam()
    try:
        timed("Camera startup", camera.start_preview)
        sleep(2)
        for i in range(1, 21):
            print(f"\nCapture {i}/20", flush=True)
            timed("Preview", camera.capture)
            timed("Full-resolution still", camera.capture_still)
            sleep(0.5)
        timed("Final preview", camera.capture)
    finally:
        timed("Camera shutdown", camera.end_preview)
    print("All 20 captures and preview restarts succeeded.", flush=True)


if __name__ == "__main__":
    main()
