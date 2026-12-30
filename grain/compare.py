"""Render labeled contact sheets with identical framing across presets."""

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

from .devices.camera import FileCamera
from .imaging import fit
from .preset import PRESETS, load_preset
from .processing.pipeline import process
from .storage import PHOTO_TYPES, save_jpeg


def contact_sheet(frame, presets, seed):
    # Limit working memory and apply all spatial effects at the same scale.
    if max(frame.shape[:2]) > 640:
        dims = fit((640, 640), frame.shape[1::-1])
        frame = cv2.resize(frame, dims, interpolation=cv2.INTER_AREA)
    h, w = frame.shape[:2]
    columns = min(len(presets), 2 if w > h else 4)
    rows = (len(presets) + columns - 1) // columns
    gap, caption = 16, 42
    width = max(260, w)
    sheet = np.full((gap + rows * (h + caption + gap),
                     gap + columns * (width + gap), 3), 24, np.uint8)
    for i, (name, settings) in enumerate(presets.items()):
        row, col = divmod(i, columns)
        x = gap + col * (width + gap)
        y = gap + row * (h + caption + gap)
        left = x + (width - w) // 2
        sheet[y:y+h, left:left+w] = process(frame, settings, seed=seed)
        color = (249, 204, 107) if name == "raw" else (238, 238, 238)
        cv2.putText(sheet, name.upper().replace("-", " "), (x, y+h+28),
                    cv2.FONT_HERSHEY_SIMPLEX, .68, color, 1, cv2.LINE_AA)
    return sheet


def compare(argv):
    parser = argparse.ArgumentParser(prog="grain compare",
                                     description="Make one labeled JPEG per photo using every bundled preset.")
    parser.add_argument("-i", "--input", required=True, type=Path, help="Photo or folder")
    parser.add_argument("-o", "--output", type=Path, default=Path("comparisons"),
                        help="Output directory (default comparisons/)")
    parser.add_argument("--seed", type=int, default=42, help="Repeatable grain seed (default 42)")
    args = parser.parse_args(argv)
    if args.seed < 0:
        parser.error("Seed must be nonnegative")
    try:
        if args.input.is_dir():
            if args.input.resolve() == args.output.resolve():
                parser.error("Choose an output folder separate from the input folder")
            photos = sorted(p for p in args.input.iterdir()
                            if p.is_file() and p.suffix.lower() in PHOTO_TYPES)
        else:
            photos = [args.input]
        paths = sorted(PRESETS.glob("*.json"), key=lambda p: (p.stem != "raw", p.stem))
        presets = {p.stem: load_preset(p) for p in paths}
        count = 0
        for photo in photos:
            try:
                frame = FileCamera(photo).capture()
            except (ValueError, cv2.error) as error:
                print(f"Skipping {photo}: {error}", file=sys.stderr)
                continue
            sheet = contact_sheet(frame, presets, args.seed)
            # Preserve the input extension to distinguish e.g. shot.jpg and shot.png.
            target = args.output / f"{photo.name}-compare.jpg"
            version = 1
            while True:
                try:
                    save_jpeg(target, sheet, quality=95)
                    break
                except FileExistsError:
                    version += 1
                    target = args.output / f"{photo.name}-compare-{version}.jpg"
            print(target)
            count += 1
        if not count:
            parser.error(f"No readable photos in {args.input}")
    except (OSError, ValueError, cv2.error) as error:
        parser.error(str(error))
