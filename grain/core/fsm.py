from enum import Enum, auto

from .menu import MENU, MenuOption


class State(Enum):
    VIEWFINDER = auto()
    CAPTURING = auto()
    REVIEW = auto()
    GALLERY = auto()
    MENU = auto()
    ERROR = auto()
    SHUTDOWN = auto()

class Event(Enum):
    ENCODER_CW = auto()
    ENCODER_CCW = auto()
    ENCODER_PRESS = auto()
    ENCODER_HOLD = auto()
    SHUTTER = auto()
    GALLERY = auto()
    BACK = auto()
    FRAME_READY = auto()
    SAVE_FAILED = auto()
    CAPTURE_SUCCESS = auto()
    CAPTURE_FAILED = auto()
    REVIEW_TIMEOUT = auto()
    ERROR_ACKNOWLEDGED = auto()
    FATAL_ERROR = auto()
    POWER_OFF = auto()
    IDLE_TIMEOUT = auto()
    SELECT_PRESET = auto()
    TOGGLE_GRID = auto()
    STOP = auto()

class PreviewMode(Enum):
    UNFILTERED = auto()
    FILTERED = auto()

class StateMachine:
    def __init__(self, preset_count: int):
        if preset_count <= 0:
            raise ValueError("preset_count must be positive")
        self.current_state = State.VIEWFINDER
        self.settings = {item: item.choices[0] for item in MENU if item.choices}
        self.selected_menu_index = 0
        self.preset_count = preset_count
        self.selected_preset_index = 0
        self.capture_preset_index = None
        self.show_photo_details = False
        self.photo_count = 0
        self.selected_photo_index = 0

    @property
    def preview_mode(self):
        return PreviewMode.FILTERED if self.settings[MenuOption.EFFECTS] else PreviewMode.UNFILTERED

    def cycle_setting(self, item: MenuOption):
        if item.choices:
            index = item.choices.index(self.settings[item])
            self.settings[item] = item.choices[(index + 1) % len(item.choices)]

    def handle_event(self, event: Event) -> None:
        match self.current_state, event:
            case _, Event.STOP:
                self.current_state = State.SHUTDOWN

            case State.VIEWFINDER, Event.TOGGLE_GRID:
                self.cycle_setting(MenuOption.GRID)

            case (State.VIEWFINDER | State.REVIEW | State.GALLERY | State.MENU, Event.SHUTTER):
                self.capture_preset_index = self.selected_preset_index
                self.current_state = State.CAPTURING

            case (State.VIEWFINDER | State.REVIEW | State.MENU, Event.GALLERY):
                self.current_state = State.GALLERY
                self.selected_photo_index = 0

            case (State.REVIEW | State.GALLERY | State.MENU, Event.BACK):
                self.current_state = State.VIEWFINDER

            case State.VIEWFINDER, Event.ENCODER_HOLD:
                self.current_state = State.MENU

            case State.VIEWFINDER, Event.ENCODER_PRESS:
                self.cycle_setting(MenuOption.EFFECTS)

            case State.MENU, Event.ENCODER_CW | Event.ENCODER_CCW:
                step = 1 if event == Event.ENCODER_CW else -1
                self.selected_menu_index = (self.selected_menu_index + step) % len(MENU)

            case State.MENU, Event.ENCODER_PRESS:
                item = MENU[self.selected_menu_index]
                if item is MenuOption.POWER_OFF:
                    self.current_state = State.SHUTDOWN
                else:
                    self.cycle_setting(item)

            case State.CAPTURING, Event.FRAME_READY:
                self.current_state = State.VIEWFINDER

            case State.VIEWFINDER, Event.CAPTURE_SUCCESS:
                self.current_state = State.REVIEW

            case (State.CAPTURING | State.VIEWFINDER | State.GALLERY | State.MENU | State.REVIEW), Event.CAPTURE_FAILED:
                self.current_state = State.ERROR

            case State.REVIEW, Event.REVIEW_TIMEOUT:
                self.current_state = State.VIEWFINDER

            case State.GALLERY, Event.ENCODER_CW | Event.ENCODER_CCW:
                if self.photo_count > 0:
                    step = 1 if event == Event.ENCODER_CW else -1
                    self.selected_photo_index = (self.selected_photo_index + step) % self.photo_count

            case State.GALLERY, Event.ENCODER_PRESS:
                self.show_photo_details = not self.show_photo_details

            case (State.VIEWFINDER | State.GALLERY | State.MENU | State.REVIEW | State.ERROR, Event.IDLE_TIMEOUT):
                self.current_state = State.SHUTDOWN

            case State.MENU, Event.POWER_OFF:
                self.current_state = State.SHUTDOWN

            case State.ERROR, Event.ERROR_ACKNOWLEDGED:
                self.current_state = State.VIEWFINDER

            case State.ERROR, Event.FATAL_ERROR:
                self.current_state = State.SHUTDOWN

            case State.VIEWFINDER, Event.ENCODER_CW:
                self.selected_preset_index = (self.selected_preset_index + 1) % self.preset_count

            case State.VIEWFINDER, Event.ENCODER_CCW:
                self.selected_preset_index = (self.selected_preset_index - 1) % self.preset_count

            # Unmatched events are ignored, including all events in SHUTDOWN.
