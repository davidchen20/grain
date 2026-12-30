"""Reuse deterministic preview noise, keeping brightness modulation per frame."""

from functools import lru_cache


@lru_cache(maxsize=4)
def _preview_fields(generate, shape, seed, size, roughness, color):
    fields = tuple(generate(shape, seed, size, roughness, color))
    for field in fields:
        field.flags.writeable = False
    return fields


def noise_fields(generate, shape, seed, size, roughness, color):
    # At most four sets of four 320x240 float32 planes (4.7 MiB total).
    # Stream larger images one plane at a time and never reuse unseeded noise.
    if isinstance(seed, int) and shape[0] * shape[1] <= 320 * 240:
        return iter(_preview_fields(generate, shape, seed, size, roughness, color))
    return generate(shape, seed, size, roughness, color)
