from itertools import product

import numpy as np


def read_cube(path):
    size = None
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        fields = line.partition("#")[0].split()
        if not fields or fields[0] == "TITLE":
            continue
        key, *args = fields
        if key == "LUT_3D_SIZE":
            if len(args) != 1 or not 2 <= int(args[0]) <= 256:
                raise ValueError("Invalid LUT size")
            size = int(args[0])
        elif key in ("DOMAIN_MIN", "DOMAIN_MAX"):
            if list(map(float, args)) != [float(key == "DOMAIN_MAX")] * 3:
                raise ValueError("Only 0–1 LUT domains are supported")
        elif len(fields) == 3:
            rows.append(list(map(float, fields)))
        else:
            raise ValueError(f"Invalid LUT row {line}")
    if not size or len(rows) != size ** 3 or not np.isfinite(rows).all():
        raise ValueError("Invalid 3D LUT data")
    # .cube files increment red first. Index the table in RGB order.
    return np.array(rows, np.float32).reshape(size, size, size, 3).transpose(2, 1, 0, 3)


def apply_lut(rgb, table):
    output = np.empty_like(rgb)
    for start in range(0, len(rgb), 128):
        block = slice(start, start + 128)
        coords = rgb[block] * (len(table) - 1)
        base = np.minimum(coords.astype(np.int32), len(table) - 2)
        frac = coords - base.astype(np.float32)
        output[block] = 0
        for corner in product((0, 1), repeat=3):
            indices = tuple(base[..., i] + c for i, c in enumerate(corner))
            weight = np.where(corner, frac, 1 - frac).prod(axis=2, keepdims=True)
            output[block] += table[indices] * weight
    return output.clip(0, 1)
