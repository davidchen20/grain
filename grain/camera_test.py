"""Desktop simulator for Grain's live viewfinder."""

import argparse
import shutil
from datetime import datetime
from pathlib import Path
from time import monotonic

import cv2
import numpy as np

from .camera import Arducam, WebCamera
from .framing import instant_frame, square_crop, stamp_date
from .pipeline import process
from .preset import load_preset
from .storage import save_jpeg
from .viewfinder import draw_ui, draw_menu
from .fsm import Event, State, StateMachine
from .menu import MenuOption as Option

LOOKS = ("modern-digicam", "sony-cyber-shot", "polaroid", "polaroid-bw", "raw")


def crop(frame, size):
    width, height = size
    h, w = frame.shape[:2]
    # Fill the display without stretching the webcam image.
    cw = min(w, max(1, round(h * width / height)))
    ch = min(h, max(1, round(w * height / width)))
    x, y = (w - cw) // 2, (h - ch) // 2
    return frame[y:y + ch, x:x + cw]


def develop_still(photo, settings):
    """Apply a low-memory approximation of the look to a native-resolution still."""
    if not settings:
        return photo
    h, w = photo.shape[:2]
    if max(h, w) <= 960:
        return process(photo, settings, seed=42)
    scale = 960 / max(h, w)
    small = cv2.resize(photo, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    graded = process(small, settings, seed=42)
    # Transfer signed changes, retaining the original sensor's fine detail.
    delta = cv2.subtract(graded, small, dtype=cv2.CV_16S)
    return cv2.add(photo, cv2.resize(delta, (w, h)), dtype=cv2.CV_8U)


def save_capture(frame, size, settings, instant=False, *, still=False, date_stamp=None):
    now = datetime.now()
    # Match the viewfinder aspect ratio without resizing the still.
    photo = square_crop(frame) if instant else crop(frame, size)
    if still:
        photo = develop_still(photo, settings)
    elif settings is not None:
        photo = process(photo, settings, seed=42)
    if date_stamp or (date_stamp is None and instant):
        photo = photo.copy()
        stamp_date(photo, now.date())
    if instant:
        photo = instant_frame(photo, seed=42)
    path = Path("prints") / now.strftime("grain-%Y%m%d-%H%M%S-%f.jpg")
    save_jpeg(path, photo, quality=95)
    return path, photo


def center(image, size):
    w, h = size
    dx, dy = w - image.shape[1], h - image.shape[0]
    return cv2.copyMakeBorder(image, dy // 2, dy - dy // 2, dx // 2, dx - dx // 2,
                              cv2.BORDER_CONSTANT, value=(16, 16, 16))


def print_preview(photo, size):
    h, w = photo.shape[:2]
    scale = min(size[0] / w, size[1] / h)
    dims = (max(1, round(w * scale)), max(1, round(h * scale)))
    small = cv2.resize(photo, dims, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_RGB2BGR)


def develop_print(print_bgr, size, elapsed):
    # Fade from warm paper, then hold the finished print briefly.
    opacity = min(1.0, elapsed / 1.2)
    paper = (237, 246, 248)
    image = cv2.addWeighted(print_bgr, opacity, np.full_like(print_bgr, paper),
                            1 - opacity, 0)
    return center(image, size)


def render(frame, size, settings, label, grid=False, instant=False):
    source = square_crop(frame) if instant else crop(frame, size)
    dims = (min(size),) * 2 if instant else size
    rgb = cv2.resize(source, dims, interpolation=cv2.INTER_AREA)
    if settings is not None:
        rgb = process(rgb, settings, seed=42)

    rgb = draw_ui(rgb, label, grid)
    if instant:
        rgb = center(rgb, size)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def webcam_adjust(frame, exposure, iso, balance):
    """Approximate shooting controls on webcams without portable manual controls."""
    if (exposure, iso, balance) == (0, "Auto", "Auto"):
        return frame
    gains = {"Auto": (1, 1, 1), "Daylight": (1.04, 1, .96),
             "Cloudy": (1.12, 1, .9), "Tungsten": (.8, 1, 1.25)}
    gain = 2 ** exposure * (1 if iso == "Auto" else iso / 100)
    table = np.arange(256)[:, None] * np.array(gains[balance]) * gain
    return cv2.LUT(frame, np.clip(table, 0, 255).astype(np.uint8).reshape(256, 1, 3))


def fit(size, ratio):
    scale = min(size[0] / ratio[0], size[1] / ratio[1])
    return tuple(max(1, round(n * scale)) for n in ratio)


def storage_info():
    try:
        free = shutil.disk_usage("prints" if Path("prints").exists() else ".").free
        return f"{free / 2**30:.1f} GiB free"
    except OSError:
        return "Unavailable"


def run_preview(camera, machine, presets, args):
    settings = machine.settings
    keys = {ord("m"): Event.ENCODER_HOLD, ord("b"): Event.BACK,
            ord("s"): Event.ENCODER_CW, ord(" "): Event.ENCODER_CW,
            ord("w"): Event.ENCODER_CCW, 13: Event.ENCODER_PRESS,
            10: Event.ENCODER_PRESS, ord("r"): Event.ENCODER_PRESS,
            ord("c"): Event.SHUTTER}
    show_label = True
    last_input = monotonic()
    last_controls = (0, "Auto", "Auto")
    dirty = True
    while machine.current_state != State.SHUTDOWN:
        now = monotonic()
        state = machine.current_state
        idle = settings[Option.AUTO_OFF] * 60
        if idle and now - last_input >= idle and state != State.CAPTURING:
            machine.handle_event(Event.IDLE_TIMEOUT)
            break
        if state == State.REVIEW and now >= review_until:
            machine.handle_event(Event.REVIEW_TIMEOUT)
            continue

        if state in (State.VIEWFINDER, State.CAPTURING):
            index = machine.capture_preset_index if state == State.CAPTURING else machine.selected_preset_index
            label = LOOKS[index]
            instant = label in ("polaroid", "polaroid-bw")
            ratio = settings[Option.ASPECT]
            controls = (settings[Option.EXPOSURE], settings[Option.ISO], settings[Option.WHITE_BALANCE])
            if args.arducam and controls != last_controls:
                missing = camera.set_shooting(*controls)
                if missing:
                    print("Unsupported camera controls:", sorted(missing))
                last_controls = controls
            frame = camera.capture()
            if not args.arducam:
                frame = webcam_adjust(frame, *controls)
            if state == State.CAPTURING and now >= shutter_at:
                try:
                    if args.arducam:
                        frame = camera.capture_still()
                    path, photo = save_capture(frame, ratio, presets[index], instant,
                                               still=args.arducam, date_stamp=settings[Option.DATE])
                    print(f"Saved {path}")
                    review = print_preview(photo, args.size)
                    del photo, frame
                    machine.handle_event(Event.CAPTURE_SUCCESS)
                    started = last_input = monotonic()
                    review_until = started + settings[Option.REVIEW]
                except (OSError, ValueError, RuntimeError, cv2.error) as error:
                    print(f"Capture failed: {error}")
                    machine.handle_event(Event.CAPTURE_FAILED)
                dirty = True
                continue
            look = presets[index] if settings[Option.EFFECTS] else None
            dims = args.size if instant else fit(args.size, ratio)
            display = center(render(frame, dims, look, label if show_label else "",
                                    settings[Option.GRID], instant), args.size)
            if state == State.CAPTURING:
                cv2.putText(display, str(int(np.ceil(shutter_at-now))), (12, 65),
                            0, 1.2, (255, 255, 255), 2)
            dirty = True
        elif state == State.MENU and dirty:
            display = cv2.resize(draw_menu(machine.selected_menu_index, settings, storage_info()), args.size)
        elif state == State.REVIEW and dirty:
            display = develop_print(review, args.size, now-started) if instant else center(review, args.size)
        elif state == State.ERROR and dirty:
            display = np.zeros((args.size[1], args.size[0], 3), np.uint8)
            cv2.putText(display, "Capture failed - B to return", (8, 40), 0, .55, (255, 255, 255), 1)

        if dirty:
            brightness = settings[Option.BRIGHTNESS]
            if brightness != 3:
                display = cv2.convertScaleAbs(display, alpha=.4 + .2 * brightness)
            cv2.imshow("Grain", cv2.resize(display, None, fx=args.scale, fy=args.scale,
                                           interpolation=cv2.INTER_NEAREST))
            dirty = state == State.REVIEW and instant and now - started < 1.2
        key = cv2.waitKey(40 if state in (State.MENU, State.REVIEW, State.ERROR) else 1) & 255
        if key in (27, ord("q")) or cv2.getWindowProperty("Grain", cv2.WND_PROP_VISIBLE) < 1:
            break
        if key == 255:
            continue
        last_input = monotonic()
        dirty = True
        if state == State.ERROR and key == ord("b"):
            machine.handle_event(Event.ERROR_ACKNOWLEDGED)
        elif state == State.REVIEW and key == ord(" "):
            machine.handle_event(Event.BACK)
        elif state == State.VIEWFINDER and key == ord("g"):
            machine.cycle_setting(Option.GRID)
        elif state == State.VIEWFINDER and key == ord("h"):
            show_label = not show_label
        elif key in keys:
            machine.handle_event(keys[key])
            if state != State.CAPTURING and machine.current_state == State.CAPTURING:
                shutter_at = last_input + settings[Option.TIMER]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--arducam", action="store_true", help="Use a Raspberry Pi CSI camera via Picamera2")
    parser.add_argument("--size", type=int, nargs=2, default=(320, 240), metavar=("W", "H"))
    parser.add_argument("--scale", type=int, default=2)
    args = parser.parse_args()
    if min(*args.size, args.scale) < 1:
        parser.error("Display dimensions and scale must be positive")
    if hasattr(cv2, "currentUIFramework") and not cv2.currentUIFramework():
        parser.error("Preview requires desktop OpenCV. Install a GUI-enabled OpenCV build.")
    presets = [load_preset(name) for name in LOOKS]
    camera = Arducam(args.camera) if args.arducam else WebCamera(args.camera)
    machine = StateMachine(len(LOOKS))
    print("M: menu | W/S: rotate | Enter: select | B: back | C: capture | "
          "Space: next look | R: live effects | G: grid | H: label | Q: quit")
    camera.start_preview()
    try:
        cv2.namedWindow("Grain")
        run_preview(camera, machine, presets, args)
    finally:
        camera.end_preview()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
