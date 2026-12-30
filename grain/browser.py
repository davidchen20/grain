"""Live viewfinder for a Raspberry Pi on a trusted local network."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import socket
from threading import Lock
from time import monotonic, sleep

import cv2

from .devices.camera import Arducam
from .core.app import CameraApp
from .devices.gpio import GPIOControls
from .imaging import LOOKS, center, fit, render, storage_info
from .storage import photos
from .core.fsm import Event, State
from .core.menu import MENU, MenuOption as Option
from .preset import load_preset
from .core.settings import SettingsStore


INPUTS = {event.name: event for event in (
    Event.ENCODER_CW, Event.ENCODER_CCW, Event.ENCODER_PRESS, Event.ENCODER_HOLD,
    Event.SHUTTER, Event.GALLERY, Event.BACK,
)}


class BrowserCamera(CameraApp):
    """Serialize HTTP input and timer ticks, then format immutable snapshots."""

    def __init__(self, camera, presets, photos, store=None):
        super().__init__(presets or dict.fromkeys(LOOKS), store, camera=camera, list_photos=photos)
        self.lock = Lock()

    def status(self, action=None):
        with self.lock:
            if action:
                if action.startswith("look/"):
                    self.post(Event.SELECT_PRESET, action[5:])
                else:
                    self.post(INPUTS[action])
            snap = self.step(monotonic())
        data = dict(state=snap.state.name, revision=snap.revision, look=snap.preset,
                    saving=snap.saving, can_shoot=snap.can_shoot,
                    effects=snap.settings[Option.EFFECTS], brightness=snap.settings[Option.BRIGHTNESS],
                    gpio=self.gpio is not None, latest=snap.latest.name if snap.latest else None, notice=snap.error or self.notice)
        if snap.state == State.MENU:
            item = MENU[snap.menu_index]
            data.update(section=item.section, selected=item.label, rows=[
                [i.label, i.format_value(snap.settings[i]) if i.choices else
                 storage_info() if i == Option.STORAGE else ""]
                for i in MENU if i.section == item.section])
        elif snap.state == State.REVIEW:
            data["photo"] = snap.photo.name
        elif snap.state == State.GALLERY:
            data.update(count=snap.photo_count, index=snap.photo_index,
                        photo=snap.photo.name if snap.photo else None, details=snap.show_details)
        elif snap.state == State.CAPTURING:
            data["seconds"] = snap.countdown
        return data

    def legacy_capture(self, look):
        with self.lock:
            if not self.snapshot().can_shoot:
                return None
            self.post(Event.SHUTTER, look)
            self.step(monotonic())
            waiting_for_timer = self.pending is not None
            worker = self.worker
        while waiting_for_timer:
            sleep(0.05)
            with self.lock:
                if self.step(monotonic()).state == State.SHUTDOWN:
                    return None
                waiting_for_timer = self.pending is not None
                worker = self.worker
        path = worker.result()
        with self.lock:
            self.step(monotonic())
        if path is None:
            raise RuntimeError("Capture failed")
        return path


def viewfinder(camera, token, store=None, *, fast=False):
    size = (320, 240)
    presets = {name: load_preset(name) for name in LOOKS}
    options = "".join(f'<option value="{name}">{name.replace("-", " ").title()}</option>'
                      for name in LOOKS)
    page = Path(__file__).with_name("browser.html").read_text().replace("OPTIONS", options).encode()
    root = f"/{token}/"

    session = BrowserCamera(camera, presets, photos, store)

    class Handler(BaseHTTPRequestHandler):
        controller = session

        def log_request(self, *args):
            pass  # Avoid logging every preview frame and the private URL.

        def reply(self, data, mime="text/plain", status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == root:
                return self.reply(page, "text/html; charset=utf-8")
            if self.path == root + "state":
                return self.reply(json.dumps(session.status()).encode(), "application/json")
            if self.path.partition("?")[0] == root + "live":
                status = session.status()
                return self.stream(status["look"], status["effects"], revision=status["revision"])
            if self.path == root + "photos":
                return self.reply(json.dumps(sorted(photos(), reverse=True)).encode(), "application/json")
            if self.path.startswith(root + "photos/"):
                photo = photos().get(self.path.removeprefix(root + "photos/"))
                if photo is None:
                    return self.reply(b"Not found", status=404)
                return self.reply(photo.read_bytes(), "image/jpeg")
            for mode in ("fast", "effects"):
                prefix = root + mode + "/"
                if self.path.startswith(prefix):
                    return self.stream(self.path.removeprefix(prefix), mode == "effects")
            self.frame("preview")

        def stream(self, look, effects, revision=None):
            live = revision is not None
            if look not in presets:
                return self.reply(b"Not found", status=404)
            instant = look.startswith("polaroid")
            settings = presets[look] if effects else None
            options = session.snapshot().settings
            dims = fit(size, options[Option.ASPECT]) if live and not instant else size
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    start = monotonic()
                    frame = session.preview(revision)
                    if frame is None:
                        break
                    preview = render(frame, dims, settings, look if live or effects else "raw",
                                     grid=live and options[Option.GRID], instant=instant, fast=fast)
                    if dims != size:
                        preview = center(preview, size)
                    ok, jpeg = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if not ok:
                        break
                    header = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {jpeg.size}\r\n\r\n"
                    self.wfile.write(header.encode() + jpeg.tobytes() + b"\r\n")
                    sleep(max(0, start + 1 / 24 - monotonic()))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, RuntimeError, ValueError, cv2.error) as error:
                self.log_error("Preview failed: %s", error)

        def do_POST(self):
            if self.path.startswith(root + "event/"):
                action = self.path.removeprefix(root + "event/")
                if action not in INPUTS and not (action.startswith("look/") and action[5:] in LOOKS):
                    return self.reply(b"Unknown input", status=400)
                return self.reply(json.dumps(session.status(action)).encode(), "application/json")
            self.frame("capture")

        def frame(self, action):
            prefix = root + action + "/"
            look = self.path.removeprefix(prefix)
            if not self.path.startswith(prefix) or look not in presets:
                return self.reply(b"Not found", status=404)
            instant = look.startswith("polaroid")
            try:
                if action == "capture":
                    path = session.legacy_capture(look)
                    if path is None:
                        return self.reply(b"Camera busy", status=409)
                    return self.reply(str(path).encode())
                frame = session.preview()
                if frame is None:
                    return self.reply(b"Camera busy", status=409)
                preview = render(frame, size, presets[look], look, instant=instant, fast=fast)
                ok, jpeg = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 82])
                if not ok:
                    raise ValueError("JPEG encoding failed")
                self.reply(jpeg.tobytes(), "image/jpeg")
            except (BrokenPipeError, ConnectionResetError):
                return
            except (OSError, RuntimeError, ValueError, cv2.error) as error:
                self.log_error("%s", error)
                self.reply(b"Camera error. Check the Pi terminal.", status=500)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--fast-preview", action="store_true", help="Use lightweight live effects")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--gpio", action="store_true", help="Enable physical BCM camera controls")
    args = parser.parse_args()
    camera = Arducam(args.camera)
    token = secrets.token_urlsafe(18)
    handler = viewfinder(camera, token, SettingsStore(LOOKS), fast=args.fast_preview)
    with ThreadingHTTPServer(("", args.port), handler) as server:
        controller = server.RequestHandlerClass.controller
        try:
            if args.gpio:
                controller.gpio = GPIOControls(controller.post)
            camera.start_preview()
            print(f"Open http://{socket.gethostname()}.local:{server.server_port}/{token}/", flush=True)
            server.timeout = 0.025 if args.gpio else 0.5
            while True:
                server.handle_request()
                with controller.lock:
                    if controller.step(monotonic()).state == State.SHUTDOWN:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            with server.RequestHandlerClass.controller.lock:
                server.RequestHandlerClass.controller.close()


if __name__ == "__main__":
    main()
