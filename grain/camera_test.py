"""Desktop simulator for Grain's live viewfinder."""

import argparse
from time import monotonic

import cv2
import numpy as np

from .app import CameraApp
from .gpio import GPIOControls
from .camera import Arducam, WebCamera
from .fsm import Event, State, StateMachine
from .imaging import LOOKS, center, develop_print, fit, render, storage_info
from .menu import MenuOption as Option
from .preset import load_preset
from .settings import SettingsStore
from .viewfinder import draw_menu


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


def run_preview(camera, machine, presets, args, store=None):
    app = CameraApp(dict(zip(LOOKS, presets)), store, camera=camera, machine=machine,
                    webcam=not args.arducam, now=monotonic())
    show_label = True
    previous = None
    size = args.size
    try:
        if getattr(args, "gpio", False):
            app.gpio = GPIOControls(app.post)
        camera.start_preview()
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
            display = None
            if state == State.VIEWFINDER:
                dims = size if instant else fit(size, settings[Option.ASPECT])
                look = app.presets[snap.preset] if settings[Option.EFFECTS] else None
                preview = render(app.preview(), dims, look, snap.preset if show_label else "",
                                 settings[Option.GRID], instant)
                display = center(preview, size)
            elif state == State.MENU and changed:
                display = cv2.resize(draw_menu(snap.menu_index, settings, storage_info()), size)
            elif state == State.CAPTURING and changed:
                display = message(size, f"Timer {snap.countdown}" if snap.countdown else "Saving...")
            elif state in (State.REVIEW, State.GALLERY):
                if changed:
                    photo = load_photo(snap.photo, size)
                    started = now
                if photo is None:
                    if changed:
                        display = message(size, "Cannot load photo" if snap.photo else "No photos yet")
                elif state == State.REVIEW and instant and now - started < 1.3:
                    display = develop_print(photo, size, now - started)
                elif changed:
                    display = center(photo, size)
                    if state == State.GALLERY and snap.show_details:
                        cv2.putText(display, snap.photo.name, (5, 18), 0, .4, (255, 255, 255), 1)
            elif state == State.ERROR and changed:
                print(f"Capture failed: {snap.error}")
                display = message(size, "Capture failed - B to return")
            previous = snap
            if display is not None:
                brightness = settings[Option.BRIGHTNESS]
                if brightness != 3:
                    display = cv2.convertScaleAbs(display, alpha=.4 + .2 * brightness)
                cv2.imshow("Grain", cv2.resize(display, None, fx=args.scale, fy=args.scale,
                                               interpolation=cv2.INTER_NEAREST))
            key = cv2.waitKey(1 if state == State.VIEWFINDER else 40) & 255
            if key in (27, ord("q")) or cv2.getWindowProperty("Grain", cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("h") and state == State.VIEWFINDER:
                show_label = not show_label
            elif key == ord(" ") and state == State.REVIEW:
                app.post(Event.BACK)
            elif key in KEYS:
                app.post(KEYS[key])
    finally:
        app.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--arducam", action="store_true", help="Use a Raspberry Pi CSI camera via Picamera2")
    parser.add_argument("--size", type=int, nargs=2, default=(320, 240), metavar=("W", "H"))
    parser.add_argument("--scale", type=int, default=2)
    parser.add_argument("--gpio", action="store_true", help="Enable physical BCM camera controls")
    args = parser.parse_args()
    if min(*args.size, args.scale) < 1:
        parser.error("Display dimensions and scale must be positive")
    if hasattr(cv2, "currentUIFramework") and not cv2.currentUIFramework():
        parser.error("Preview requires desktop OpenCV. Install a GUI-enabled OpenCV build.")
    presets = [load_preset(name) for name in LOOKS]
    camera = Arducam(args.camera) if args.arducam else WebCamera(args.camera)
    machine = StateMachine(len(LOOKS))
    store = SettingsStore(LOOKS)
    print("A: gallery | M: menu | W/S: rotate | Enter: select | B: back | C: capture | "
          "Space: next look | R: live effects | G: grid | H: label | Q: quit")
    try:
        cv2.namedWindow("Grain")
        run_preview(camera, machine, presets, args, store)
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
