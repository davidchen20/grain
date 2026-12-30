import json
from pathlib import Path

PRESETS = Path(__file__).with_name("presets")
ALIASES = {"neutral": "raw", "nostalgia-400": "modern-digicam"}
HUES = {"red": 0, "orange": 30, "yellow": 60, "green": 120, "cyan": 180,
        "blue": 240, "purple": 275, "magenta": 310}
SHARED_RANGES = {"grain_size": (0.4, 5), "grain_roughness": (0, 1),
               "grain_chroma": (0, 1), "halation_threshold": (0, 0.99)}
SHARED_TRIPLES = {"midtones": (-1, 1), "halation_color": (0, 1)}
RANGES = {
    "softness": (0, 0.005), "development": (0, 0.15),
    "exposure": (-5, 5), "contrast": (0, 3), "saturation": (0, 3),
    "grain": (0, 0.2), "vignette": (0, 1), "halation": (0, 1), "bloom": (0, 1),
    "bloom_threshold": (0, 0.99), "bloom_softness": (0.1, 5),
    "bloom_radius": (0.001, 0.2), "halation_radius": (0.001, 0.2),
}
TRIPLES = {"white_balance": (0, 4), "shadows": (-1, 1), "highlights": (-1, 1)}


def bounded(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def load_preset(name):
    path = Path(name)
    if path.parent == Path(".") and not path.suffix:
        path = PRESETS / f"{ALIASES.get(str(name), name)}.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("Preset must be a JSON object")
    pipeline = settings.get("pipeline", "classic")
    advanced = pipeline in ("film", "digicam")
    for key, value in settings.items():
        if key in RANGES:
            valid = bounded(value, *RANGES[key])
        elif key in TRIPLES:
            valid = (isinstance(value, list) and len(value) == 3
                     and all(bounded(v, *TRIPLES[key]) for v in value))
        elif key == "pipeline":
            valid = value in ("film", "digicam", "classic")
        elif advanced and key in SHARED_RANGES:
            valid = bounded(value, *SHARED_RANGES[key])
        elif advanced and key in SHARED_TRIPLES:
            valid = (isinstance(value, list) and len(value) == 3
                     and all(bounded(v, *SHARED_TRIPLES[key]) for v in value))
        elif advanced and key == "color_saturation":
            valid = isinstance(value, dict) and all(
                hue in HUES and bounded(v, 0, 3) for hue, v in value.items())
        elif pipeline == "film" and key == "print_softness":
            valid = bounded(value, 0, 0.005)
        elif pipeline == "digicam" and key == "denoise":
            valid = bounded(value, 0, 1)
        elif pipeline == "digicam" and key == "sharpening":
            valid = bounded(value, 0, 2)
        elif key == "curve":
            valid = (isinstance(value, list) and len(value) >= 2
                     and all(bounded(v, 0, 1) for v in value)
                     and (not advanced or value == sorted(value)))
        elif key == "lut":
            valid = isinstance(value, str) and bool(value)
            if valid:
                settings[key] = path.parent / value
        else:
            raise ValueError(f"Unknown preset setting {key}")
        if not valid:
            raise ValueError(f"Invalid value for {key}")
    return settings
