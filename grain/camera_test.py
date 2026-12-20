import cv2
from grain.camera import WebCamera

camera = WebCamera()

try:
    camera.start_preview()

    while True:
        frame = camera.capture()

        cv2.imshow(
            "Grain",
            cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        )

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    camera.end_preview()
    cv2.destroyAllWindows()