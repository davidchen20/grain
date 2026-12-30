"""Desktop simulator for Grain's live viewfinder."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import cv2
import numpy as np

from .core.app import CameraApp
from .devices.gpio import GPIOControls
from .devices.camera import Arducam, SimulatedCamera, WebCamera
from .core.fsm import Event, State
from .imaging import LOOKS, center, develop_print, fit, prepare_preview, storage_info
from .core.menu import MenuOption as Option
from .preset import load_preset
from .core.settings import SettingsStore
from .ui.viewfinder import draw_menu, gallery, viewfinder
from .ui.display import SIZE, DesktopDisplay, Display, SimulatedPanel, ST7789Display


KEYS = {ord("m"): Event.ENCODER_HOLD, ord("b"): Event.BACK,
        ord("s"): Event.ENCODER_CW, ord(" "): Event.ENCODER_CW,
        ord("w"): Event.ENCODER_CCW, 13: Event.ENCODER_PRESS,
        10: Event.ENCODER_PRESS, ord("r"): Event.ENCODER_PRESS,
        ord("c"): Event.SHUTTER, ord("g"): Event.TOGGLE_GRID, ord("a"): Event.GALLERY}


def message(size, text):
    image = np.zeros((size[1], size[0], 3), np.uint8)
    cv2.putText(image, text, (8, 40), 0, .55, (255, 255, 255), 1)
    return image


def load_photo(path, size):
    if path is None:
        return None
    image = cv2.imread(str(path), cv2.IMREAD_REDUCED_COLOR_2)
    if image is None:
        return None
    return cv2.resize(image, fit(size, image.shape[1::-1]), interpolation=cv2.INTER_AREA)


def prepare(frame, snap, presets):
    instant = snap.preset.startswith("polaroid")
    dims = SIZE if instant else fit(SIZE, snap.settings[Option.ASPECT])
    look = presets[snap.preset] if snap.settings[Option.EFFECTS] else None
    return prepare_preview(frame, dims, look, instant)


def preview(app, snap):
    frame = app.preview(snap.revision)
    if frame is not None:
        return prepare(frame, snap, app.presets)


def benchmark(app, samples, panel=None):
    transfers = []
    app.post(Event.ENCODER_PRESS)  # benchmark with effects enabled
    snap = app.step(monotonic())
    results = []
    with TemporaryDirectory() as folder:
        for i in range(samples + 1):
            start = monotonic()
            frame = app.preview()
            acquired = monotonic()
            image = prepare(frame, snap, app.presets)
            processed = monotonic()
            image = center(viewfinder(image, snap, True), SIZE)
            rendered = monotonic()
            if panel:
                panel.transfer(image)
            displayed = monotonic() if panel else rendered
            path = app.shoot(snap.preset, snap.settings, directory=Path(folder))
            saved = monotonic()
            if i:
                results.append([acquired - start, processed - acquired, rendered - processed,
                                saved - displayed])
                if panel:
                    transfers.append(displayed - rendered)
            if i < samples:
                path.unlink()
        still = cv2.imread(str(path))
    print(snap.preset, "preview", frame.shape[1::-1], "JPEG", still.shape[1::-1])
    stages = dict(zip(("Acquisition", "Processing", "UI", "Capture to JPEG"), np.array(results).T))
    if panel:
        stages["Simulated LCD"] = np.array(transfers)
    for name, seconds in stages.items():
        times = seconds * 1000
        print(f"{name:16} median {np.median(times):7.2f} ms   p95 {np.percentile(times, 95):7.2f} ms")


def run_preview(app, display: Display):
    worker = ThreadPoolExecutor(max_workers=1)
    pending = None
    camera = app.camera
    show_label = True
    previous = None
    size = SIZE
    try:
        display.show(message(size, "Starting..."))
        while True:
            now = monotonic()
            snap = app.step(now)
            state = snap.state
            if state == State.SHUTDOWN:
                break
            changed = previous is None or previous.revision != snap.revision
            if changed and snap.latest and (not previous or previous.latest != snap.latest):
                print(f"Saved {snap.latest}")
            settings = snap.settings
            instant = snap.preset.startswith("polaroid")
            image = None
            if state == State.VIEWFINDER:
                if pending is not None and pending.done():
                    frame = pending.result()
                    pending = None
                    if revision == snap.revision and frame is not None:
                        image = center(viewfinder(frame, snap, show_label), size)
                if pending is None:
                    revision = snap.revision
                    pending = worker.submit(preview, app, snap)
            elif state == State.MENU and changed:
                image = draw_menu(snap.menu_index, settings, storage_info())
            elif state == State.CAPTURING and changed:
                image = message(size, f"Timer {snap.countdown}" if snap.countdown else "Saving...")
            elif state in (State.REVIEW, State.GALLERY):
                if changed:
                    photo = load_photo(snap.photo, size)
                    started = now
                if photo is None:
                    if changed:
                        image = message(size, "Cannot load photo" if snap.photo else "No photos yet")
                elif state == State.REVIEW and instant and now - started < 1.3:
                    image = develop_print(photo, size, now - started)
                elif changed:
                    image = center(photo, size)
                    if state == State.GALLERY:
                        gallery(image, snap)
            elif state == State.ERROR and changed:
                print(f"Capture failed: {snap.error}")
                image = message(size, "Capture failed - B to return")
            previous = snap
            if image is not None:
                brightness = settings[Option.BRIGHTNESS]
                if brightness != 3:
                    image = cv2.convertScaleAbs(image, alpha=.4 + .2 * brightness)
                display.show(image)
            key = display.poll(5 if state == State.VIEWFINDER else 40)
            if key in (27, ord("q")):
                break
            if (state == State.VIEWFINDER and isinstance(camera, SimulatedCamera)
                    and camera.paths and key in (ord("["), ord("]"))):
                camera.change_scene(1 if key == ord("]") else -1)
                revision = None  # Discard any in-flight preview of the previous scene.
                app.last_input = monotonic()
            elif key == ord("f") and isinstance(camera, SimulatedCamera) and state == State.VIEWFINDER:
                camera.fail_next = True
                app.post(Event.SHUTTER)
            elif key == ord("h") and state == State.VIEWFINDER:
                show_label = not show_label
            elif key == ord(" ") and state == State.REVIEW:
                app.post(Event.BACK)
            elif key in KEYS:
                app.post(KEYS[key])
    finally:
        worker.shutdown(wait=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--simulate", action="store_true", help="Use a color chart or --input photos")
    parser.add_argument("--input", type=Path, metavar="PATH", help="Simulate a photo or folder")
    source.add_argument("--arducam", action="store_true", help="Use a Raspberry Pi CSI camera via Picamera2")
    parser.add_argument("--display", choices=("desktop", "simulated-st7789", "st7789"), default="desktop")
    parser.add_argument("--spi-hz", type=int, default=8_000_000)
    parser.add_argument("--benchmark", type=int, metavar="SAMPLES")
    parser.add_argument("--scale", type=int, default=2)
    parser.add_argument("--gpio", action="store_true", help="Enable physical BCM camera controls")
    args = parser.parse_args()
    if args.input and not args.simulate:
        parser.error("--input requires --simulate")
    if min(args.scale, args.spi_hz) < 1 or (args.benchmark is not None and args.benchmark < 1):
        parser.error("Scale, SPI speed and sample count must be positive")
    if (not args.benchmark and args.display != "st7789" and
            hasattr(cv2, "currentUIFramework") and not cv2.currentUIFramework()):
        parser.error("Preview requires desktop OpenCV. Install a GUI-enabled OpenCV build.")
    presets = {name: load_preset(name) for name in LOOKS}
    camera = SimulatedCamera(args.input) if args.simulate else (
        Arducam(args.camera) if args.arducam else WebCamera(args.camera))
    store = None if args.benchmark else SettingsStore(LOOKS)
    app = CameraApp(presets, store, camera=camera, webcam=not args.arducam)
    try:
        try:
            camera.start_preview()
        except (ValueError, OSError) as error:
            parser.error(str(error))
        panel = None
        if args.display == "simulated-st7789":
            panel = SimulatedPanel(args.spi_hz)
            print(f"RGB565 at {args.spi_hz} Hz: {panel.seconds * 1000:.2f} ms/frame, "
                  f"{1 / panel.seconds:.2f} fps wire limit")
        if args.benchmark:
            return benchmark(app, args.benchmark, panel)
        if args.gpio:
            app.gpio = GPIOControls(app.post)
        if args.display != "st7789":
            print("A: gallery | M: menu | W/S: rotate | Enter: select | B: back | C: capture | "
                  "Space: next look | R: live effects | G: grid | H: info | Q: quit")
            if args.input:
                print("[ / ]: previous / next scene")
            app.display = DesktopDisplay(args.scale, panel)
        else:
            app.display = ST7789Display(args.spi_hz)
        run_preview(app, app.display)
    finally:
        app.close()


if __name__ == "__main__":
    main()
