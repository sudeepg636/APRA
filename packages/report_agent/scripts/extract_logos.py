"""Pull the logos out of the VTU template .docx -> assets/logos/.
    python scripts/extract_logos.py [template.docx]
vtu_emblem.png         the university emblem (word/media/image1.png)
college_logo.png       the college banner with the baked-in 'Department ... Approved by ...' text cropped away
college_banner_full.png  the banner exactly as in the template (department/approval lines included)
Use your own files instead by setting meta.logo_university / meta.logo_college."""
import io, sys, zipfile
from pathlib import Path
from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parent.parent

def logo_row_height(im: Image.Image) -> int:
    """Height of the logo row: the first fully blank band after the first block of ink."""
    a = np.array(im.convert("L")) < 235
    ink = a.any(axis=1)
    seen = False
    for y, v in enumerate(ink):
        if v: seen = True
        elif seen and not ink[y:y + 6].any():
            return y
    return im.height

def trim(im: Image.Image) -> Image.Image:
    a = np.array(im.convert("L")) < 245
    ys, xs = np.where(a)
    return im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)) if len(xs) else im

def main(template: Path):
    out = ROOT / "assets" / "logos"; out.mkdir(parents=True, exist_ok=True)
    z = zipfile.ZipFile(template)
    Image.open(io.BytesIO(z.read("word/media/image1.png"))).save(out / "vtu_emblem.png")
    banner = Image.open(io.BytesIO(z.read("word/media/image2.png"))).convert("RGB")
    banner.save(out / "college_banner_full.png")
    trim(banner.crop((0, 0, banner.width, logo_row_height(banner)))).save(out / "college_logo.png")
    for f in sorted(out.glob("*.png")):
        print(f"wrote {f.relative_to(ROOT)}  {Image.open(f).size}")

if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "templates" / "vtu_mini_project_template.docx")
