from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from grain.browser import viewfinder
from grain.storage import save_jpeg


class BrowserTests(unittest.TestCase):
    def test_preview_and_capture(self):
        camera = Mock()
        camera.capture.return_value = np.full((480, 640, 3), 120, dtype=np.uint8)
        camera.capture_still.return_value = np.full((720, 1280, 3), 120, dtype=np.uint8)
        with ThreadingHTTPServer(("127.0.0.1", 0), viewfinder(camera, "test")) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,))
            thread.start()
            client = HTTPConnection(*server.server_address, timeout=5)
            try:
                client.request("GET", "/preview/raw")
                self.assertEqual(client.getresponse().status, 404)
                camera.capture.assert_not_called()
                client.request("GET", "/test/preview/modern-digicam")
                data = client.getresponse().read()
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                self.assertEqual(image.shape, (240, 320, 3))
                client.request("GET", "/test/preview/polaroid-expired")
                data = client.getresponse().read()
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                np.testing.assert_allclose(image[:, :32], 16, atol=2)
                for mode in ("fast", "effects"):
                    client.request("GET", f"/test/{mode}/modern-digicam")
                    with client.getresponse() as stream:
                        for _ in range(2):
                            self.assertEqual(stream.readline(), b"--frame\r\n")
                            self.assertEqual(stream.readline(), b"Content-Type: image/jpeg\r\n")
                            length = int(stream.readline().split()[-1])
                            self.assertEqual(stream.readline(), b"\r\n")
                            data = stream.read(length)
                            self.assertTrue(data.startswith(b"\xff\xd8"))
                            self.assertEqual(stream.readline(), b"\r\n")
                with TemporaryDirectory() as folder:
                    def save(path, photo, quality):
                        save_jpeg(Path(folder) / path, photo, quality)

                    with patch("grain.imaging.save_jpeg", save):
                        client.request("POST", "/test/capture/modern-digicam")
                        path = client.getresponse().read().decode()
                        self.assertTrue(path.startswith("prints/"))
                        self.assertEqual(cv2.imread(str(Path(folder) / path)).shape, (720, 960, 3))
                    photo = Path(folder) / path
                    with patch("grain.storage.Path", return_value=photo.parent):
                        client.request("GET", "/test/photos")
                        self.assertIn(photo.name.encode(), client.getresponse().read())
                        client.request("GET", "/test/photos/" + photo.name)
                        self.assertEqual(client.getresponse().read(), photo.read_bytes())
                        client.request("GET", "/test/photos/../browser.py")
                        self.assertEqual(client.getresponse().status, 404)
            finally:
                client.close()
                server.shutdown()
                thread.join()

    def test_remote_controls(self):
        import json
        from threading import Event

        camera = Mock()
        camera.capture.return_value = np.zeros((240, 320, 3), np.uint8)
        release = Event()
        camera.capture_still.side_effect = lambda: release.wait(3)
        handler = viewfinder(camera, "token")
        session = handler.controller
        session.photos = lambda: {name: Path(name) for name in ("grain-1.jpg", "grain-2.jpg")}
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,))
            thread.start()
            client = HTTPConnection(*server.server_address, timeout=5)

            def send(action=None):
                if action:
                    client.request("POST", "/token/event/" + action)
                else:
                    client.request("GET", "/token/state")
                with client.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    return json.loads(response.read())

            try:
                client.request("POST", "/token/event/CAPTURE_SUCCESS")
                self.assertEqual(client.getresponse().status, 400)
                self.assertEqual(send("ENCODER_CW")["look"], "sony-cyber-shot")
                self.assertTrue(send("ENCODER_PRESS")["effects"])
                self.assertEqual(send("ENCODER_HOLD")["section"], "Shooting")
                self.assertEqual(send("ENCODER_CW")["selected"], "ISO")
                self.assertEqual(send("ENCODER_PRESS")["rows"][1][1], "100")
                camera.set_shooting.return_value = set()
                self.assertEqual(send("BACK")["state"], "VIEWFINDER")
                client.request("GET", "/token/live?v=5")
                with client.getresponse() as stream:
                    self.assertEqual(stream.readline(), b"--frame\r\n")
                camera.set_shooting.assert_called_with(0, 100, "Auto")
                self.assertEqual(send("GALLERY")["photo"], "grain-2.jpg")
                self.assertEqual(send("ENCODER_CCW")["photo"], "grain-1.jpg")
                self.assertTrue(send("ENCODER_PRESS")["details"])
                with patch("grain.core.app.save_capture", return_value=(Path("grain-3.jpg"), None)) as save:
                    self.assertEqual(send("SHUTTER")["state"], "CAPTURING")
                    self.assertEqual(send("SHUTTER")["state"], "CAPTURING")
                    release.set()
                    session.worker.result(timeout=3)
                    camera.capture_still.assert_called_once()
                    self.assertIs(save.call_args.args[2], session.presets["sony-cyber-shot"])
                    self.assertEqual(send()["state"], "REVIEW")
                    self.assertEqual(send()["latest"], "grain-3.jpg")
                    session.review_until = 0
                    self.assertEqual(send()["state"], "VIEWFINDER")
                camera.capture_still.side_effect = RuntimeError("busy")
                send("SHUTTER")
                session.worker.result(timeout=3)
                self.assertEqual(send()["state"], "ERROR")
                self.assertEqual(send("BACK")["state"], "VIEWFINDER")
                send("ENCODER_HOLD")
                send("ENCODER_CCW")
                send("ENCODER_CCW")
                self.assertEqual(send("ENCODER_PRESS")["state"], "SHUTDOWN")
            finally:
                release.set()
                client.close()
                server.shutdown()
                thread.join()
                session.close()
