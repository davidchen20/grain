import argparse
import sys
from datetime import date
from pathlib import Path

import cv2

from .devices.camera import FileCamera
from .cleanup import clear
from .compare import compare
from .processing.framing import instant_frame, square_crop
from .processing.pipeline import process
from .preset import PRESETS, load_preset
from .storage import save_jpeg


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["compare"]:
        return compare(argv[1:])
    if argv[:1] == ["clear"]:
        return clear(argv[1:])
    parser = argparse.ArgumentParser(prog="grain", epilog="Compare presets with grain compare -i input/. Preview cleanup with grain clear {input,prints}. Add --yes to delete.", description="Develop a photo into a camera-inspired JPEG.")
    parser.add_argument("-i", "--input", type=Path, required=True)
    parser.add_argument("-o", "--output", type=Path, required=True, help="New JPEG path")
    names = ", ".join(sorted(p.stem for p in PRESETS.glob("*.json")))
    parser.add_argument("-p", "--preset", default="modern-digicam", help=f"{names}, or a JSON file (default modern-digicam)")
    parser.add_argument("--seed", type=int, help="Nonnegative seed for repeatable grain")
    parser.add_argument("--quality", type=int, default=95, help="JPEG quality 1–100 (default 95)")
    parser.add_argument("--frame", choices=["instant"], help="Center-crop to square and add a paper border")
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="Print a date on the instant frame")
    args = parser.parse_args(argv)
    if args.date and not args.frame:
        parser.error("--date requires --frame instant")
    if args.seed is not None and args.seed < 0:
        parser.error("Seed must be nonnegative")
    try:
        settings = load_preset(args.preset)
        frame = FileCamera(args.input).capture()
        if args.frame:
            frame = square_crop(frame)
        result = process(frame, settings, args.seed)
        if args.frame:
            result = instant_frame(result, args.date, args.seed)
        save_jpeg(args.output, result, args.quality)
    except (OSError, ValueError, cv2.error) as error:
        parser.error(str(error))
    print(args.output)


if __name__ == "__main__":
    main()
