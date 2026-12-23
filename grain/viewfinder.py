import cv2

WHITE = (255, 255, 255)
GUIDE_OPACITY = 0.35


def draw_ui(frame, label, grid):
    h, w = frame.shape[:2]
    # Blend all guides once so intersections have the same opacity.
    guides = frame.copy()
    if grid:
        for i in (1, 2):
            x, y = w * i // 3, h * i // 3
            cv2.line(guides, (x, 0), (x, h), WHITE)
            cv2.line(guides, (0, y), (w, y), WHITE)

    cx, cy = w // 2, h // 2
    cv2.rectangle(guides, (cx-20, cy-15), (cx+20, cy+15), WHITE, 1)
    cv2.addWeighted(guides, GUIDE_OPACITY, frame, 1 - GUIDE_OPACITY, 0, dst=frame)

    # Film preset
    if label:
        for color, thickness in ((0, 3), (255, 1)):
            cv2.putText(frame, label.upper(), (6, 16), cv2.FONT_HERSHEY_SIMPLEX,
                        min(0.45, w / 420), (color,) * 3, thickness, cv2.LINE_AA)

    # Battery
    cv2.rectangle(frame, (w-32, 8), (w-10, 18), WHITE, 1)
    cv2.rectangle(frame, (w-30, 10), (w-16, 16), WHITE, -1)

    # Shot counter
    cv2.putText(frame, "023", (w-35, h-10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, WHITE, 1)

    return frame


def draw_menu(selected, settings, storage):
    import numpy as np
    from .menu import MENU, MenuOption

    image = np.full((240, 320, 3), 24, np.uint8)
    section = MENU[selected].section
    accent = (107, 204, 249)
    cv2.putText(image, section.upper(), (12, 25), 0, .55, accent, 1, cv2.LINE_AA)
    row = 0
    for index, item in enumerate(MENU):
        if item.section != section:
            continue
        y = 55 + row * 29
        row += 1
        color = (235, 235, 235)
        if index == selected:
            cv2.rectangle(image, (6, y-19), (313, y+6), accent, -1)
            color = (20, 20, 20)
        value = item.format_value(settings[item]) if item.choices else ""
        if item is MenuOption.STORAGE:
            value = storage
        width = cv2.getTextSize(value, 0, .47, 1)[0][0]
        for text, x in ((item.label, 13), (value, 305-width)):
            cv2.putText(image, text, (x, y), 0, .47, color, 1, cv2.LINE_AA)
    cv2.putText(image, "W/S Move     Enter Select     B Back", (12, 228),
                0, .42, accent, 1, cv2.LINE_AA)
    return image
