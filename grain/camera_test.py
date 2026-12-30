"""Desktop simulator for Grain's live viewfinder."""

import argparse
import faulthandler
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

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
    try:
        image = cv2.imread(str(path), cv2.IMREAD_REDUCED_COLOR_2)
    except cv2.error:
        return None
    if image is None:
        return None
    return cv2.resize(image, fit(size, image.shape[1::-1]), interpolation=cv2.INTER_AREA)


def prepare(frame, snap, presets, capture_size=None, *, fast=False):
    instant = snap.preset.startswith("polaroid")
    dims = SIZE if instant else fit(SIZE, snap.settings[Option.ASPECT])
    look = presets[snap.preset] if snap.settings[Option.EFFECTS] else None
    return prepare_preview(frame, dims, look, instant, capture_size, fast=fast)


def preview(app, snap, fast=False):
    frame = app.preview(snap.revision)
    if frame is not None:
        return prepare(frame, snap, app.presets, getattr(app.camera, "capture_size", None), fast=fast)


def peak_memory():
    try:
        import resource
    except ImportError:
        return "unavailable"
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return f"{peak / (1024**2 if sys.platform == 'darwin' else 1024):.1f} MiB"


@contextmanager
def benchmark_stage(look, label):
    print(f"{look}: {label}", file=sys.stderr, flush=True)
    # Report a slow call without interrupting camera cleanup or a JPEG write.
    faulthandler.dump_traceback_later(60)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def benchmark(app, samples, panel=None, look=LOOKS[0], *, fast=False, preview_only=False):
    app.post(Event.SELECT_PRESET, look)
    app.post(Event.ENCODER_PRESS)  # default settings start with effects off
    snap = app.step(monotonic())
    results = []
    metrics = {}
    with TemporaryDirectory() as folder:
        for i in range(samples + 1):
            label = f"sample {i}/{samples}" if i else "warmup"
            with benchmark_stage(look, label):
                start = monotonic()
                frame = app.preview()
                acquired = monotonic()
                image = prepare(frame, snap, app.presets, getattr(app.camera, "capture_size", None), fast=fast)
                processed = monotonic()
                image = center(viewfinder(image, snap, True), SIZE)
                rendered = monotonic()
                if panel:
                    panel.transfer(image)
                displayed = monotonic() if panel else rendered
                if not preview_only:
                    path = app.shoot(snap.preset, snap.settings, directory=Path(folder), metrics=metrics)
                    saved = monotonic()
                    path.unlink()
            if i:
                result = {"Acquisition": acquired - start, "Processing": processed - acquired,
                          "UI": rendered - processed, "Preview total": displayed - start}
                if not preview_only:
                    result["Still processing"] = metrics["development"]
                    result["Capture to JPEG"] = saved - displayed
                if panel:
                    result["Simulated LCD"] = displayed - rendered
                results.append(result)
    peak = peak_memory()
    mode = "fast" if fast else "standard"
    capture = "" if preview_only else f" JPEG {metrics['size']}"
    print(f"{snap.preset} {mode} source preview {frame.shape[1::-1]} display {SIZE}{capture}")
    for name in results[0]:
        times = np.array([row[name] for row in results]) * 1000
        print(f"{name:16} median {np.median(times):7.2f} ms   p95 {np.percentile(times, 95):7.2f} ms")
    fps = 1 / np.median([row["Preview total"] for row in results])
    print(f"Preview ceiling {fps:.1f} fps   Peak RSS {peak}\n")


def benchmark_background(app, samples, panel, look, fast):
    """Exercise the actual shutter path and count previews completed before save."""
    app.machine.settings[Option.REVIEW] = 0
    app.post(Event.SELECT_PRESET, look)
    app.post(Event.ENCODER_PRESS)
    snap = app.step(monotonic())
    preview(app, snap, fast)  # Build preview tables before timing the shutter.
    for i in range(samples):
        with benchmark_stage(look, f"background {i+1}/{samples}"):
            start = monotonic()
            app.post(Event.SHUTTER)
            snap = app.step(start)
            finished = []
            app.worker.add_done_callback(lambda _: finished.append(monotonic()))
            while snap.state == State.CAPTURING:
                sleep(.005)
                snap = app.step(monotonic())
            resumed = monotonic()
            first = None
            frames = 0
            while first is None or not finished:
                if snap.state != State.VIEWFINDER:
                    raise RuntimeError(snap.error or snap.state.name)
                image = center(viewfinder(preview(app, snap, fast), snap, True), SIZE)
                if panel:
                    panel.transfer(image)
                now = monotonic()
                if first is None:
                    first = now
                if not finished or now <= finished[0]:
                    frames += 1
                snap = app.step(now)
            path = app.worker.result()
            if path is None:
                raise RuntimeError(app.step(monotonic()).error or "Capture failed")
            path.unlink()
            saved = finished[0]
            fps = frames / (saved - resumed) if frames else 0
            print(f"{look}  first preview {(first-start)*1000:.0f} ms  "
                  f"JPEG {(saved-start)*1000:.0f} ms  {frames} frames during save "
                  f"({fps:.1f} fps)  peak RSS {peak_memory()}", flush=True)


def run_preview(app, display: Display, *, fast=False):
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
            instant = (snap.review_look or snap.preset).startswith("polaroid")
            image = None
            if state == State.VIEWFINDER:
                if pending is not None and pending.done():
                    frame = pending.result()
                    pending = None
                    if revision == snap.revision and frame is not None:
                        image = center(viewfinder(frame, snap, show_label), size)
                if pending is None:
                    revision = snap.revision
                    pending = worker.submit(preview, app, snap, fast)
            elif state == State.MENU and changed:
                image = draw_menu(snap.menu_index, settings, storage_info())
            elif state == State.CAPTURING and changed:
                image = message(size, f"Timer {snap.countdown}" if snap.countdown else "Capturing...")
            elif state in (State.REVIEW, State.GALLERY):
                if previous is None or previous.state != state or previous.photo != snap.photo:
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
    parser.add_argument("--fast-preview", action="store_true", help="Use lightweight live effects")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--background", action="store_true", help="Measure preview during JPEG saves")
    mode.add_argument("--preview-only", action="store_true", help="Skip stills during benchmarking")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--all-presets", action="store_true",
                           help="Run --benchmark in a fresh process for each camera preset")
    selection.add_argument("--benchmark-preset", choices=LOOKS, help="Benchmark a single filter")
    parser.add_argument("--scale", type=int, default=2)
    parser.add_argument("--gpio", action="store_true", help="Enable physical BCM camera controls")
    args = parser.parse_args()
    if args.background and not args.benchmark:
        parser.error("--background requires --benchmark SAMPLES")
    if args.preview_only and not args.benchmark:
        parser.error("--preview-only requires --benchmark SAMPLES")
    if args.benchmark_preset and not args.benchmark:
        parser.error("--benchmark-preset requires --benchmark SAMPLES")
    if args.all_presets and not args.benchmark:
        parser.error("--all-presets requires --benchmark SAMPLES")
    if args.input and not args.simulate:
        parser.error("--input requires --simulate")
    if min(args.scale, args.spi_hz) < 1 or (args.benchmark is not None and args.benchmark < 1):
        parser.error("Scale, SPI speed and sample count must be positive")
    if (not args.benchmark and args.display != "st7789" and
            hasattr(cv2, "currentUIFramework") and not cv2.currentUIFramework()):
        parser.error("Preview requires desktop OpenCV. Install a GUI-enabled OpenCV build.")
    if args.all_presets:
        # Each process gets an independent peak RSS and releases its camera before the next.
        from multiprocessing import get_context
        context = get_context("spawn")
        for index, look in enumerate(LOOKS, 1):
            print(f"[{index}/{len(LOOKS)}] {look}", file=sys.stderr, flush=True)
            worker = context.Process(target=run, args=(args, look))
            worker.start()
            worker.join()
            if worker.exitcode:
                raise SystemExit(worker.exitcode)
    else:
        run(args, args.benchmark_preset or LOOKS[0])


def run(args, look):
    presets = {name: load_preset(name) for name in LOOKS}
    camera = SimulatedCamera(args.input) if args.simulate else (
        Arducam(args.camera) if args.arducam else WebCamera(args.camera))
    store = None if args.benchmark else SettingsStore(LOOKS)
    app = CameraApp(presets, store, camera=camera, webcam=not args.arducam)
    try:
        try:
            with benchmark_stage(look, "starting camera") if args.benchmark else nullcontext():
                camera.start_preview()
        except (ValueError, OSError) as error:
            raise SystemExit(str(error)) from error
        panel = None
        if args.display == "simulated-st7789":
            panel = SimulatedPanel(args.spi_hz)
            print(f"RGB565 at {args.spi_hz} Hz: {panel.seconds * 1000:.2f} ms/frame, "
                  f"{1 / panel.seconds:.2f} fps wire limit")
        if args.background:
            with TemporaryDirectory() as folder:
                app.capture_directory = Path(folder)
                try:
                    return benchmark_background(app, args.benchmark, panel, look, args.fast_preview)
                finally:
                    app.close()  # Drain writes before deleting the temporary directory.
        if args.benchmark:
            return benchmark(app, args.benchmark, panel, look, fast=args.fast_preview,
                             preview_only=args.preview_only)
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
        run_preview(app, app.display, fast=args.fast_preview)
    finally:
        with benchmark_stage(look, "closing camera") if args.benchmark else nullcontext():
            app.close()


if __name__ == "__main__":
    main()
