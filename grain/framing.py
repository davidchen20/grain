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
