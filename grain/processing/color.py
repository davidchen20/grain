"""Shared camera exposure and selective color grading."""

import cv2
import numpy as np

from ..preset import HUES


def expose(frame, settings, *, balance=True):
    x = np.linspace(0, 1, 256, dtype=np.float32)[:, None]
    linear = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    gains = np.asarray(settings.get("white_balance", [1, 1, 1]), np.float32)
    decode = linear * (gains if balance else np.ones_like(gains)) * 2.0 ** settings.get("exposure", 0)
    return cv2.LUT(frame, decode.reshape(256, 1, 3))


def grade_block(block, settings):
    y = cv2.cvtColor(block, cv2.COLOR_RGB2GRAY)[..., None]
    saturation = settings.get("saturation", 1)
    colors = settings.get("color_saturation")
    if colors:
        hue = cv2.cvtColor(block, cv2.COLOR_RGB2HSV)[..., 0]
        gains = [colors.get(name, 1) for name in HUES]
        saturation *= np.interp(hue, list(HUES.values()), gains, period=360).astype(np.float32)[..., None]
    block[:] = y + (block - y) * saturation
    for key, weight in (("shadows", (1-y)**2), ("midtones", 4*y*(1-y)), ("highlights", y**2)):
        if key in settings:
            block += weight * np.asarray(settings[key], np.float32)
    np.clip(block, 0, 1, out=block)


def development(rgb, settings, seed):
    h, w = rgb.shape[:2]
    if settings.get("development"):
        # Interpolate a coarse field of dye variations across the print.
        rng = np.random.default_rng(seed)
        dye = rng.uniform(-1, 1, (6, 5, 3)).astype(np.float32)
        dye *= settings["development"]
        rgb += cv2.resize(dye, (w, h), interpolation=cv2.INTER_CUBIC)
        np.clip(rgb, 0, 1, out=rgb)
