"""Run with python -m tests.soak to sample Linux RSS while cycling live filters."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from grain.camera_test import preview
from grain.core.app import CameraApp
from grain.core.fsm import Event, State
from grain.devices.camera import SimulatedCamera
from grain.imaging import LOOKS, center
from grain.preset import load_preset
from grain.ui.display import SIZE
from grain.ui.viewfinder import viewfinder


def rss_mib():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    raise RuntimeError("VmRSS unavailable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=100)
    args = parser.parse_args()
    if args.cycles < 1 or not Path("/proc/self/status").exists():
        parser.error("Use a positive cycle count on Linux with /proc available")
    camera = SimulatedCamera()
    app = CameraApp({name: load_preset(name) for name in LOOKS}, camera=camera,
                    webcam=True, now=0)
    try:
        camera.start_preview()
        app.post(Event.ENCODER_PRESS)
        with TemporaryDirectory() as folder:
            for cycle in range(1, args.cycles + 1):
                for name in LOOKS:
                    snap = app.step(cycle)
                    if snap.state != State.VIEWFINDER or snap.preset != name:
                        raise RuntimeError(f"Unexpected state at cycle {cycle}: {snap}")
                    image = preview(app, snap)
                    center(viewfinder(image, snap, True), SIZE)
                    if cycle % 10 == 0 and name == LOOKS[(cycle // 10 - 1) % len(LOOKS)]:
                        app.shoot(name, snap.settings, directory=Path(folder)).unlink()
                    app.post(Event.ENCODER_CW)
                if cycle == 1 or cycle % 10 == 0 or cycle == args.cycles:
                    print(f"{cycle * len(LOOKS):5d} frames  RSS {rss_mib():.1f} MiB", flush=True)
    finally:
        app.close()


if __name__ == "__main__":
    main()
