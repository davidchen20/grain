"""Landscape displays consume 320 x 240 OpenCV BGR frames."""
from contextlib import ExitStack
from time import sleep
from typing import Protocol

import cv2
import numpy as np

SIZE = (320, 240)


class Display(Protocol):
    def show(self, frame: np.ndarray) -> None: ...
    def poll(self, delay_ms: int) -> int: ...
    def close(self) -> None: ...


class RGB565:
    def __init__(self):
        self.pixels = np.empty(SIZE[::-1], dtype=">u2")
        self.channel = np.empty(SIZE[::-1], dtype=np.uint16)

    def pack(self, frame):
        # Pack directly from BGR into a reusable big-endian wire buffer.
        p, c = self.pixels, self.channel
        np.bitwise_and(frame[..., 2], 248, out=c)
        np.left_shift(c, 8, out=p)
        np.bitwise_and(frame[..., 1], 252, out=c)
        c <<= 3
        p |= c
        np.right_shift(frame[..., 0], 3, out=c)
        p |= c
        return p


class SimulatedPanel:
    """Model a synchronous full-frame transfer, independent of desktop scaling."""

    def __init__(self, speed):
        self.encoder = RGB565()
        self.seconds = self.encoder.pixels.nbytes * 8 / speed
        self.image = np.empty((*SIZE[::-1], 3), dtype=np.uint8)
        # Expand each possible RGB565 word to BGR, preserving black and white.
        words = np.arange(65536, dtype=np.uint16)
        self.palette = np.empty((65536, 3), dtype=np.uint8)
        for channel, shift, bits in ((0, 0, 5), (1, 5, 6), (2, 11, 5)):
            value = (words >> shift) & ((1 << bits) - 1)
            self.palette[:, channel] = (value << (8 - bits)) | (value >> (2 * bits - 8))

    def transfer(self, frame):
        pixels = self.encoder.pack(frame)
        sleep(self.seconds)
        np.take(self.palette, pixels, axis=0, out=self.image, mode="clip")
        return self.image


class DesktopDisplay:
    def __init__(self, scale=1, panel=None):
        self.panel = panel
        self.scale = scale
        cv2.namedWindow("Grain")

    def show(self, frame):
        if self.panel is not None:
            frame = self.panel.transfer(frame)
        if self.scale != 1:
            frame = cv2.resize(frame, None, fx=self.scale, fy=self.scale,
                               interpolation=cv2.INTER_NEAREST)
        cv2.imshow("Grain", frame)

    def poll(self, delay_ms):
        key = cv2.waitKey(delay_ms)
        if cv2.getWindowProperty("Grain", cv2.WND_PROP_VISIBLE) == 0:
            return 27
        return key & 255

    def close(self):
        cv2.destroyWindow("Grain")


class ST7789Display:
    def __init__(self, speed=8_000_000):
        import spidev
        from gpiozero import DigitalOutputDevice

        self.encoder = RGB565()
        with ExitStack() as stack:
            self.cs, self.dc, reset = [
                stack.enter_context(DigitalOutputDevice(pin, initial_value=True))
                for pin in (16, 5, 6)
            ]
            self.spi = spidev.SpiDev()
            self.spi.open(0, 0)  # SPI0 SCLK 11, MOSI 10, manual CS
            stack.callback(self.spi.close)
            self.spi.mode = 0
            self.spi.no_cs = True
            self.spi.max_speed_hz = speed
            reset.off()
            sleep(.02)
            reset.on()
            sleep(.12)
            self._command(0x11)  # sleep out
            sleep(.12)
            self._command(0x36, b"\x60")  # MV | MX, landscape RGB
            self._command(0x3A, b"\x55")  # RGB565
            self._command(0x21)  # inversion on
            self._command(0x2A, b"\x00\x00\x01\x3f")
            self._command(0x2B, b"\x00\x00\x00\xef")
            self._command(0x29)
            self.resources = stack.pop_all()

    def _command(self, code, data=None):
        self.cs.off()
        try:
            self.dc.off()
            self.spi.writebytes([code])
            if data is not None:
                self.dc.on()
                self.spi.writebytes2(data)
        finally:
            self.cs.on()

    def show(self, frame):
        p = self.encoder.pack(frame)
        self._command(0x2C, memoryview(p).cast("B"))

    def poll(self, delay_ms):
        sleep(delay_ms / 1000)
        return -1

    def close(self):
        with self.resources:
            self._command(0x28)
