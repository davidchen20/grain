"""Desktop simulator for Grain's live viewfinder."""

import argparse
from datetime import datetime
from pathlib import Path
from time import monotonic

import cv2
import numpy as np

from .camera import Arducam, WebCamera
from .framing import instant_frame, square_crop, stamp_date
from .pipeline import process
from .preset import load_preset
from .storage import save_jpeg
from .viewfinder import draw_ui

LOOKS = ("modern-digicam", "sony-cyber-shot", "polaroid", "polaroid-bw", "raw")


def crop(frame, size):
    width, height = size
    h, w = frame.shape[:2]
    # Fill the display without stretching the webcam image.
    cw = min(w, max(1, round(h * width / height)))
    ch = min(h, max(1, round(w * height / width)))
    x, y = (w - cw) // 2, (h - ch) // 2
    return frame[y:y + ch, x:x + cw]


def develop_still(photo, settings):
    """Apply a low-memory approximation of the look to a native-resolution still."""
    if not settings:
        return photo
    h, w = photo.shape[:2]
    if max(h, w) <= 960:
        return process(photo, settings, seed=42)
    scale = 960 / max(h, w)
    small = cv2.resize(photo, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    graded = process(small, settings, seed=42)
    # Transfer signed changes, retaining the original sensor's fine detail.
    delta = cv2.subtract(graded, small, dtype=cv2.CV_16S)
    return cv2.add(photo, cv2.resize(delta, (w, h)), dtype=cv2.CV_8U)


def save_capture(frame, size, settings, instant=False, *, still=False):
    now = datetime.now()
    # Match the viewfinder aspect ratio without resizing the still.
    photo = square_crop(frame) if instant else crop(frame, size)
    if still:
        photo = develop_still(photo, settings)
    elif settings is not None:
        photo = process(photo, settings, seed=42)
    if instant:
        photo = photo.copy()
        stamp_date(photo, now.date())
        photo = instant_frame(photo, seed=42)
    path = Path("prints") / now.strftime("grain-%Y%m%d-%H%M%S-%f.jpg")
    save_jpeg(path, photo, quality=95)
    return path, photo


def center(image, size):
    w, h = size
    dx, dy = w - image.shape[1], h - image.shape[0]
    return cv2.copyMakeBorder(image, dy // 2, dy - dy // 2, dx // 2, dx - dx // 2,
                              cv2.BORDER_CONSTANT, value=(16, 16, 16))


def print_preview(photo, size):
    h, w = photo.shape[:2]
    scale = min(size[0] / w, size[1] / h)
    dims = (max(1, round(w * scale)), max(1, round(h * scale)))
    small = cv2.resize(photo, dims, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_RGB2BGR)


def develop_print(print_bgr, size, elapsed):
    # Fade from warm paper, then hold the finished print briefly.
    opacity = min(1.0, elapsed / 1.2)
    paper = (237, 246, 248)
    image = cv2.addWeighted(print_bgr, opacity, np.full_like(print_bgr, paper),
                            1 - opacity, 0)
    return center(image, size)


def render(frame, size, settings, label, grid=False, instant=False):
    source = square_crop(frame) if instant else crop(frame, size)
    dims = (min(size),) * 2 if instant else size
    rgb = cv2.resize(source, dims, interpolation=cv2.INTER_AREA)
    if settings is not None:
        rgb = process(rgb, settings, seed=42)

    rgb = draw_ui(rgb, label, grid)
    if instant:
        rgb = center(rgb, size)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--arducam", action="store_true", help="Use a Raspberry Pi CSI camera via Picamera2")
    parser.add_argument("--size", type=int, nargs=2, default=(320, 240), metavar=("W", "H"))
    parser.add_argument("--scale", type=int, default=2)
    args = parser.parse_args()
    if min(*args.size, args.scale) < 1:
        parser.error("Display dimensions and scale must be positive")
    if hasattr(cv2, "currentUIFramework") and not cv2.currentUIFramework():
        parser.error("Preview requires desktop OpenCV. Install a GUI-enabled OpenCV build.")
    presets = [load_preset(name) for name in LOOKS]
    camera = Arducam(args.camera) if args.arducam else WebCamera(args.camera)
    index = 0
    grid = raw = False
    show_label = True
    developing = None
    title = "Grain"
    print("C: capture | Space: next look | R: raw | G: grid | H: label | Q: quit")
    camera.start_preview()
    try:
        cv2.namedWindow(title)
        while True:
            label = "raw" if raw else LOOKS[index]
            frame = camera.capture()
            settings = None if raw else presets[index]
            instant = label in ("polaroid", "polaroid-bw")
            if developing is not None and monotonic() - started >= 1.8:
                developing = None
            if developing is not None:
                display = develop_print(developing, args.size, monotonic() - started)
            else:
                display = render(frame, args.size, settings, label if show_label else "", grid, instant)
            cv2.imshow(title, cv2.resize(display, None, fx=args.scale, fy=args.scale,
                                         interpolation=cv2.INTER_NEAREST))
            key = cv2.waitKey(1) & 255
            if key in (27, ord("q")) or cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
                break
            if developing is not None:
                if key == ord(" "):
                    developing = None
                continue
            if key == ord("c"):
                try:
                    if args.arducam:
                        path, photo = save_capture(
                            camera.capture_still(), args.size, settings, instant, still=True
                        )
                    else:
                        path, photo = save_capture(frame, args.size, settings, instant)
                    if instant:
                        developing = print_preview(photo, args.size)
                        started = monotonic()
                    print(f"Saved {path}")
                except (OSError, ValueError, cv2.error) as error:
                    print(f"Capture failed: {error}")
            elif key == ord(" "):
                index = (index + 1) % len(LOOKS)
                raw = False
            elif key == ord("r"):
                raw = not raw
            elif key == ord("g"):
                grid = not grid
            elif key == ord("h"):
                show_label = not show_label
    finally:
        camera.end_preview()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
