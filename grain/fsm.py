from enum import Enum, auto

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
    CAPTURE_SUCCESS = auto()
    CAPTURE_FAILED = auto()
    REVIEW_TIMEOUT = auto()
    ERROR_ACKNOWLEDGED = auto()
    FATAL_ERROR = auto()
    POWER_OFF = auto()

class PreviewMode(Enum):
    UNFILTERED = auto()
    FILTERED = auto()

class StateMachine:
    def __init__(self):
        self.current_state = State.VIEWFINDER
        self.preview_mode = PreviewMode.UNFILTERED
        self.selected_preset_index = 0
    
    def handle_event(self, event: Event):
        match self.current_state:
            case State.VIEWFINDER:
                # do shit
                pass
            case State.CAPTURING:
                # do shit
                pass
            case State.REVIEW:
                # do shit
                pass
            case State.GALLERY:
                # do shit
                pass
            case State.MENU:
                # do shit
                pass
            case State.ERROR:
                # do shit
                pass
            case State.SHUTDOWN:
                # do shit
                pass