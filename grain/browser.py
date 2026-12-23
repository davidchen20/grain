"""Live viewfinder for a Raspberry Pi on a trusted local network."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import socket
from math import ceil
from threading import Lock, Thread
from time import monotonic, sleep

import cv2

from .camera import Arducam
from .camera_test import LOOKS, center, fit, render, save_capture, storage_info
from .fsm import Event, State, StateMachine
from .menu import MENU, MenuOption as Option
from .preset import load_preset


INPUTS = {event.name: event for event in (
    Event.ENCODER_CW, Event.ENCODER_CCW, Event.ENCODER_PRESS, Event.ENCODER_HOLD,
    Event.SHUTTER, Event.GALLERY, Event.BACK,
)}


class BrowserCamera:
    """One camera session shared by the HTTP clients and the capture worker."""

    def __init__(self, camera, presets, photos):
        self.camera = camera
        self.presets = presets
        self.photos = photos
        self.machine = StateMachine(len(LOOKS))
        self.lock = Lock()
        self.camera_lock = Lock()
        self.revision = 0
        self.album = []
        self.latest = None
        self.last_input = monotonic()
        self.review_until = self.shutter_at = 0
        self.worker = None
        self.controls = (0, "Auto", "Auto")
        self.notice = ""

    def tick(self):
        m = self.machine
        now = monotonic()
        if m.current_state == State.REVIEW and now >= self.review_until:
            m.handle_event(Event.REVIEW_TIMEOUT)
        idle = m.settings[Option.AUTO_OFF] * 60
        if idle and now - self.last_input >= idle:
            m.handle_event(Event.IDLE_TIMEOUT)

    def status(self, action=None):
        with self.lock:
            self.tick()
            m = self.machine
            if action and m.current_state not in (State.CAPTURING, State.SHUTDOWN):
                self.last_input = monotonic()
                self.revision += 1
                if action.startswith("look/"):
                    if m.current_state == State.VIEWFINDER:
                        m.selected_preset_index = LOOKS.index(action[5:])
                else:
                    event = INPUTS[action]
                    if event == Event.BACK and m.current_state == State.ERROR:
                        event = Event.ERROR_ACKNOWLEDGED
                    previous = m.current_state
                    m.handle_event(event)
                    if m.current_state == State.GALLERY and previous != State.GALLERY:
                        self.album = sorted(self.photos(), reverse=True)
                        m.photo_count = len(self.album)
                    if m.current_state == State.CAPTURING:
                        self.shutter_at = monotonic() + m.settings[Option.TIMER]
                        self.worker = Thread(target=self.capture, args=(
                            LOOKS[m.capture_preset_index], m.settings.copy()), daemon=False)
                        self.worker.start()
            state = m.current_state
            data = dict(state=state.name, revision=self.revision, look=LOOKS[m.selected_preset_index],
                        effects=m.settings[Option.EFFECTS], brightness=m.settings[Option.BRIGHTNESS],
                        latest=self.latest, notice=self.notice)
            if state == State.MENU:
                item = MENU[m.selected_menu_index]
                data.update(section=item.section, selected=item.label, rows=[
                    [i.label, i.format_value(m.settings[i]) if i.choices else
                     storage_info() if i == Option.STORAGE else ""]
                    for i in MENU if i.section == item.section])
            elif state == State.GALLERY:
                data.update(count=len(self.album), index=m.selected_photo_index,
                            photo=self.album[m.selected_photo_index] if self.album else None,
                            details=m.show_photo_details)
            elif state == State.CAPTURING:
                data["seconds"] = max(0, ceil(self.shutter_at - monotonic()))
            return data

    def apply_controls(self, settings):
        controls = (settings[Option.EXPOSURE], settings[Option.ISO], settings[Option.WHITE_BALANCE])
        if controls != self.controls:
            missing = self.camera.set_shooting(*controls)
            self.controls = controls
            self.notice = "Unavailable: " + ", ".join(sorted(missing)) if missing else ""

    def capture(self, look, settings):
        sleep(max(0, self.shutter_at - monotonic()))
        try:
            with self.camera_lock:
                self.apply_controls(settings)
                frame = self.camera.capture_still()
                path, _ = save_capture(frame, settings[Option.ASPECT], self.presets[look],
                                       look.startswith("polaroid"), still=True,
                                       date_stamp=settings[Option.DATE])
        except Exception as error:
            print(f"Capture failed: {error}", flush=True)
            with self.lock:
                self.machine.handle_event(Event.CAPTURE_FAILED)
            return
        with self.lock:
            self.latest = path.name
            self.last_input = monotonic()
            self.review_until = self.last_input + settings[Option.REVIEW]
            self.machine.handle_event(Event.CAPTURE_SUCCESS)

    def close(self):
        with self.lock:
            self.machine.handle_event(Event.IDLE_TIMEOUT)
            worker = self.worker
        if worker:
            worker.join()
        with self.lock:
            self.machine.handle_event(Event.IDLE_TIMEOUT)
        with self.camera_lock:
            self.camera.end_preview()


def viewfinder(camera, token):
    size = (320, 240)
    presets = {name: load_preset(name) for name in LOOKS}
    options = "".join(f'<option value="{name}">{name.replace("-", " ").title()}</option>'
                      for name in LOOKS)
    page = Path(__file__).with_name("browser.html").read_text().replace("OPTIONS", options).encode()
    root = f"/{token}/"

    def photos():
        return {path.name: path for path in Path("prints").glob("grain-*.jpg")
                if not path.is_symlink() and path.is_file()}

    session = BrowserCamera(camera, presets, photos)
    lock = session.camera_lock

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
            with session.lock:
                options = session.machine.settings.copy()
            dims = fit(size, options[Option.ASPECT]) if live and not instant else size
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    start = monotonic()
                    with lock:
                        if session.machine.current_state == State.SHUTDOWN:
                            break
                        if live:
                            if session.machine.current_state != State.VIEWFINDER or revision != session.revision:
                                break
                            session.apply_controls(options)
                        frame = camera.capture()
                    preview = render(frame, dims, settings, look if live or effects else "raw",
                                     grid=live and options[Option.GRID], instant=instant)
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
            instant = look in ("polaroid", "polaroid-bw")
            try:
                with lock:
                    if session.machine.current_state in (State.SHUTDOWN, State.CAPTURING):
                        return self.reply(b"Camera busy", status=409)
                    if action == "capture":
                        # Serialize full-size processing to bound memory across clients.
                        frame = camera.capture_still()
                        path, _ = save_capture(frame, size, presets[look], instant, still=True)
                    else:
                        frame = camera.capture()
                if action == "capture":
                    return self.reply(str(path).encode())
                preview = render(frame, size, presets[look], look, instant=instant)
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
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    camera = Arducam(args.camera)
    token = secrets.token_urlsafe(18)
    with ThreadingHTTPServer(("", args.port), viewfinder(camera, token)) as server:
        camera.start_preview()
        try:
            print(f"Open http://{socket.gethostname()}.local:{server.server_port}/{token}/", flush=True)
            controller = server.RequestHandlerClass.controller
            server.timeout = 0.5
            while True:
                server.handle_request()
                with controller.lock:
                    controller.tick()
                    if controller.machine.current_state == State.SHUTDOWN:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            server.RequestHandlerClass.controller.close()


if __name__ == "__main__":
    main()
