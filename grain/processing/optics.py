import cv2
import numpy as np


def diffuse(mask, sigma):
    # Wide Gaussian kernels are cheaper on a reduced highlight mask.
    h, w = mask.shape
    scale = min(1, 8 / sigma)
    if scale == 1:
        return cv2.GaussianBlur(mask, (0, 0), sigma)
    small = cv2.resize(mask, (max(1, round(w * scale)), max(1, round(h * scale))),
                       interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), sigma * scale), (w, h))


def peak_channel(rgb):
    # Avoid the generic reduction over millions of short, three-element rows.
    peak = np.maximum(rgb[..., 0], rgb[..., 1])
    return np.maximum(peak, rgb[..., 2], out=peak)


def scatter(rgb, settings):
    if not (settings.get("bloom") or settings.get("halation")):
        return
    # Peak channel keeps saturated neon visible even at low perceived luma.
    peak = peak_channel(rgb)
    side = min(peak.shape)
    for effect, default in (("bloom", 0.72), ("halation", 0.8)):
        amount = settings.get(effect, 0)
        if not amount:
            continue
        threshold = settings.get(effect + "_threshold", default)
        mask = ((peak - threshold) / (1 - threshold)).clip(0, 1)
        if effect == "bloom":
            mask **= settings.get("bloom_softness", 2)
            radius = side * settings.get("bloom_radius", 0.012)
            for scale, weight in ((0.35, 0.45), (1, 0.4), (2.5, 0.15)):
                spread = diffuse(mask, max(1, radius * scale))
                rgb += (amount * weight * 0.35 * spread)[..., None]
        else:
            radius = side * settings.get("halation_radius", 0.006)
            tint = np.asarray(settings.get("halation_color", [1, 0.18, 0.035]), np.float32)
            for scale, weight in ((0.4, 0.7), (1.6, 0.3)):
                halo = (diffuse(mask, max(1, radius * scale)) - mask).clip(0, 1)
                rgb += halo[..., None] * (tint * amount * weight * 0.45)


def vignette(rgb, settings):
    h, w = rgb.shape[:2]
    if settings.get("vignette"):
        x = (np.arange(w, dtype=np.float32) + 0.5) * 2 / w - 1
        y = (np.arange(h, dtype=np.float32) + 0.5) * 2 / h - 1
        radius_sq = (x ** 2 + y[:, None] ** 2) / 2
        rgb *= (1 - settings["vignette"] * radius_sq ** 2)[..., None]
