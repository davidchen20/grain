# Grain

Develop existing photos into film-inspired JPEGs on Linux. Run from the project root with Python 3.10 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m grain -i input/photo.jpg -o prints/modern.jpg -p modern-digicam --seed 42
python -m grain -i input/photo.jpg -o prints/sony.jpg -p sony-cyber-shot --seed 42
python -m grain --help
python -m unittest -v
```

Use a new output filename for each export. Grain creates missing parent directories and refuses to overwrite files. JPEG quality defaults to 95 and accepts `--quality 1` through `--quality 100`. Set a nonnegative seed to repeat the grain pattern.

## Compare presets

```sh
python -m grain compare --input input/
python -m grain compare -i input/photo.jpg -o comparisons/round-2 --seed 42
```

Grain writes one labeled JPEG contact sheet per readable photo to
`comparisons/` by default. It scans only the top level of a folder and
prints the output paths. Repeated runs create numbered files.

Raw appears first, followed by the other bundled presets alphabetically.
Every tile uses the same framing and grain seed (default 42). The longest
edge is capped at 640 pixels before processing. Grain, sharpening and glow
can look different at full resolution. Instant presets omit the square crop,
paper border and date so you can compare the same parts of each image.

## Looks

- **modern-digicam** is the default. Warm midtones and broad, soft highlight glow. The old name `nostalgia-400` still works.
- **sony-cyber-shot** takes inspiration from early Sony compacts. Expect cooler color, punchier saturation, crisp detail and brighter whites. It keeps the input resolution and does not emulate a particular model.
- **raw** preserves input pixels before JPEG compression. The old name `neutral` still works.

Copy a JSON file from `grain/presets/` and pass its path with `-p ./my-look.json`. All settings are optional. For example, this preset lifts the blacks, softens highlights and adds fine grain.

```json
{
  "curve": [0.06, 0.26, 0.51, 0.76, 0.96],
  "grain": 0.018
}
```

| Setting | Meaning | Range |
| --- | --- | --- |
| exposure | Stops in linear light | −5 to 5 |
| white_balance | Linear RGB gains | Three values from 0 to 4 |
| contrast | Multiplier around encoded midgray | 0 to 3 |
| curve | Output levels at evenly spaced inputs from black to white, linearly interpolated | Two or more values from 0 to 1 |
| saturation | Color multiplier around luma | 0 to 3 |
| shadows, highlights | RGB offsets weighted toward dark or bright tones | Three values each from −1 to 1 |
| lut | Path relative to preset or absolute | 3D .cube with a 0–1 domain and red changing fastest |
| bloom | Diffuse highlight glow | 0 to 1 |
| bloom_threshold | Minimum luma for bloom and halation, default 0.72 | 0 to 0.99 |
| bloom_softness | Shared mask exponent, lower values include more midtones above threshold, default 2 | 0.1 to 5 |
| bloom_radius | Gaussian sigma as a fraction of the shorter side. Enables three overlapping blurs at 0.25×, 1× and 3× this radius. Omit for the original single blur. | 0.001 to 0.2 |
| halation_radius | Warm halo sigma as a fraction of the shorter side, default 0.004 | 0.001 to 0.2 |
| halation | Warm light around bright edges | 0 to 1 |
| vignette | Corner darkening | 0 to 1 |
| grain | Monochrome noise standard deviation at midgray | 0 to 0.2 |

## Processing

FileCamera decodes an image through OpenCV and implements the Camera protocol. Arducam and WebCamera return the same uint8 RGB array. The pipeline assumes sRGB and applies the settings in the order above, with bloom and halation calculated together. LUT interpolation is trilinear. Storage handles JPEG encoding separately.

Use standard sRGB photos. The desktop pipeline converts input to 8-bit RGB and does not preserve metadata, alpha or embedded color profiles. RAW and hardware capture are outside this version.

## Instant film

Use a preset on its own to keep the full image. Add `--frame instant` to center-crop a square before processing and surround it with textured, off-white paper. The lower margin is wider for an optional date. Supply the date yourself in YYYY-MM-DD format to print it as MM.DD.YY.

```sh
python -m grain -i photo.jpg -o prints/full.jpg -p polaroid
python -m grain -i photo.jpg -o prints/instant.jpg -p polaroid-expired --frame instant --seed 42
python -m grain -i photo.jpg -o prints/dated.jpg -p cinematic-dream --frame instant --date 2026-12-19
```

| Preset | Look |
| --- | --- |
| polaroid | Cool blue shadows, creamy whites, rich reds and softened print detail |
| polaroid-expired | Uneven color, magenta shadows and heavier grain |
| polaroid-bw | Soft monochrome with pronounced grain |

Any preset can use `softness` (0–0.005), the Gaussian blur sigma as a fraction of the shorter image dimension, and `development` (0–0.15), the strength of broad random RGB variations. Both default to zero. Film presets also accept `print_softness` (0–0.005), a final blur relative to the shorter side that leaves the frame untouched. A fixed seed repeats development variations, grain and paper texture.

## Digicam pipeline

Set `"pipeline": "digicam"` in a JSON preset, or use `modern-digicam` or `sony-cyber-shot`. These share linear exposure, optics, selective saturation, three-way grading and LUT support with film. Both require nondecreasing curve points. The digital path clips at sensor white and uses a piecewise linear tone curve. Bloom and halation remain optional.

Grain starts with processed sRGB photos. It approximates a camera pipeline without reconstructing a Bayer mosaic or recovering clipped RAW data. The settings are creative choices and have no measured ISO calibration.

1. Decode to linear light, adjust exposure and simulate lens shading, softness and highlight scatter.
2. Clip at sensor white and add noise with a read-noise floor and a term proportional to the square root of linear brightness. Apply edge-aware noise reduction before white balance.
3. Apply the digital tone curve, grading and optional LUT. Sharpen luminance detail before JPEG export.

- `denoise` ranges from 0 (off) to 1. Try 0.28 for the older compact look or 0.62 for smoother shadows.
- `softness` blends 40% lens blur into the picture before sensor noise.
- `sharpening` controls edge enhancement from 0 (default) to 2.
- `grain` controls simulated sensor noise, strongest in shadows. Higher `grain_roughness` mixes in more pixel-level noise. `grain_size` controls the smoother component and `grain_chroma` mixes in independent RGB noise. Ranges match the film controls below.

The CLI selects the pipeline from the preset. Existing presets without a pipeline still use classic processing.

## Film pipeline

Try `python -m grain -i photo.jpg -o prints/night.jpg -p tungsten-800 --seed 42`.
Use `tungsten-800` for cool shadows and red-orange halos or `cinematic-dream` for wider diffusion and deep shadows. These are creative interpretations.

Copy one of these JSON files to tune it. The setting `"pipeline": "film"` opts into this processing order. Omitting it preserves the classic pipeline.

1. Decode sRGB and apply exposure and white balance in linear light. Apply optical vignetting and softness before scatter. Bloom and halation use the strongest linear RGB channel so saturated lights can glow. Both thresholds use linear values. Bloom softness affects bloom alone.
2. Compress values above 0.8 toward white, encode to sRGB, apply contrast and interpolate the nondecreasing curve with monotone cubic segments. This keeps exposure headroom but cannot restore detail already clipped in the input.
3. Apply development variation and correlated grain using the tone-mapped image as a density proxy. Grain peaks in the midtones.
4. Apply global and hue-specific saturation, then shadow, midtone and highlight offsets, followed by the optional LUT.

| Film control | Values |
| --- | --- |
| halation_threshold | 0–0.99, default 0.8 |
| halation_color | RGB weights 0–1, default [1, 0.18, 0.035] |
| midtones | RGB offsets from −1 to 1, strongest at half brightness |
| color_saturation | Object with multipliers 0–3 for red, orange, yellow, green, cyan, blue, purple and magenta. Omitted hues default to 1. Gains interpolate around the hue circle. |
| grain_size | Scale in pixels from 0.4 to 5, default 1.2 |
| grain_roughness | Coarse grain fraction 0–1, default 0.45 |
| grain_chroma | Independent channel noise fraction 0–1, default 0 |

## Photo folders

Put originals in `input/` and save exports to `prints/`. Explicit paths elsewhere still work.

```sh
python -m grain -i input/photo.jpg -o prints/photo.jpg -p tungsten-800
python -m grain clear prints
python -m grain clear input
```

The clear commands preview matching files. Add `--yes` to permanently delete all matching files present when the command runs, including originals if you select `input`.

```sh
python -m grain clear prints --yes
python -m grain clear input --yes
```

Cleanup only scans the selected project folder's top level. It skips subfolders and symbolic links. Matching uses the filename extension alone, ignoring case (JPG, JPEG, PNG, WebP, BMP, TIF, TIFF, HEIC, HEIF, AVIF, DNG).
## Live camera

### Desktop with no camera or display hardware

Use a desktop environment with GUI-enabled OpenCV. For a separate development
environment on Linux or macOS, run

```bash
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install "numpy>=1.26" "opencv-python>=4.8"
.venv-desktop/bin/python -m grain.camera_test --simulate --scale 2
```

The simulator shows a color chart at 320×240 and captures 1280×960 images
before aspect cropping. It uses the normal settings and gallery, including
saving JPEGs under `prints/`. Press **F** in the simulated viewfinder for
a failed capture and **B** to recover. Use `--scale 1` to inspect actual
pixels. Scaling affects only the desktop window and defaults to 2×.

### Simulate real photos

With the desktop environment active, choose a folder or a single file.

```bash
python -m grain.camera_test --simulate --input input/
python -m grain.camera_test --simulate --input input/scene.jpg
```

In the viewfinder, **[** and **]** move between scenes in filename order
and wrap at either end. **W/S** changes the filter while keeping the scene.
Press **R** to toggle live effects and **C** to save a new JPEG under
`prints/`. Grain keeps a reduced preview and applies the selected crop
and filter to the full-resolution source. Originals stay untouched.

Only top-level photos are considered. Unreadable files are skipped with
a message in the terminal. Restart to pick up new files. Add `--benchmark 5`
to test the first readable scene without opening a window.

### Cameras and controls

The desktop, LCD and browser share this filter order. Turning clockwise
cycles through Modern Digicam, Sony Cyber-shot, Tungsten 800, Cinematic
Dream, Polaroid, Polaroid B&W, Polaroid Expired and Raw, then wraps around.

For the Arducam IMX708 ribbon module, check that `rpicam-hello --list-cameras`
lists imx708. Grain enables continuous autofocus when available. Run
`python -m grain.camera_test --arducam` in a desktop session with Picamera2
and GUI-enabled OpenCV available. The headless build in requirements.txt
cannot display the preview. For a USB Arducam recognized as a webcam, run
`python -m grain.camera_test`. Add `--camera 1` to select the second camera.
Press **M** to open settings. Use **W/S** to move through Shooting, Display
and System, **Enter** to cycle a value or select Power off, and **B** to return.
Storage shows free space on the filesystem containing `prints`. The desktop and browser apps
save the selected preset and all adjustable menu values when they change.
Both use `~/.config/grain/settings.json` on the machine running Grain, or
`$XDG_CONFIG_HOME/grain/settings.json` when configured. For SSH sessions,
the file lives on the Pi. Stop Grain and rename the file to reset defaults.
Missing or invalid values fall back to defaults.

Press A to open the desktop gallery. W/S browses photos and Enter toggles details.
In the viewfinder, Space or S advances the preset and W goes back. R toggles
live effects, G toggles the grid and H toggles camera info. C captures with the
selected preset even when live effects are off. Choose the raw preset for an
unfiltered JPEG. B or Space dismisses review. Q or Escape exits.

The self timer and review duration are in seconds. Auto power off is in minutes.
Both power options close the preview application and release the camera.
The desktop simulator leaves the computer running. Brightness adjusts only
the displayed image. Instant presets keep their square composition. Webcams
simulate exposure, ISO and white balance in software. The Pi uses available
camera controls with ISO 100 approximated as 1x analogue gain.

### Simulate the ST7789 on desktop

```bash
python -m grain.camera_test --simulate --input input/ --display simulated-st7789
python -m grain.camera_test --simulate --display simulated-st7789 --spi-hz 16000000 --benchmark 5
```

The display option works independently of the camera source. Omit
`--simulate --input input/` to use a webcam. The entire screen passes through
the hardware RGB565 encoder before desktop scaling. Only the displayed
image changes. Saved photos keep their normal color depth.

Each screen update waits for the 153,600-byte pixel payload. At the default
8 MHz this takes 153.6 ms (6.51 fps maximum). At 16 MHz it takes 76.8 ms.
The terminal reports the theoretical limit. The headless benchmark also
measures the simulated LCD stage separately, including conversion overhead.
Actual SPI driver overhead, panel calibration and scanout require hardware.

### ST7789 on Raspberry Pi

Enable SPI0 and install `python3-spidev` and `python3-gpiozero` alongside
the Pi camera dependencies. Use the system Python with

```bash
/usr/bin/python3 -m grain.camera_test --arducam --display st7789 --gpio --spi-hz 8000000
```

Use BCM 11 for SCLK, 10 for MOSI, 16 for manual CS, 5 for DC and 6 for
RESET. The driver opens SPI0.0 with hardware CS disabled. It assumes a
240×320 panel with no offsets, landscape rotation, RGB565 and inversion on.
Check orientation and colors with `--simulate` in place of `--arducam`.
At the default 8 MHz a full frame takes at least 154 ms on the wire
(about 6.5 fps maximum). The panel backend needs no desktop session.

### Reliability checks

Run `python -m unittest discover` for the regression suite. The browser tests
bind to localhost. Install the optional `gpiozero` package to include simulated
pin tests. The suite exercises shutter bursts, disk-full recovery and browsing
past corrupted JPEGs without needing a camera, LCD or desktop window.

On Linux, run `python -m tests.soak --cycles 250` to cycle all eight filters
over 2,000 simulated frames with 25 temporary JPEG captures. The script
samples current resident memory from `/proc/self/status`. Compare samples
80 cycles (640 frames) apart to match the same capture preset. These samples
can reveal sustained growth but do not measure transient memory peaks.

### Lightweight live effects on Pi Zero 2 W

```bash
/usr/bin/python3 -m grain.browser --fast-preview
```

Enable live effects with Enter or the encoder button if they are off.
The same flag works with `grain.camera_test` on desktop and ST7789.
Without it Grain keeps the standard preview. Captured JPEGs always use
the normal still pipeline.

Fast mode builds a color table on first use of each filter, so the first
frame can take longer. It uses RGB565 input colors, cached vignetting
and approximate print color variations. Grain, bloom, halation, blur,
denoising and sharpening are omitted from live effects. Gradients may
show banding. Use `python -m grain.accuracy --fast-preview` to check
a simulated preview against downscaled JPEGs.

To measure preview speed without switching camera modes or writing stills,
stop the browser server and run the following command. Repeat without
`--fast-preview` for comparison. The benchmark enables effects automatically.

```bash
/usr/bin/python3 -m grain.camera_test --arducam --benchmark 30 --preview-only --benchmark-preset tungsten-800 --fast-preview
```

### Check preview accuracy

```bash
python -m grain.accuracy
python -m grain.accuracy --input input/test2.jpg --output comparisons/market-accuracy.jpg
```

The headless check uses the simulated chart or a single photo and runs all
eight filters with live effects on. It writes temporary full-resolution JPEGs,
decodes them, removes instant paper margins and resizes the saved image to
match the preview. The optional sheet shows the live image, saved image and
absolute pixel difference magnified 4×. UI overlays and LCD quantization
are excluded. Large source photos can take several minutes.

MAE is mean absolute channel error on a 0–255 scale. Smooth is the same
metric after blurring both images with a two-pixel Gaussian sigma. Detail
delta is the difference in mean absolute high-frequency residual. Positive
values indicate more fine texture in the preview, including grain and edges.
Preview grain and sharpening are scaled for the expected reduction in size.
This is an approximation. The CSI path assumes the 960-pixel grading limit.

### Profile a filter

```bash
python -m grain.profile --preset tungsten-800 --frames 20
python -m grain.profile --preset cinematic-dream --sort cumtime --output dream.prof
python -m pstats dream.prof
```

[grain/profile.py](grain/profile.py) runs the current filter on the simulated
chart with seed 42, including the first frame. It prints the top 20 functions
by time spent directly in each function (`tottime`). Use `cumtime` to include
calls to other functions. The optional file contains the full profile.
Camera setup, UI and saving JPEGs are outside the profiled loop.

### Measure preview responsiveness during capture

```bash
/usr/bin/python3 -m grain.camera_test --arducam --fast-preview --background --benchmark 3 --benchmark-preset tungsten-800
```

Stop the browser server before testing. For a desktop test, substitute
`--simulate` for `--arducam`. This headless benchmark times the actual shutter
and writer threads with review disabled and one photo in flight. Each line
reports shutter to first rendered preview, shutter to completed JPEG, frames
rendered during saving, and peak process memory. FPS counts complete frames
between returning to viewfinder and JPEG completion. It excludes browser
network and desktop window overhead. Add `--display simulated-st7789` to
include modeled panel transfers. All benchmark JPEGs are temporary.

### Benchmark

To isolate one filter on the Pi, run a warmup and one measured capture.

```bash
LIBCAMERA_LOG_LEVELS='*:WARN' /usr/bin/python3 -u -m grain.camera_test --arducam --benchmark 1 --benchmark-preset tungsten-800 2>&1 | tee tungsten.log
```

Progress for camera startup, warmup, each sample and shutdown goes to stderr.
If one stage takes 60 seconds, Grain prints Python thread stacks to stderr
and leaves the stage running. The report on stdout contains completed timings.

```bash
python -m grain.camera_test --simulate --benchmark 20
python -m grain.camera_test --simulate --benchmark 10 --all-presets
```

Omit `--simulate` for webcam timings or replace it with `--arducam` for CSI.
See the [desktop color chart baseline](docs/benchmark-baseline.txt) for sample results.
By default the benchmark uses Modern Digicam. Add `--all-presets` to run
each filter in a separate process with fresh camera startup and independent
peak resident memory (RSS, including Python, OpenCV and camera buffers).
RSS is unavailable on platforms without the resource module.

Each run discards one warmup, then reports median and p95 times. Preview
total includes acquisition, effects, UI and optional simulated LCD transfer.
The FPS ceiling is the reciprocal of the median total, excluding window
updates and polling. Still processing includes cropping, grading and any
instant frame. Capture to JPEG includes that work plus camera read and
writing a temporary JPEG. These stages overlap in the report, so don't
add them together. Benchmarking uses default settings and leaves no prints.
Simulated acquisition reads a cached frame. Webcam preview is downsampled
after reading, while stills retain the stream's negotiated resolution.

## Browser viewfinder on Raspberry Pi OS Lite

From the project root, use the system Python to access Raspberry Pi OS packages.

```sh
sudo apt update
sudo apt install python3-picamera2 python3-opencv python3-numpy
/usr/bin/python3 -m grain.browser
```

Open the printed URL on a phone or laptop on the same trusted network.
If the hostname fails, replace only the hostname with the Pi's LAN address
from `hostname -I`. Keep the port and random path. Anyone with that link
and network access can view and trigger the camera over plain HTTP.
Keep it off the public internet. Ctrl+C stops the server.

This runs over SSH without a graphical desktop. The browser controls one shared
camera session. The Pi restores saved preferences on the next launch.

| Browser input | Camera action |
|---|---|
| Left/right arrows or W/S | Previous/next preset, menu item or photograph |
| Enter or tap Press / Hold | Toggle effects, change a setting or toggle gallery details |
| M or hold Press / Hold for 600 ms | Open settings from the viewfinder |
| C or orange shutter | Start capture, including from menu, review or gallery |
| G | Open gallery, newest first |
| B or Escape | Back to viewfinder or acknowledge a capture error |

The timer counts down before exposure. Preview resumes after the sensor read,
while a background thread processes and writes the JPEG. You can take a second
photo while the first saves. During exposure or with two outstanding photos
the shutter is disabled. Extra presses are ignored. Each photo keeps the look
and settings from its own shutter press. The gallery shows completed files.

Review shows completed shots in capture order. Each gets the full Image
review duration, even if the next JPEG finishes early. Back dismisses the
current shot and advances to the next ready photo. If the next shot is still
saving, the viewfinder returns until it finishes. Opening the gallery clears
the review queue. Set Image review to Off to skip automatic reviews.
Wait for saving to finish before disconnecting power.
Power off and the idle timer (five minutes by default) stop the browser server
and release the camera. The Pi stays on for SSH. Restart the command to reconnect.

Select a look and tap the orange shutter to save a JPEG in `prints/` on the Pi.
The browser shows a 320×240 preview. The shutter briefly pauses preview to
capture at native resolution and match the selected aspect ratio with a center crop. At the default 4:3 ratio,
a 4608×2592 still yields 3456×2592 pixels without resizing. Polaroid looks crop to a square
and add a paper border. To limit memory use, Grain estimates the filter's
changes on a copy up to 960 pixels wide and applies them to the original.
Grain texture, sharpening and other effects can differ from desktop processing.
Choose Raw in the look menu for an unfiltered JPEG.

On a Zero 2 W, use `--fast-preview` for smoother live effects.
Press **F** to toggle the preview without changing the saved look.
The MJPEG stream is capped at 24 FPS. The selected look still applies to saved
photos. Expand **Photos on Pi** to open or download Grain JPEGs. Anyone with
the live URL can also access previous `prints/grain-*.jpg` files.

## Physical controls on Raspberry Pi

Use normally open switches between each input and ground. Connect the
rotary encoder common to ground. Grain enables internal pull-ups. Use
BCM numbers in software. The header column is for the Pi Zero 2 W.

| Control | BCM | Physical header pin |
|---|---:|---:|
| Encoder A | 17 | 11 |
| Encoder B | 27 | 13 |
| Encoder push | 22 | 15 |
| Shutter | 23 | 16 |
| Gallery | 24 | 18 |
| Back | 25 | 22 |
| Ground | GND | 6 |

With the Pi powered off, wire the controls. Use 3.3 V-compatible signals only.
If the direction is reversed, swap A and B with the Pi powered off.

From an SSH session in the project directory, install GPIO Zero and start
the browser viewfinder with the system Python.

```sh
sudo apt install python3-gpiozero
/usr/bin/python3 -m grain.browser --gpio
```

Open the printed link to watch physical inputs alongside the browser controls.
The buttons also work without a connected browser. Turn to navigate, tap to
select, or hold the encoder for 0.6 seconds to open the menu. A hold suppresses
the short press on release. The other buttons fire on press.

For a Pi with a graphical desktop, use
`/usr/bin/python3 -m grain.camera_test --arducam --gpio`.
Omit `--gpio` to leave the pins unused. GPIO Zero is optional for normal
desktop runs. With it installed, `python -m unittest tests.test_gpio` uses
simulated pins.

## Development

See the [shared camera controller](docs/controller.md) for event handling, capture and shutdown.

## Finding your way around the code

Start with [camera_test.py](grain/camera_test.py) for the desktop and LCD
loop, [browser.py](grain/browser.py) for HTTP, or [__main__.py](grain/__main__.py)
for the photo CLI.

| To change | Start here |
| --- | --- |
| Camera behavior, transitions, menu options or saved settings | [core/](grain/core/) |
| Camera sources or physical controls | [devices/](grain/devices/) |
| Screen layouts or display backends | [ui/](grain/ui/) |
| Film, digicam, color, optics or framing algorithms | [processing/](grain/processing/) |
| Filter parameters | [presets/](grain/presets/) |
| Preview sizing and still processing | [imaging.py](grain/imaging.py) |
| JPEG storage and gallery file discovery | [storage.py](grain/storage.py) |

For example, pressing C in the desktop window posts a shutter event to
[CameraApp](grain/core/app.py). The [state machine](grain/core/fsm.py)
enters capture, and CameraApp schedules a still on its worker. See the
[controller guide](docs/controller.md) for timing and shutdown behavior.
