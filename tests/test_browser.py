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
                with TemporaryDirectory() as folder:
                    def save(path, photo, quality):
                        save_jpeg(Path(folder) / path, photo, quality)

                    with patch("grain.camera_test.save_jpeg", save):
                        client.request("POST", "/test/capture/raw")
                        path = client.getresponse().read().decode()
                        self.assertTrue(path.startswith("prints/"))
                        self.assertEqual(cv2.imread(str(Path(folder) / path)).shape, (480, 640, 3))
            finally:
                client.close()
                server.shutdown()
                thread.join()
