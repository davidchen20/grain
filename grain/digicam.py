"""Compact digital camera rendering with clipped highlights and shadow noise."""

import cv2
import numpy as np

from .color import development, expose, grade_block
from .lut import apply_lut, read_cube
from .optics import scatter, vignette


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
    x = np.linspace(0, 1, 16385, dtype=np.float32)
    encoded = np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)
    curve = settings.get("curve", [0, 1])
    contrast = settings.get("contrast", 1)
    table = np.interp((encoded - 0.5) * contrast + 0.5,
                      np.linspace(0, 1, len(curve)), curve).astype(np.float32)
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
    residual = np.max(np.abs(blurred), axis=2)
    weight = strength / (1 + (residual / 0.04)**2)
    rgb += blurred * weight[..., None]


def sharpen(rgb, amount):
    """Apply a thresholded unsharp mask to luma to limit colored fringes."""
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    detail = y - cv2.GaussianBlur(y, (0, 0), 1)
    detail *= np.minimum(np.abs(detail) / 0.025, 1)
    rgb += (amount * detail)[..., None]
    np.clip(rgb, 0, 1, out=rgb)


def add_noise(rgb, settings, seed):
    rng = np.random.default_rng(seed)
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Linear-light noise profile. The floor models read noise and the
    # square-root term approximates photon shot noise in normalized units.
    amplitude = settings["grain"] * (0.12 + 0.28 * np.sqrt(y))
    rough = settings.get("grain_roughness", 0.8)
    chroma = settings.get("grain_chroma", 0.2)
    size = settings.get("grain_size", 1)

    def sensor_noise():
        noise = rng.standard_normal(y.shape, dtype=np.float32)
        smooth = cv2.GaussianBlur(noise, (0, 0), size * 0.6)
        return amplitude * cv2.addWeighted(noise, rough, smooth, 1 - rough, 0)

    rgb += ((1 - chroma) * sensor_noise())[..., None]
    if chroma:
        for channel in range(3):
            rgb[..., channel] += chroma * sensor_noise()
