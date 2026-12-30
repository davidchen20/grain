"""Camera lifecycle shared by the desktop and HTTP adapters."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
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


MAX_SHOTS = 2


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
    saving: int
    review_look: str | None

    @property
    def can_shoot(self):
        return self.saving < MAX_SHOTS and self.state in (
            State.VIEWFINDER, State.REVIEW, State.MENU, State.GALLERY)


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
        self.capture_directory = Path("prints")
        self.saving = 0
        self.reviews = deque()
        self.review_pending = False
        self.reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sensor")
        self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jpeg")
        self.camera_lock = Lock()
        self.controls = (0, "Auto", "Auto")
        self.notice = ""
        self._events = SimpleQueue()
        self._accepting = True
        self._snapshot = self._build_snapshot(self.last_input, 0)

    def post(self, event: Event, value=None):
        """Callbacks only enqueue events. The loop owns all FSM mutations."""
        snap = self._snapshot
        if event == Event.SHUTTER and (snap.state == State.CAPTURING or snap.saving >= MAX_SHOTS):
            return
        if self._accepting:
            self._events.put((event, value))

    def snapshot(self):
        return self._snapshot

    def _build_snapshot(self, now, revision):
        m = self.machine
        photo = review_look = None
        if m.current_state == State.GALLERY and self.album:
            photo = self.album[m.selected_photo_index]
        elif m.current_state == State.REVIEW:
            photo, review_look = self.reviews[0]
        return CameraSnapshot(
            m.current_state, self.names[m.selected_preset_index],
            MappingProxyType(m.settings.copy()), m.selected_menu_index, revision,
            m.selected_photo_index, m.show_photo_details, m.photo_count, photo,
            self.latest, max(0, ceil(self.shutter_at - now)) if self.pending else 0,
            self.error, self.saving, review_look)

    def _handle(self, event, value, now):
        m = self.machine
        before = m.current_state
        if event == Event.SHUTTER and self.saving >= MAX_SHOTS:
            return
        if event == Event.FRAME_READY:
            self.saving += 1
            m.handle_event(event)
            if self.error:
                # A previous write failed during this exposure.
                m.handle_event(Event.CAPTURE_FAILED)
            return
        if event == Event.CAPTURE_SUCCESS:
            self.saving -= 1
            path, look = value
            self.latest = Path(path)
            if before == State.GALLERY:
                self._refresh_gallery()
            if self.review_pending and m.settings[Option.REVIEW]:
                self.reviews.append((self.latest, look))
            return
        elif event == Event.SAVE_FAILED:
            self.saving -= 1
            if before == State.CAPTURING:
                self.error = str(value)
                return
            event = Event.CAPTURE_FAILED
        elif event != Event.CAPTURE_FAILED:
            self.last_input = now
            if event != Event.SHUTTER and before == State.VIEWFINDER:
                self.review_pending = False
                self.reviews.clear()
        if event == Event.SELECT_PRESET and before == State.VIEWFINDER and value in self.names:
            m.selected_preset_index = self.names.index(value)
        if event == Event.BACK and before == State.ERROR:
            event = Event.ERROR_ACKNOWLEDGED
        m.handle_event(event)
        if before == m.current_state:
            return
        if before == State.REVIEW:
            self.reviews.popleft()
        if m.current_state in (State.GALLERY, State.ERROR):
            self.reviews.clear()
            self.review_pending = False
        self.review_until = None
        self.error = None
        if m.current_state == State.CAPTURING:
            look = value if value in self.names else self.names[m.capture_preset_index]
            self.review_pending = True
            self.pending = (look, m.settings.copy())
            self.shutter_at = now + m.settings[Option.TIMER]
        elif m.current_state == State.GALLERY:
            self.album = []
            self._refresh_gallery()
        elif m.current_state == State.ERROR:
            self.error = str(value)
            self.last_input = now

    def _refresh_gallery(self):
        m = self.machine
        selected = self.album[m.selected_photo_index] if self.album else None
        self.album = sorted((Path(p) for p in self.photos().values()), reverse=True)
        m.photo_count = len(self.album)
        m.selected_photo_index = self.album.index(selected) if selected in self.album else 0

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
            self._handle(Event.REVIEW_TIMEOUT, None, now)
            changed = True
        # Start the next review only after processing all inputs and completions.
        # A later JPEG can finish while the current photo is still on screen.
        if m.current_state == State.VIEWFINDER and self.reviews:
            m.handle_event(Event.CAPTURE_SUCCESS)
            self.review_until = now + m.settings[Option.REVIEW]
            self.last_input = now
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
            look, settings = shot
            frame = self.reader.submit(self._acquire, settings)
            self.worker = self.writer.submit(self._save, frame, look, settings)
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

    def _still(self, settings):
        with self.camera_lock:
            return self._read(settings, still=True)

    def shoot(self, look, settings, *, directory=Path("prints"), metrics=None):
        """Synchronous capture for accuracy checks and benchmarks."""
        return self._develop(self._still(settings), look, settings, directory, metrics)

    def _develop(self, frame, look, settings, directory, metrics=None, captured_at=None):
        preset = self.presets[look] if self.presets is not None else load_preset(look)
        path, _ = save_capture(frame, settings[Option.ASPECT], preset,
                               look.startswith("polaroid"), still=not self.webcam,
                               date_stamp=settings[Option.DATE], directory=directory, metrics=metrics,
                               captured_at=captured_at)
        return path

    def _acquire(self, settings):
        try:
            frame = self._still(settings)
        except Exception as error:
            self.post(Event.CAPTURE_FAILED, str(error))
            return None
        captured_at = datetime.now()
        self.post(Event.FRAME_READY)
        return frame, captured_at

    def _save(self, acquisition, look, settings):
        shot = acquisition.result()
        if shot is None:
            return None
        frame, captured_at = shot
        try:
            path = self._develop(frame, look, settings, self.capture_directory,
                                 captured_at=captured_at)
        except Exception as error:
            self.post(Event.SAVE_FAILED, str(error))
            return None
        self.post(Event.CAPTURE_SUCCESS, (path, look))
        return path

    def close(self):
        if not self._accepting:
            return
        self._accepting = False
        self.pending = None
        self.machine.handle_event(Event.STOP)
        self._snapshot = self._build_snapshot(monotonic(), self._snapshot.revision + 1)
        self.reader.shutdown(wait=True)
        self.writer.shutdown(wait=True)
        self.saving = 0
        self._snapshot = self._build_snapshot(monotonic(), self._snapshot.revision + 1)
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
