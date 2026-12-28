"""Shrinking screenshots to the copy we keep permanently.

We delete the original after processing, a smaller, compressed copy stays.
WebP at quality 80 is usually 5-10 times smaller than a PNG from the iPhone, and the text is still readable.
"""

from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from app.config import settings

# Pillow cannot read HEIC, the format of iPhone photos, by itself; this adds it to Image.open.
# Thumbnails, depth maps and other extra pictures in the file are not needed, so they are not read.
pillow_heif.register_heif_opener(thumbnails=False, depth_images=False, aux_images=False)


def shrink_to_webp(source: Path, target: Path) -> Path:
    """Saves `source` as WebP in `target`, with the longer side at most `image_max_side`.

    `thumbnail` shrinks the image keeping proportions and never enlarges it.
    """
    with Image.open(source) as image:
        # Phones store photos sideways with a "rotate me" note (EXIF); the copy keeps no note, so turn it now.
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGB")  # WebP does not accept every color mode from PNG (e.g. palette)
        image.thumbnail((settings.image_max_side, settings.image_max_side))
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, format="WEBP", quality=80)
    return target
