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
one worker captures, processes and saves the image. It posts the saved path
or error back to the queue. The next step starts review or shows an error.
Leaving review clears its deadline. Both HTTP capture routes use this worker.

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
