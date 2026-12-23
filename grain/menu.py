"""Menu order, choices and session defaults. The first choice is the default."""

from enum import Enum


class MenuOption(Enum):
    EXPOSURE = "Shooting", "Exposure", (0, 0.5, 1, 1.5, 2, -2, -1.5, -1, -0.5)
    ISO = "Shooting", "ISO", ("Auto", 100, 200, 400, 800, 1600)
    WHITE_BALANCE = "Shooting", "White balance", ("Auto", "Daylight", "Cloudy", "Tungsten")
    ASPECT = "Shooting", "Aspect ratio", ((4, 3), (3, 2), (16, 9), (1, 1))
    TIMER = "Shooting", "Self timer", (0, 2, 5, 10)
    DATE = "Shooting", "Date stamp", (False, True)
    GRID = "Display", "Grid", (False, True)
    EFFECTS = "Display", "Live effects", (False, True)
    REVIEW = "Display", "Image review", (3, 5, 10, 0, 1)
    BRIGHTNESS = "Display", "Brightness", (3, 4, 5, 1, 2)
    AUTO_OFF = "System", "Auto power off", (5, 10, 30, 0, 1)
    STORAGE = "System", "Storage", ()
    POWER_OFF = "System", "Power off", ()

    def __init__(self, section, label, choices):
        self.section = section
        self.label = label
        self.choices = choices

    def format_value(self, value):
        if self is MenuOption.EXPOSURE:
            return f"{value:+.1f} EV"
        if self is MenuOption.ASPECT:
            return "%d:%d" % value
        if isinstance(value, bool):
            return "On" if value else "Off"
        if self in (MenuOption.TIMER, MenuOption.REVIEW, MenuOption.AUTO_OFF):
            unit = "m" if self is MenuOption.AUTO_OFF else "s"
            return f"{value}{unit}" if value else "Off"
        return str(value)


MENU = tuple(MenuOption)
