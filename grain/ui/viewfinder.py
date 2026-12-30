import cv2
import numpy as np

from ..core.menu import MENU, MenuOption as Option

ACCENT = (107, 204, 249)
DARK = (24, 24, 24)
WHITE = (255, 255, 255)
GUIDE_OPACITY = 0.35


def bar(image, left, right="", bottom=False):
    h, w = image.shape[:2]
    y = h - 24 if bottom else 0
    cv2.rectangle(image, (0, y), (w - 1, y + 23), DARK, -1)

    def width(text):
        return cv2.getTextSize(text, 0, .44, 1)[0][0]

    x = w - width(right) - 8
    if width(left) > x - 16:
        while left and width(left + "...") > x - 16:
            left = left[:-1]
        left += "..."
    for text, start, color in ((left, 8, WHITE), (right, x, ACCENT)):
        cv2.putText(image, text, (start, y + 17), 0, .44, color, 1, cv2.LINE_AA)


def viewfinder(image, snap, visible):
    s = snap.settings
    draw_ui(image, "", s[Option.GRID])
    if visible:
        mode = "FX" if s[Option.EFFECTS] else "LIVE"
        if s[Option.TIMER]:
            mode += f"   {s[Option.TIMER]}s"
        if not snap.saving:
            bar(image, snap.preset.upper().replace("-", " "), mode)
        bar(image, f"ISO {s[Option.ISO]}   {s[Option.EXPOSURE]:+.1f} EV",
            f"WB {s[Option.WHITE_BALANCE]}", True)
    if snap.saving:
        status = f"SAVING {snap.saving}" if snap.can_shoot else "BUFFER FULL"
        bar(image, snap.preset.upper().replace("-", " ") if visible else "", status)
    return image


def gallery(image, snap):
    bar(image, "GALLERY", f"{snap.photo_index + 1} / {snap.photo_count}")
    if snap.show_details:
        bar(image, snap.photo.name, bottom=True)
    return image


def draw_ui(frame, label, grid):
    h, w = frame.shape[:2]
    # Blend all guides once so intersections have the same opacity.
    cx, cy = w // 2, h // 2
    region = frame
    if not grid and w >= 41 and h >= 31:
        region = frame[cy-15:cy+16, cx-20:cx+21]
        cx, cy = 20, 15
    guides = region.copy()
    if grid:
        for i in (1, 2):
            x, y = w * i // 3, h * i // 3
            cv2.line(guides, (x, 0), (x, h), WHITE)
            cv2.line(guides, (0, y), (w, y), WHITE)

    cv2.rectangle(guides, (cx-20, cy-15), (cx+20, cy+15), WHITE, 1)
    cv2.addWeighted(guides, GUIDE_OPACITY, region, 1 - GUIDE_OPACITY, 0, dst=region)

    # Film preset
    if label:
        for color, thickness in ((0, 3), (255, 1)):
            cv2.putText(frame, label.upper(), (6, 16), cv2.FONT_HERSHEY_SIMPLEX,
                        min(0.45, w / 420), (color,) * 3, thickness, cv2.LINE_AA)

    return frame


def draw_menu(selected, settings, storage):
    image = np.full((240, 320, 3), 24, np.uint8)
    section = MENU[selected].section
    bar(image, section.upper(), f"{selected + 1} / {len(MENU)}")
    row = 0
    for index, item in enumerate(MENU):
        if item.section != section:
            continue
        y = 55 + row * 29
        row += 1
        color = (235, 235, 235)
        if index == selected:
            cv2.rectangle(image, (6, y-19), (313, y+6), ACCENT, -1)
            color = (20, 20, 20)
        value = item.format_value(settings[item]) if item.choices else ""
        if item is Option.STORAGE:
            value = storage
        width = cv2.getTextSize(value, 0, .47, 1)[0][0]
        for text, x in ((item.label, 13), (value, 305-width)):
            cv2.putText(image, text, (x, y), 0, .47, color, 1, cv2.LINE_AA)
    bar(image, "Turn to move", "Press to select", True)
    return image
