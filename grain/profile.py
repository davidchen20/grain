"""Profile the filter pipeline on a fixed simulated preview frame."""

import argparse
import cProfile
from pathlib import Path
import pstats

from .devices.camera import SimulatedCamera
from .imaging import LOOKS
from .preset import load_preset
from .processing.framing import square_crop
from .processing.pipeline import process


def main(argv=None):
    parser = argparse.ArgumentParser(prog="grain.profile", description=__doc__)
    parser.add_argument("--preset", choices=LOOKS, default="tungsten-800")
    parser.add_argument("--frames", type=int, default=20)
    parser.add_argument("--sort", choices=("tottime", "cumtime"), default="tottime")
    parser.add_argument("--output", type=Path, help="Save full stats for python -m pstats")
    args = parser.parse_args(argv)
    if args.frames < 1:
        parser.error("--frames must be positive")
    if args.output and args.output.exists():
        parser.error(f"Output already exists: {args.output}")

    settings = load_preset(args.preset)
    camera = SimulatedCamera()
    camera.start_preview()
    try:
        frame = camera.capture_preview()
        if args.preset.startswith("polaroid"):
            frame = square_crop(frame)
        with cProfile.Profile() as profiler:
            for _ in range(args.frames):
                process(frame, settings, seed=42)
    finally:
        camera.end_preview()

    print(f"{args.preset} | {args.frames} frames | {frame.shape[1]}x{frame.shape[0]}")
    if args.output:
        profiler.dump_stats(str(args.output))
    pstats.Stats(profiler).strip_dirs().sort_stats(args.sort).print_stats(20)


if __name__ == "__main__":
    main()
