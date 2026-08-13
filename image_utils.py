"""
image_utils.py — resize/compress uploaded photos before they're stored.

Why: there's no object storage here — photos live as base64 text inside
the same SQLite file as everything else (db.py), and that whole file
gets pushed to GitHub on every write (cloud_sync.py). A straight-off-
the-camera photo can be 5-10MB; storing those directly would bloat the
database and make every backup push slow, and every fragment re-render
that draws a photo would be shipping that much data to the browser too.
Downscaling and re-compressing to a reasonable web size keeps things
fast without being noticeably worse to look at on a phone screen.

Requires Pillow (see requirements.txt) — the one dependency in this
project that isn't pure stdlib, because there's no reasonable way to
decode/resize arbitrary JPEG/PNG/WebP without an image library.
"""

import io
import base64

from PIL import Image, ImageOps

MAX_DIMENSION = 1280
JPEG_QUALITY = 72


class UnsupportedImageError(Exception):
    """Raised when the uploaded bytes can't be read as an image."""


def compress_image_to_b64(raw_bytes):
    """
    Takes raw uploaded file bytes, returns (base64_str, mime_type) for a
    downscaled, re-compressed JPEG version — ready to hand to
    db.add_photo. Raises UnsupportedImageError on anything Pillow can't
    open (point this at the person as "try a JPEG or PNG" rather than a
    stack trace).
    """
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img.load()  # force a full decode now, while we can still catch a bad file
        img = ImageOps.exif_transpose(img)  # respect phone-camera orientation metadata
        img = img.convert("RGB")  # flattens PNG alpha, handles palette modes, etc.
    except UnsupportedImageError:
        raise
    except Exception as exc:
        raise UnsupportedImageError(
            "Couldn't read that as an image — try a JPEG, PNG, or WEBP file."
        ) from exc

    img.thumbnail((MAX_DIMENSION, MAX_DIMENSION))  # in-place, only ever shrinks, keeps aspect ratio

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    data = buf.getvalue()
    return base64.b64encode(data).decode("ascii"), "image/jpeg"
