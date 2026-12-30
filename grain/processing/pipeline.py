import cv2
import numpy as np

from . import digicam, film
from .color import development
from .optics import diffuse, vignette
from .lut import apply_lut, read_cube


def luma(rgb):
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)[..., None]


def develop(frame, settings):
    # Apply exposure and channel gains in linear light using a 256-entry table.
    x = np.linspace(0, 1, 256, dtype=np.float32)[:, None]
    linear = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    gains = np.asarray(settings.get("white_balance", [1, 1, 1]), np.float32)
    linear = (linear * gains * 2.0 ** settings.get("exposure", 0)).clip(0, 1)
    table = np.where(linear <= 0.0031308, 12.92 * linear,
                     1.055 * linear ** (1 / 2.4) - 0.055)
    table = (table - 0.5) * settings.get("contrast", 1) + 0.5
    curve = settings.get("curve", [0, 1])
    table = np.interp(table, np.linspace(0, 1, len(curve)), curve)
    return cv2.LUT(frame, table.astype(np.float32).reshape(256, 1, 3))


def grade(rgb, settings):
    y = luma(rgb)
    rgb = y + (rgb - y) * settings.get("saturation", 1)
    if "shadows" in settings:
        rgb += (1 - y) ** 2 * np.asarray(settings["shadows"], np.float32)
    if "highlights" in settings:
        rgb += y ** 2 * np.asarray(settings["highlights"], np.float32)
    rgb = rgb.clip(0, 1)
    if "lut" in settings:
        rgb = apply_lut(rgb, read_cube(settings["lut"]))
    return rgb


def glow(rgb, settings):
    bloom = settings.get("bloom", 0)
    halation = settings.get("halation", 0)
    if not (bloom or halation):
        return rgb
    threshold = settings.get("bloom_threshold", 0.72)
    mask = ((luma(rgb)[..., 0] - threshold) / (1 - threshold)).clip(0, 1)
    mask **= settings.get("bloom_softness", 2)
    side = min(mask.shape)
    light = np.zeros_like(rgb)
    if bloom:
        if "bloom_radius" in settings:
            radius = side * settings["bloom_radius"]
            spread = np.zeros_like(mask)
            for scale, weight in ((0.25, 0.3), (1, 0.45), (3, 0.25)):
                spread += weight * diffuse(mask, max(1, radius * scale))
        else:
            # Preserve the original single blur for existing presets.
            spread = cv2.GaussianBlur(mask, (0, 0), 3 * max(1, side * 0.004))
        light += bloom * spread[..., None]
    if halation:
        if "halation_radius" in settings:
            blurred = diffuse(mask, max(1, side * settings["halation_radius"]))
        else:
            blurred = cv2.GaussianBlur(mask, (0, 0), max(1, side * 0.004))
        halo = (blurred - mask).clip(0, 1)
        light += halation * halo[..., None] * np.array([1, 0.22, 0.04], np.float32)
    return rgb + (1 - rgb) * light


def finish(rgb, settings, seed):
    h, w = rgb.shape[:2]
    if settings.get("softness"):
        sigma = max(0.35, min(h, w) * settings["softness"])
        rgb = cv2.GaussianBlur(rgb, (0, 0), sigma)
    development(rgb, settings, seed)
    vignette(rgb, settings)
    if settings.get("grain"):
        y = luma(rgb)
        noise = np.random.default_rng(seed).standard_normal(y.shape, dtype=np.float32)
        rgb += noise * settings["grain"] * (0.25 + 3 * y * (1 - y))
    return quantize(rgb)


def quantize(rgb):
    return np.rint(rgb.clip(0, 1) * 255).astype(np.uint8)


def process(frame, settings, seed=None):
    """Render RGB pixels. An empty preset returns the input array by reference."""
    if not settings:
        return frame
    if settings.get("pipeline") == "film":
        return quantize(film.render(frame, settings, seed))
    if settings.get("pipeline") == "digicam":
        return quantize(digicam.render(frame, settings, seed))
    rgb = develop(frame, settings)
    rgb = grade(rgb, settings)
    rgb = glow(rgb, settings)
    return finish(rgb, settings, seed)
