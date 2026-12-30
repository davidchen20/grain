# Shared camera controller

Both the desktop simulator and browser use [CameraApp](../grain/core/app.py).
Each process has its own controller. All clients of one browser server share
the same camera session.

## Event loop

- Input adapters call `post(event, value)` to enqueue events. Only the controller
  advances the state machine. The browser restricts public inputs to button
  events and known preset names.
- `step(monotonic())` drains the queue and checks self-timer, review and idle
  deadlines. Desktop calls it between frames. The browser serializes requests
  and server timer ticks with a lock. The worker never needs this lock.
- `snapshot()` returns the latest immutable view of the camera state. Its
  revision changes when visible values change. Static screens can reuse
  their previous rendering. Gallery entries refresh on entry, newest first.
- `preview(revision)` acquires the camera lock and returns a frame only for a
  current viewfinder request. Rendering and HTTP writes happen outside the lock.

## Capture and shutdown

The shutter freezes the selected look and settings. At the timer deadline,
the sensor thread reads a still under the camera lock. It posts FRAME_READY
to resume the viewfinder, then hands the frame and timestamp to a single
JPEG writer via a Future. The writer processes photos in order outside
the camera lock and posts completion or failure to the controller.
Neither worker mutates the FSM.

One active exposure and one earlier save, or two pending saves, use all
available slots. Each 4608×2592 RGB frame alone occupies about 34 MiB.
Only one photo is developed at a time. The controller queues completed
paths and their looks in capture order. The current review uses the head
of that queue, independently of the most recent save. Back or timeout
advances to the next ready photo with a fresh deadline. The gallery
cancels pending reviews. The legacy HTTP capture endpoint waits for the requested JPEG,
while live clients can continue to request frames.

`close()` stops accepting inputs, cancels an unstarted countdown, waits for
active writes, retries settings persistence, then closes the camera and any
attached GPIO and display adapters. The desktop launcher destroys OpenCV
windows on exit. The browser and desktop leave Linux running.

## Physical controls

With `--gpio`, both launchers attach [GPIOControls](../grain/devices/gpio.py) to
`CameraApp.post`. GPIO Zero decodes quadrature transitions and debounces the
buttons. The encoder button emits a short press on release or one hold after
600 ms. The browser ticks the controller even without HTTP requests.
The adapter releases all pins on close.

## Display loop

The desktop and ST7789 backends share the [display interface](../grain/ui/display.py)
and consume 320×240 BGR frames. The launcher polls for input on the controller
thread while a single preview worker acquires and processes one frame at a time.
It discards frames whose snapshot revision has changed. Still capture uses
the existing camera lock and a separate worker. SPI transfers are synchronous.
