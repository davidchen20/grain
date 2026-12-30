"""Compact digital camera rendering with clipped highlights and shadow noise."""

import cv2
import numpy as np

from .color import development, expose, grade_block, tone_curve
from .lut import apply_lut, read_cube
from .noise import noise_fields
from .optics import peak_channel, scatter, vignette


def _linear_curve(x, points):
    return np.interp(x, np.linspace(0, 1, len(points)), points)


def render(frame, settings, seed=None):
    rgb = expose(frame, settings, balance=False)
    vignette(rgb, settings)
    if settings.get("softness"):
        sigma = max(0.35, min(rgb.shape[:2]) * settings["softness"])
        rgb = cv2.addWeighted(rgb, 0.6, cv2.GaussianBlur(rgb, (0, 0), sigma), 0.4, 0)
    scatter(rgb, settings)
    np.minimum(rgb, 1, out=rgb)
    if settings.get("grain"):
        add_noise(rgb, settings, seed)
        np.clip(rgb, 0, 1, out=rgb)
    if settings.get("denoise"):
        denoise(rgb, settings["denoise"])
    if "white_balance" in settings:
        rgb *= np.asarray(settings["white_balance"], np.float32)
    # A digital white point and piecewise tone curve replace film roll-off.
    table = tone_curve(tuple(settings.get("curve", (0, 1))), settings.get("contrast", 1), _linear_curve)
    for start in range(0, len(rgb), 128):
        block = rgb[start:start + 128]
        indices = np.rint(block.clip(0, 1) * (len(table) - 1)).astype(np.int32)
        block[:] = table[indices]
        grade_block(block, settings)
    if "lut" in settings:
        rgb = apply_lut(rgb, read_cube(settings["lut"]))
    development(rgb, settings, seed)
    if settings.get("sharpening"):
        sharpen(rgb, settings["sharpening"])
    return rgb


def denoise(rgb, strength):
    """Smooth small variations while protecting edges in linear RGB."""
    blurred = cv2.GaussianBlur(rgb, (0, 0), 1)
    blurred -= rgb
    residual = peak_channel(np.abs(blurred))
    weight = strength / (1 + (residual / 0.04)**2)
    rgb += blurred * weight[..., None]


def sharpen(rgb, amount):
    """Apply a thresholded unsharp mask to luma to limit colored fringes."""
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    detail = y - cv2.GaussianBlur(y, (0, 0), 1)
    detail *= np.minimum(np.abs(detail) / 0.025, 1)
    rgb += (amount * detail)[..., None]
    np.clip(rgb, 0, 1, out=rgb)


def _sensor_fields(shape, seed, size, rough, color):
    rng = np.random.default_rng(seed)
    for _ in range(4 if color else 1):
        noise = rng.standard_normal(shape, dtype=np.float32)
        smooth = cv2.GaussianBlur(noise, (0, 0), size * 0.6)
        yield cv2.addWeighted(noise, rough, smooth, 1 - rough, 0)


def add_noise(rgb, settings, seed):
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Linear-light noise profile. The floor models read noise and the
    # square-root term approximates photon shot noise in normalized units.
    amplitude = settings["grain"] * (0.12 + 0.28 * np.sqrt(y))
    chroma = settings.get("grain_chroma", 0.2)
    fields = noise_fields(_sensor_fields, y.shape, seed, settings.get("grain_size", 1),
                          settings.get("grain_roughness", 0.8), bool(chroma))
    rgb += ((1 - chroma) * (amplitude * next(fields)))[..., None]
    for channel, field in enumerate(fields):
        rgb[..., channel] += chroma * (amplitude * field)
