"""Bring user photos / screenshots into a job folder in a form Word, LibreOffice and browsers all accept.

* phone photos are turned upright (EXIF orientation), so they never appear sideways in the report
* WEBP / HEIC-less exotic modes / palette images are converted (Word only takes PNG, JPEG, GIF, BMP, TIFF)
* very large images are scaled down (a 12 MP photo makes the .docx huge and the PDF slow for no visible gain)
* anything that is not a real image is rejected with a clear message
"""
from __future__ import annotations
import re
from pathlib import Path

MAX_SIDE_PX = 2400
MAX_FILE = 40 * 1024 * 1024
ACCEPTED = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}

class ImageError(ValueError):
    pass

_CAMERA = re.compile(r"^(img|dsc|dscn|pxl|mvimg|photo|image|screenshot|screen ?shot|whatsapp image|wa)[\s_\-]*[\d_\-. ()atpm]*$", re.I)

def caption_from_filename(name: str) -> str:
    """'login_page.png' -> 'Login page'. Camera / screenshot auto-names ('IMG_20250101_1200') -> '' (no real caption)."""
    stem = Path(name).stem.strip()
    if _CAMERA.match(stem) or re.fullmatch(r"[\d_\-. ]+", stem):
        return ""
    s = re.sub(r"[_\-]+", " ", stem)
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)                       # camelCase -> camel Case
    s = re.sub(r"\s+", " ", re.sub(r"^\d+\s*", "", s)).strip()       # '01 login' -> 'login'
    return (s[:1].upper() + s[1:]) if s else ""

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30] or "image"

def check_image(src: str | Path) -> None:
    """Cheap validation (header only) so a batch can be refused before anything is written."""
    from PIL import Image
    src = Path(src)
    if not src.is_file():
        raise ImageError(f"file not found: {src}")
    if src.stat().st_size > MAX_FILE:
        raise ImageError(f"{src.name} is larger than {MAX_FILE // 2**20} MB")
    try:
        with Image.open(src) as im:
            im.verify()
    except Exception:
        raise ImageError(f"{src.name} is not an image file the report can use (use PNG or JPG)")

def import_image(src: str | Path, dest_dir: str | Path, stem: str) -> Path:
    """Validate, normalise and copy one image. Returns the new file's path."""
    from PIL import Image, ImageOps
    src = Path(src)
    check_image(src)
    try:
        with Image.open(src) as im0:
            fmt = (im0.format or "").upper()
            im0.seek(0)                                              # animated GIF / multi-page TIFF: first frame
            im = ImageOps.exif_transpose(im0)
            im.load()
    except Image.DecompressionBombError:
        raise ImageError(f"{src.name} is too large to process safely")
    except Exception:
        raise ImageError(f"{src.name} is not an image file the report can use (use PNG or JPG)")
    if im.width < 16 or im.height < 16:
        raise ImageError(f"{src.name} is too small ({im.width}x{im.height} px)")
    if max(im.size) > MAX_SIDE_PX:
        im.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX), Image.LANCZOS)
    photo = fmt in ("JPEG", "MPO") or (fmt == "WEBP" and im.mode == "RGB")
    dest_dir = Path(dest_dir); dest_dir.mkdir(parents=True, exist_ok=True)
    if photo:
        out = dest_dir / f"{stem}.jpg"
        im.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    else:
        if im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA")
        out = dest_dir / f"{stem}.png"
        im.save(out, "PNG", optimize=True)
    return out
