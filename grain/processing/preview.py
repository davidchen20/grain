"""Low-cost viewfinder color grading. Stills always use the full pipeline."""

from functools import lru_cache
import json

import cv2
import numpy as np

from .color import development, rgb565_palette
from .optics import vignette
from .pipeline import process

_SPATIAL = {"grain", "development", "softness", "print_softness", "bloom",
            "halation", "denoise", "sharpening", "vignette"}


@lru_cache(maxsize=8)
def _color_table(key):
    # Each entry is a single color, so neighboring pixels must not interact.
    chart = rgb565_palette(midpoint=True).reshape(256, 256, 3)
    return process(chart, json.loads(key), seed=42).reshape(-1, 3)


@lru_cache(maxsize=4)
def _mask(h, w, strength, classic):
    mask = np.ones((h, w, 1), np.float32)
    vignette(mask, {"vignette": strength})
    if not classic:
        # Approximate linear-light falloff on the encoded input.
        np.sqrt(mask, out=mask)
    return cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)


@lru_cache(maxsize=2)
def _dye(shape, amount):
    field = np.full(shape, 0.5, np.float32)
    development(field, {"development": amount}, seed=42)
    return np.rint((field - 0.5) * 255).astype(np.int16)


def fast_preview(rgb, settings):
    if not settings:
        return rgb
    # Retain the original pipeline for custom file-backed LUTs.
    if "lut" in settings:
        return process(rgb, settings, seed=42)
    colors = {k: v for k, v in settings.items() if k not in _SPATIAL}
    table = _color_table(json.dumps(colors, sort_keys=True))
    strength = settings.get("vignette", 0)
    classic = settings.get("pipeline", "classic") == "classic"
    if strength:
        mask = _mask(*rgb.shape[:2], strength, classic)
        if not classic:
            rgb = cv2.multiply(rgb, mask, dtype=cv2.CV_8U)

    packed = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR565)
    indices = packed.view(np.uint16).reshape(rgb.shape[:2])
    result = np.take(table, indices, axis=0, mode="clip")
    if strength and classic:
        cv2.multiply(result, mask, dst=result, dtype=cv2.CV_8U)
    if settings.get("development"):
        cv2.add(result, _dye(result.shape, settings["development"]), dst=result, dtype=cv2.CV_8U)
    return result
