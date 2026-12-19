import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
               ".heic", ".heif", ".avif", ".dng"}


def clear(argv):
    parser = argparse.ArgumentParser(prog="grain clear", description="Preview or delete top-level photos.")
    parser.add_argument("folder", choices=("input", "prints"))
    parser.add_argument("--yes", action="store_true", help="Permanently delete the listed photo types")
    args = parser.parse_args(argv)
    folder = ROOT / args.folder
    if folder.is_symlink():
        parser.error(f"Refusing to clear a linked folder: {folder}")
    try:
        photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in PHOTO_TYPES
                        and not p.is_symlink() and p.is_file())
        for photo in photos:
            if args.yes:
                photo.unlink()
            print(photo)
    except OSError as error:
        parser.error(str(error))
    if args.yes:
        print(f"Deleted {len(photos)} photos from {folder}")
    elif photos:
        print(f"Found {len(photos)} photos. Add --yes to permanently delete them.")
    else:
        print(f"No photos in {folder}")
