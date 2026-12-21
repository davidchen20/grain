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

from .camera import Arducam
from .camera_test import LOOKS, render, save_capture
from .preset import load_preset


def viewfinder(camera, token):
    lock = Lock()
    size = (320, 240)
    presets = {name: load_preset(name) for name in LOOKS}
    options = "".join(f'<option value="{name}">{name.replace("-", " ").title()}</option>'
                      for name in LOOKS)
    page = Path(__file__).with_name("browser.html").read_text().replace("OPTIONS", options).encode()
    root = f"/{token}/"

    def photos():
        return {path.name: path for path in Path("prints").glob("grain-*.jpg")
                if not path.is_symlink() and path.is_file()}

    class Handler(BaseHTTPRequestHandler):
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

        def stream(self, look, effects):
            if look not in presets:
                return self.reply(b"Not found", status=404)
            instant = look.startswith("polaroid")
            settings = presets[look] if effects else None
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    start = monotonic()
                    with lock:
                        frame = camera.capture()
                    preview = render(frame, size, settings, look if effects else "raw", instant=instant)
                    ok, jpeg = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if not ok:
                        break
                    header = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {jpeg.size}\r\n\r\n"
                    self.wfile.write(header.encode() + jpeg.tobytes() + b"\r\n")
                    sleep(max(0, start + 1 / 24 - monotonic()))
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            self.frame("capture")

        def frame(self, action):
            prefix = root + action + "/"
            look = self.path.removeprefix(prefix)
            if not self.path.startswith(prefix) or look not in presets:
                return self.reply(b"Not found", status=404)
            instant = look in ("polaroid", "polaroid-bw")
            try:
                with lock:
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
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            camera.end_preview()


if __name__ == "__main__":
    main()
