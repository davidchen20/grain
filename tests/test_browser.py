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
                self.assertEqual(image.shape, (180, 320, 3))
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

                    with patch("grain.camera_test.save_jpeg", save):
                        client.request("POST", "/test/capture/modern-digicam")
                        path = client.getresponse().read().decode()
                        self.assertTrue(path.startswith("prints/"))
                        self.assertEqual(cv2.imread(str(Path(folder) / path)).shape, (720, 1280, 3))
                    photo = Path(folder) / path
                    with patch("grain.browser.Path", return_value=photo.parent):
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
