"""Linear-light optics and display-referred film rendering."""

import cv2
import numpy as np

from .lut import apply_lut, read_cube
from .optics import scatter, vignette
from .color import development, expose, grade_block


def response(x, points):
    """Monotone cubic Hermite interpolation on equally spaced knots."""
    values = np.asarray(points, np.float32)
    delta = np.diff(values)
    slopes = np.zeros_like(values)
    slopes[0], slopes[-1] = delta[0], delta[-1]
    total = delta[:-1] + delta[1:]
    np.divide(2 * delta[:-1] * delta[1:], total, out=slopes[1:-1], where=total > 0)
    u = x.clip(0, 1) * len(delta)
    i = np.minimum(u.astype(np.int32), len(delta) - 1)
    t = u - i
    return (values[i] + t * slopes[i] + t**2 * (
        3 * delta[i] - 2 * slopes[i] - slopes[i+1]
        + t * (slopes[i] + slopes[i+1] - 2 * delta[i])))


def tone_table(settings):
    linear = np.linspace(0, 1, 16385, dtype=np.float32)
    encoded = np.where(linear <= 0.0031308, 12.92 * linear,
                       1.055 * linear ** (1 / 2.4) - 0.055)
    x = (encoded - 0.5) * settings.get("contrast", 1) + 0.5
    return response(x, settings.get("curve", [0, 1])).astype(np.float32)


def apply_response(block, table):
    # Compress overexposure smoothly into the top of the curve.
    high = block > 0.8
    block[high] = 1 - 0.2 * np.exp((0.8 - block[high]) / 0.2)
    block[:] = table[np.rint(block * (len(table) - 1)).astype(np.int32)]


def tone_and_grade(block, settings, table):
    apply_response(block, table)
    grade_block(block, settings)


def render(frame, settings, seed=None):
    rgb = expose(frame, settings)
    vignette(rgb, settings)
    if settings.get("softness"):
        soften(rgb, max(0.35, min(rgb.shape[:2]) * settings["softness"]))
    scatter(rgb, settings)
    table = tone_table(settings)
    for start in range(0, len(rgb), 128):
        apply_response(rgb[start:start+128], table)
    development(rgb, settings, seed)
    if settings.get("grain"):
        add_grain(rgb, settings, seed)
        np.clip(rgb, 0, 1, out=rgb)
    for start in range(0, len(rgb), 128):
        grade_block(rgb[start:start+128], settings)
    if "lut" in settings:
        rgb = apply_lut(rgb, read_cube(settings["lut"]))
    if settings.get("print_softness"):
        # Limit print detail before the separate framing step.
        sigma = max(0.35, min(rgb.shape[:2]) * settings["print_softness"])
        rgb = cv2.GaussianBlur(rgb, (0, 0), sigma)
    return rgb


def soften(rgb, sigma):
    # Preserve high-contrast edges while attenuating low-contrast detail.
    blurred = cv2.GaussianBlur(rgb, (0, 0), sigma)
    blurred -= rgb
    residual = np.abs(blurred).max(axis=2)
    rgb += blurred * (0.65 / (1 + (residual / 0.08)**2))[..., None]
    return rgb


def add_grain(rgb, settings, seed):
    rng = np.random.default_rng(seed)
    size = settings.get("grain_size", 1.2)
    rough = settings.get("grain_roughness", 0.45)
    chroma = settings.get("grain_chroma", 0)
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    amplitude = settings["grain"] * (0.15 + 3.4 * y * (1 - y))

    def field(scale):
        noise = rng.standard_normal(y.shape, dtype=np.float32)
        noise = cv2.GaussianBlur(noise, (0, 0), size * scale)
        noise -= noise.mean()
        return noise / max(float(noise.std()), 1e-5)

    mono = (1 - rough) * field(0.38) + rough * field(0.92)
    rgb += (amplitude * mono * (1 - chroma))[..., None]
    if chroma:
        for channel in range(3):
            rgb[..., channel] += amplitude * chroma * field(0.55)
