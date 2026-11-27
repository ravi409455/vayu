"""Are two PDFs the same to the eye? Pages as images (100 dpi), compared pixel by pixel.
    python compare.py base.pdf new.pdf [save-prefix]"""
import sys
sys.path.insert(0, "/tmp/pylib")
import pymupdf
from PIL import Image, ImageChops
a, b = pymupdf.open(sys.argv[1]), pymupdf.open(sys.argv[2])
print("pages", len(a), len(b))
bad = []
for i in range(min(len(a), len(b))):
    ims = []
    for d in (a, b):
        p = d[i].get_pixmap(dpi=100)
        ims.append(Image.frombytes("RGB", (p.width, p.height), p.samples))
    if ims[0].size != ims[1].size:
        bad.append((i + 1, "size", 100.0)); continue
    diff = ImageChops.difference(ims[0], ims[1]).convert("L")
    changed = sum(1 for v in diff.getdata() if v > 24) * 100 / (diff.width * diff.height)
    if changed > 0.02:
        bad.append((i + 1, diff.getbbox(), round(changed, 2)))
        if len(sys.argv) > 3 and len(bad) <= 2:
            w = Image.new("RGB", (ims[0].width * 2 + 10, ims[0].height), "white")
            w.paste(ims[0], (0, 0)); w.paste(ims[1], (ims[0].width + 10, 0)); w.save(f"{sys.argv[3]}-p{i+1}.png")
print("IDENTICAL" if not bad and len(a) == len(b) else f"DIFFERENT pages: {bad[:12]} ({len(bad)} of {len(a)})")
