"""Compare a simulated live preview with the corresponding saved JPEG."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .camera_test import preview
from .core.app import CameraApp
from .core.fsm import Event
from .devices.camera import SimulatedCamera
from .imaging import LOOKS, center
from .preset import load_preset
from .storage import save_jpeg
from .ui.display import SIZE


def reference(path, dims, square_side=None):
    photo = cv2.imread(str(path))
    if photo is None:
        raise ValueError(f"Cannot read capture {path}")
    if square_side is not None:
        # The top and side margins are equal, with extra paper at the bottom.
        margin = (photo.shape[1] - square_side) // 2
        photo = photo[margin:margin+square_side, margin:margin+square_side]
    return cv2.resize(photo, dims, interpolation=cv2.INTER_AREA)


def differences(live, saved):
    # Smooth both images to separate broad color errors from fine detail.
    def smooth(image):
        return cv2.GaussianBlur(image.astype(np.float32), (0, 0), 2)

    def detail(image, blurred):
        return np.mean(np.abs(image - blurred))

    a, b = smooth(live), smooth(saved)
    return (cv2.absdiff(live, saved).mean(), np.abs(a - b).mean(),
            detail(live, a) - detail(saved, b))


def comparison_row(name, live, saved):
    diff = cv2.convertScaleAbs(cv2.absdiff(live, saved), alpha=4)
    row = np.hstack([center(image, SIZE) for image in (live, saved, diff)])
    row = cv2.copyMakeBorder(row, 32, 0, 0, 0, cv2.BORDER_CONSTANT, value=(24,) * 3)
    for i, label in enumerate((name.upper() + " / LIVE", "SAVED", "ABS DIFFERENCE 4X")):
        cv2.putText(row, label, (i * SIZE[0] + 8, 22), 0, .52, (238,) * 3, 1, cv2.LINE_AA)
    return row


def measure(app, folder, output=None, *, fast=False):
    app.post(Event.ENCODER_PRESS)  # Enable live effects on a fresh session.
    rows = []
    print(f"{'Preset':20} {'MAE':>7} {'Smooth':>7} {'Detail delta':>13}")
    for name in app.names:
        app.post(Event.SELECT_PRESET, name)
        snap = app.step(0)
        live = preview(app, snap, fast)
        path = app.shoot(name, snap.settings, directory=folder)
        side = min(app.camera.capture_size) if name.startswith("polaroid") else None
        saved = reference(path, live.shape[1::-1], side)
        path.unlink()
        mae, smooth, delta = differences(live, saved)
        print(f"{name:20} {mae:7.2f} {smooth:7.2f} {delta:+13.2f}", flush=True)
        if output:
            rows.append(comparison_row(name, live, saved))
    if output:
        save_jpeg(output, cv2.cvtColor(np.vstack(rows), cv2.COLOR_BGR2RGB), 95)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="grain.accuracy", description=__doc__)
    parser.add_argument("--fast-preview", action="store_true", help="Check lightweight live effects")
    parser.add_argument("--input", type=Path, help="One source photo (default color chart)")
    parser.add_argument("--output", type=Path, help="Optional new JPEG comparison sheet")
    args = parser.parse_args(argv)
    if args.input and not args.input.is_file():
        parser.error("Choose one readable photo")
    if args.output and args.output.suffix.lower() not in {".jpg", ".jpeg"}:
        parser.error("Output must be a JPEG")
    if args.output and args.output.exists():
        parser.error(f"Output already exists: {args.output}")
    camera = SimulatedCamera(args.input)
    app = CameraApp({name: load_preset(name) for name in LOOKS}, camera=camera, webcam=True, now=0)
    try:
        camera.start_preview()
        with TemporaryDirectory() as folder:
            measure(app, Path(folder), args.output, fast=args.fast_preview)
    except (ValueError, OSError, cv2.error) as error:
        parser.error(str(error))
    finally:
        app.close()


if __name__ == "__main__":
    main()
