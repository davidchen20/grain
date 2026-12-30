"""Compare Grain mode switches with and without Tungsten processing on a Pi."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

CASES = ("camera-only", "preview-effects", "full-capture")


def timed(label, operation, *args, **kwargs):
    print(f"  {label} ...", end=" ", flush=True)
    start = monotonic()
    result = operation(*args, **kwargs)
    print(f"{(monotonic() - start) * 1000:.1f} ms", flush=True)
    return result


def trial(case, folder):
    import faulthandler
    if not (Path(__file__).resolve().parent / "grain" / "devices").is_dir():
        sys.path.insert(0, str(Path.home() / "grain"))
    from grain.camera_test import prepare
    from grain.core.app import CameraApp
    from grain.core.fsm import Event
    from grain.devices.camera import Arducam
    from grain.imaging import center, save_capture
    from grain.core.menu import MenuOption
    from grain.preset import load_preset
    from grain.ui.display import SIZE
    from grain.ui.viewfinder import viewfinder

    name = "tungsten-800"
    settings = load_preset(name)
    camera = Arducam()
    app = CameraApp({name: settings}, camera=camera)
    app.post(Event.ENCODER_PRESS)
    snap = app.step(monotonic())

    def process_preview(frame):
        image = prepare(frame, snap, app.presets)
        center(viewfinder(image, snap, True), SIZE)

    def develop(still):
        path, _ = save_capture(still, snap.settings[MenuOption.ASPECT], settings,
                               still=True, date_stamp=False, directory=folder)
        path.unlink()

    try:
        timed("startup", camera.start_preview)
        for i in range(4):
            print(f"Round {i+1}/4", flush=True)
            faulthandler.dump_traceback_later(60)
            frame = timed("preview read", app.preview)
            if case != "camera-only":
                timed("preview processing + UI", process_preview, frame)
            still = timed("still + mode switch", camera.capture_still)
            if case == "full-capture":
                timed("still processing + JPEG", develop, still)
            del still
            faulthandler.cancel_dump_traceback_later()
        timed("final preview read", app.preview)
    finally:
        faulthandler.cancel_dump_traceback_later()
        timed("close", app.close)


def main():
    os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:WARN")
    failed = False
    for case in CASES:
        print(f"\n=== {case} ===", flush=True)
        with TemporaryDirectory() as folder:
            try:
                result = subprocess.run([sys.executable, "-u", __file__, case, folder], timeout=120)
            except subprocess.TimeoutExpired:
                print(f"{case} exceeded 120 seconds. Stopped that camera session.", flush=True)
                failed = True
            else:
                if result.returncode:
                    print(f"{case} exited with status {result.returncode}", flush=True)
                    failed = True
    return int(failed)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.exit(main())
    if len(sys.argv) != 3 or sys.argv[1] not in CASES:
        sys.exit("Usage: python3 camera_probe.py")
    trial(sys.argv[1], Path(sys.argv[2]))
