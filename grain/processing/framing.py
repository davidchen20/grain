"""Instant print layout for developed uint8 RGB images."""

import cv2
import numpy as np


def square_crop(rgb):
    h, w = rgb.shape[:2]
    side = min(h, w)
    y, x = (h - side) // 2, (w - side) // 2
    return rgb[y:y + side, x:x + side]


def instant_frame(square, date=None, seed=None):
    side = len(square)
    margin = max(1, round(side * 0.075))
    bottom = max(2, round(side * 0.25))
    width = side + 2 * margin
    paper = np.empty((side + margin + bottom, width, 3), np.uint8)
    rng = np.random.default_rng(seed)
    # Texture only the exposed paper, keeping the photo intact.
    for strip in (paper[:margin], paper[-bottom:], paper[margin:-bottom, :margin],
                  paper[margin:-bottom, -margin:]):
        noise = rng.integers(-4, 5, size=strip.shape[:2] + (1,), dtype=np.int16)
        strip[:] = noise + [248, 246, 237]
    paper[margin:-bottom, margin:-margin] = square
    if date:
        label = date.strftime("%m.%d.%y")
        font = cv2.FONT_HERSHEY_SCRIPT_SIMPLEX
        thickness = max(1, round(side / 850))
        scale = side / 650
        (w, h), _ = cv2.getTextSize(label, font, scale, thickness)
        origin = ((width - w) // 2, margin + side + (bottom + h) // 2)
        cv2.putText(paper, label, origin, font, scale, (56, 53, 52), thickness, cv2.LINE_AA)
    return paper


def stamp_date(rgb, date):
    """Burn a red seven-segment date into the lower right of a developed photo."""
    digits = ("abcdef", "bc", "abdeg", "abcdg", "bcfg",
              "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
    segments = {
        "a": ((1, 0), (5, 0)), "b": ((6, 1), (6, 5)),
        "c": ((6, 7), (6, 11)), "d": ((1, 12), (5, 12)),
        "e": ((0, 7), (0, 11)), "f": ((0, 1), (0, 5)),
        "g": ((1, 6), (5, 6)),
    }
    mask = np.zeros((64, 256), np.uint8)
    x = 8
    for char in date.strftime("%m.%d.%y"):
        if char == ".":
            cv2.circle(mask, (x, 56), 4, 255, -1)
            x += 16
            continue
        for key in digits[int(char)]:
            (a, b), (c, d) = segments[key]
            cv2.line(mask, (x + 4*a, 8 + 4*b), (x + 4*c, 8 + 4*d), 255, 5)
        x += 36

    h, w = rgb.shape[:2]
    height = max(1, round(min(h, w) * 0.048))
    width = min(w, height * 4)
    pad = min(height // 2, w - width, h - height)
    region = rgb[h-pad-height:h-pad, w-pad-width:w-pad]
    shadow = cv2.dilate(mask, np.ones((7, 7), np.uint8))
    for layer, color in ((shadow, (60, 8, 0)), (mask, (194, 48, 32))):
        alpha = cv2.resize(layer, (width, height), interpolation=cv2.INTER_AREA)
        alpha = alpha[..., None].astype(np.float32) / 255
        region[:] = region * (1 - alpha) + color * alpha
