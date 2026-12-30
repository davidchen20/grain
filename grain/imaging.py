"""Shared camera preview and still processing."""

import shutil
from datetime import datetime
from pathlib import Path
from time import monotonic

import cv2
import numpy as np

from .processing.framing import instant_frame, square_crop, stamp_date
from .processing.pipeline import process
from .processing.preview import fast_preview
from .storage import save_jpeg
from .ui.viewfinder import draw_ui

STILL_GRADE_LIMIT = 960

LOOKS = (
    "modern-digicam", "sony-cyber-shot", "tungsten-800", "cinematic-dream",
    "polaroid", "polaroid-bw", "polaroid-expired", "raw",
)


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
    if max(h, w) <= STILL_GRADE_LIMIT:
        return process(photo, settings, seed=42)
    scale = STILL_GRADE_LIMIT / max(h, w)
    small = cv2.resize(photo, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    graded = process(small, settings, seed=42)
    # Transfer signed changes, retaining the original sensor's fine detail.
    delta = cv2.subtract(graded, small, dtype=cv2.CV_16S)
    return cv2.add(photo, cv2.resize(delta, (w, h)), dtype=cv2.CV_8U)


def save_capture(frame, size, settings, instant=False, *, still=False, date_stamp=None,
                 directory=Path("prints"), metrics=None, captured_at=None):
    now = captured_at or datetime.now()
    if metrics is not None:
        started = monotonic()
    # Match the viewfinder aspect ratio without resizing the still.
    photo = square_crop(frame) if instant else crop(frame, size)
    if still:
        photo = develop_still(photo, settings)
    elif settings is not None:
        photo = process(photo, settings, seed=42)
    if date_stamp or (date_stamp is None and instant):
        photo = photo.copy()
        stamp_date(photo, now.date())
    if instant:
        photo = instant_frame(photo, seed=42)
    if metrics is not None:
        metrics["development"] = monotonic() - started
        metrics["size"] = photo.shape[1::-1]
    path = directory / now.strftime("grain-%Y%m%d-%H%M%S-%f.jpg")
    save_jpeg(path, photo, quality=95)
    return path, photo


def center(image, size):
    w, h = size
    dx, dy = w - image.shape[1], h - image.shape[0]
    if not (dx or dy):
        return image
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


def preview_settings(settings, size, instant, capture_size=None):
    """Approximate the attenuation of pixel-scale effects when a still is reduced."""
    if not settings:
        return settings
    w, h = (min(size),) * 2 if instant else size
    if capture_size is None:
        # CSI develops its color changes on a reduced copy of the sensor frame.
        scale = max(w, h) / STILL_GRADE_LIMIT
    else:
        scale = max(w / capture_size[0], h / capture_size[1])
    if scale >= 1:
        return settings
    adjusted = settings.copy()
    if "grain" in settings:
        # Blurred film grain is spatially correlated and survives resizing better.
        factor = scale ** 0.5 if settings.get("pipeline") == "film" else scale
        adjusted["grain"] *= factor
    if "sharpening" in settings:
        adjusted["sharpening"] *= scale
    return adjusted


def prepare_preview(frame, size, settings, instant=False, capture_size=None, *, fast=False):
    source = square_crop(frame) if instant else crop(frame, size)
    dims = (min(size),) * 2 if instant else size
    rgb = source if source.shape[1::-1] == dims else cv2.resize(source, dims, interpolation=cv2.INTER_AREA)
    if fast:
        rgb = fast_preview(rgb, settings)
    elif settings is not None:
        rgb = process(rgb, preview_settings(settings, size, instant, capture_size), seed=42)

    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def render(frame, size, settings, label, grid=False, instant=False, *, fast=False):
    image = prepare_preview(frame, size, settings, instant, fast=fast)
    return center(draw_ui(image, label, grid), size)


def webcam_adjust(frame, exposure, iso, balance):
    """Approximate shooting controls on webcams without portable manual controls."""
    if (exposure, iso, balance) == (0, "Auto", "Auto"):
        return frame
    gains = {"Auto": (1, 1, 1), "Daylight": (1.04, 1, .96),
             "Cloudy": (1.12, 1, .9), "Tungsten": (.8, 1, 1.25)}
    gain = 2 ** exposure * (1 if iso == "Auto" else iso / 100)
    table = np.arange(256)[:, None] * np.array(gains[balance]) * gain
    return cv2.LUT(frame, np.clip(table, 0, 255).astype(np.uint8).reshape(256, 1, 3))


def fit(size, ratio):
    scale = min(size[0] / ratio[0], size[1] / ratio[1])
    return tuple(max(1, round(n * scale)) for n in ratio)


def storage_info():
    try:
        free = shutil.disk_usage("prints" if Path("prints").exists() else ".").free
        return f"{free / 2**30:.1f} GiB free"
    except OSError:
        return "Unavailable"
