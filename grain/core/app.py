"""Camera lifecycle shared by the desktop and HTTP adapters."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from math import ceil
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Lock
from time import monotonic
from types import MappingProxyType
from typing import Mapping

from .fsm import Event, State, StateMachine
from ..imaging import save_capture, webcam_adjust
from .menu import MenuOption as Option
from ..preset import load_preset
from ..storage import photos


@dataclass(frozen=True)
class CameraSnapshot:
    state: State
    preset: str
    settings: Mapping[Option, object]
    menu_index: int
    revision: int = field(compare=False)
    photo_index: int
    show_details: bool
    photo_count: int
    photo: Path | None
    latest: Path | None
    countdown: int
    error: str | None


class CameraApp:
    def __init__(self, presets, store=None, *, camera=None, machine=None, webcam=False,
                 list_photos=photos, now=None, gpio=None, display=None):
        self.presets = presets if isinstance(presets, Mapping) else None
        self.names = tuple(presets)
        self.machine = machine or StateMachine(len(presets))
        self.store = store
        if store:
            store.load(self.machine)
        self.camera = camera
        self.webcam = webcam
        self.gpio = gpio
        self.display = display
        self.photos = list_photos
        self.album = []
        self.latest = self.error = None
        self.last_input = monotonic() if now is None else now
        self.review_until = self.shutter_at = None
        self.pending = None
        self.worker = None
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.camera_lock = Lock()
        self.controls = (0, "Auto", "Auto")
        self.notice = ""
        self._events = SimpleQueue()
        self._accepting = True
        self._snapshot = self._build_snapshot(self.last_input, 0)

    def post(self, event: Event, value=None):
        """Callbacks only enqueue events. The loop owns all FSM mutations."""
        if event == Event.SHUTTER and self._snapshot.state == State.CAPTURING:
            return
        if self._accepting:
            self._events.put((event, value))

    def snapshot(self):
        return self._snapshot

    def _build_snapshot(self, now, revision):
        m = self.machine
        photo = None
        if m.current_state == State.GALLERY and self.album:
            photo = self.album[m.selected_photo_index]
        elif m.current_state == State.REVIEW:
            photo = self.latest
        return CameraSnapshot(
            m.current_state, self.names[m.selected_preset_index],
            MappingProxyType(m.settings.copy()), m.selected_menu_index, revision,
            m.selected_photo_index, m.show_photo_details, m.photo_count, photo,
            self.latest, max(0, ceil(self.shutter_at - now)) if self.pending else 0,
            self.error)

    def _handle(self, event, value, now):
        m = self.machine
        before = m.current_state
        if event not in (Event.CAPTURE_SUCCESS, Event.CAPTURE_FAILED):
            self.last_input = now
        if event == Event.SELECT_PRESET and before == State.VIEWFINDER and value in self.names:
            m.selected_preset_index = self.names.index(value)
        if event == Event.BACK and before == State.ERROR:
            event = Event.ERROR_ACKNOWLEDGED
        m.handle_event(event)
        if before == m.current_state:
            return
        self.review_until = None
        self.error = None
        if m.current_state == State.CAPTURING:
            look = value if value in self.names else self.names[m.capture_preset_index]
            self.pending = (look, m.settings.copy())
            self.shutter_at = now + m.settings[Option.TIMER]
        elif m.current_state == State.GALLERY:
            self.album = sorted((Path(p) for p in self.photos().values()), reverse=True)
            m.photo_count = len(self.album)
        elif m.current_state == State.REVIEW:
            self.latest = Path(value)
            self.review_until = now + m.settings[Option.REVIEW]
            self.last_input = now
        elif m.current_state == State.ERROR:
            self.error = str(value)
            self.last_input = now

    def step(self, now):
        """Drain one batch under the adapter's single controller loop."""
        if not self._accepting:
            return self._snapshot
        m = self.machine
        changed = False
        while m.current_state != State.SHUTDOWN:
            try:
                event, value = self._events.get_nowait()
            except Empty:
                break
            self._handle(event, value, now)
            changed = True
        if self.review_until is not None and now >= self.review_until:
            m.handle_event(Event.REVIEW_TIMEOUT)
            self.review_until = None
            changed = True
        idle = m.settings[Option.AUTO_OFF] * 60
        if idle and now - self.last_input >= idle:
            m.handle_event(Event.IDLE_TIMEOUT)
        if m.current_state == State.SHUTDOWN:
            self.close()
            return self._snapshot
        shot = None
        if self.pending and now >= self.shutter_at:
            shot, self.pending = self.pending, None
            changed = True
        if changed or self.pending:
            updated = self._build_snapshot(now, self._snapshot.revision + 1)
            if updated != self._snapshot:
                self._snapshot = updated
                if self.store:
                    self.store.save_if_changed(m)
        if shot:
            self.worker = self.executor.submit(self._capture, *shot)
        return self._snapshot

    def _read(self, settings, still=False):
        controls = (settings[Option.EXPOSURE], settings[Option.ISO], settings[Option.WHITE_BALANCE])
        if self.webcam:
            read = self.camera.capture if still else self.camera.capture_preview
            return webcam_adjust(read(), *controls)
        if controls != self.controls:
            missing = self.camera.set_shooting(*controls)
            self.controls = controls
            self.notice = "Unavailable: " + ", ".join(sorted(missing)) if missing else ""
        return self.camera.capture_still() if still else self.camera.capture()

    def preview(self, revision=None):
        with self.camera_lock:
            snap = self.snapshot()
            if snap.state != State.VIEWFINDER or (revision is not None and revision != snap.revision):
                return None
            return self._read(snap.settings)

    def shoot(self, look, settings, *, directory=Path("prints"), metrics=None):
        with self.camera_lock:
            frame = self._read(settings, still=True)
        preset = self.presets[look] if self.presets is not None else load_preset(look)
        path, _ = save_capture(frame, settings[Option.ASPECT], preset,
                               look.startswith("polaroid"), still=not self.webcam,
                               date_stamp=settings[Option.DATE], directory=directory, metrics=metrics)
        return path

    def _capture(self, look, settings):
        try:
            path = self.shoot(look, settings)
        except Exception as error:
            self.post(Event.CAPTURE_FAILED, str(error))
            return None
        self.post(Event.CAPTURE_SUCCESS, path)
        return path

    def close(self):
        if not self._accepting:
            return
        self._accepting = False
        self.pending = None
        self.machine.handle_event(Event.STOP)
        self._snapshot = self._build_snapshot(monotonic(), self._snapshot.revision + 1)
        self.executor.shutdown(wait=True)
        if self.store:
            self.store.save_if_changed(self.machine)
        try:
            with self.camera_lock:
                if self.camera is not None:
                    self.camera.end_preview()
        finally:
            try:
                if self.gpio:
                    self.gpio.close()
            finally:
                if self.display:
                    self.display.close()
