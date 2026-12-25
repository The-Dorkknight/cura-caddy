# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Two picture-led PDFs to scroll and talk over: tall for Shorts, 16:10 for a whole Mac screen."""
import os
import sys
import tempfile

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# picture, caption (7 words at most), text, crop as fractions of the screenshot
PART = (0.335, 0.20, 0.835, 0.76)
PAGES = [("artwork.webp", "Cura Caddy: CAD inside Cura", "Fix a part without leaving the slicer. Version 0.6.1, work in progress. Nothing has been printed yet.", PART),
         ("resize.webp", "Drag one wall. Only that moves", "Cura's Scale works from the middle, so the far wall moves too. Here it stays put.", PART),
         ("resize_stretch.webp", "Stretch it. Holes stay round", "Only the plain middle section gets longer. Holes and ends keep their size.", PART),
         ("view_flat_sketch.webp", "It turns to face your sketch", "Click a face and draw on it flat, with the sizes written on the shape. Then set the depth.", PART),
         ("snap_circle_dims.webp", "Dead centre, first try", "It finds the middle of holes and faces, and shows how far you are from each edge.", PART),
         ("live_cut_volume.webp", "Change your mind later", "Live volumes stay editable. The slicer does the cutting, so it costs your computer almost nothing.", PART),
         ("pushpull_hole.webp", "Wrong hole size? Type the right one", "Click the hole, type a diameter, press Apply.", PART),
         ("edge.webp", "Chamfers and fillets too", "Click a sharp edge, choose a size. Or go round the whole loop.", PART),
         ("preview_section.webp", "See what your support is doing", "Slice, then drag a plane through the layers. Walls, infill and support, cut open.", PART),
         ("plane_cut_halves.webp", "Cut a part in two", "Too big, or awkward to print? Split it. Both halves land on the plate.", PART),
         ("step_part.webp", "Opens STEP files", "It asks before fetching the one library it needs, then opens them like any model.", PART),
         ("edge_loop_chamfer.webp", "Try it and tell me", "github.com/The-Dorkknight/cura-caddy. Source-available, non-commercial.", PART)]


def css(tall):
    if tall:
        return ("@page{size:1080px 1920px;margin:0}section{width:1080px;height:1920px;padding:190px 130px 0 70px}"
                "h1{font-size:84px;line-height:1.05;margin:0 0 28px}p{font-size:40px;margin:0 0 50px}img{width:880px}")
    return ("@page{size:1920px 1200px;margin:0}section{width:1920px;height:1200px;padding:0 60px;display:flex;align-items:center;gap:60px}"
            ".t{width:520px;flex:none}h1{font-size:72px;line-height:1.08;margin:0 0 28px}p{font-size:34px}img{width:1220px}")


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp()
    out = os.path.join(ROOT, "docs", "promo")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-proxy-server", "--allow-file-access-from-files"])
        for tall in (True, False):
            parts = []
            for i, (img, cap, text, crop) in enumerate(PAGES):
                im = Image.open(os.path.join(ROOT, "docs", "images", img)).convert("RGB")
                w, h = im.size
                shift = 0.035 if "stretch" in img else 0.0
                box = (0.325 + shift, 0.17, 0.715 + shift, 0.88) if tall else crop
                if img == "artwork.webp":       # the painted title page: whole picture, or its top for a wide screen
                    box = (0, 0, 1, 1) if tall else (0, 0, 1, 0.55)
                if img.startswith("view_flat"):
                    box = (0.41, 0.17, 0.97, 0.76)
                im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
                k = (900 if tall else 1220) / im.width
                im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                p = os.path.join(tmp, "%d%d.jpg" % (tall, i))
                im.save(p, "JPEG", quality=52, progressive=True)
                parts.append('<section><div class="t"><h1>%s</h1><p>%s</p></div><img src="file://%s"></section>' % (cap, text, p))
            page = ("<html><meta charset='utf-8'><style>*{box-sizing:border-box}body{margin:0;font-family:'DejaVu Sans',Arial,sans-serif}"
                    "section{overflow:hidden;break-after:page;background:linear-gradient(160deg,#fff,#d9e7ff 60%%,#ffe3c4)}"
                    "h1{color:#1f6feb}p{color:#222;line-height:1.4}img{border-radius:28px;border:6px solid #fff;"
                    "box-shadow:0 0 0 3px #1f6feb}%s</style><body>%s</body></html>") % (css(tall), "".join(parts))
            hp = os.path.join(tmp, "p.html")
            with open(hp, "w", encoding="utf-8") as f:
                f.write(page)
            pg = browser.new_page()
            pg.goto("file://" + hp)
            dest = os.path.join(out, "CuraCaddy-promo-%s.pdf" % ("shorts" if tall else "screen"))
            pg.pdf(path=dest, prefer_css_page_size=True, print_background=True)
            print(dest, os.path.getsize(dest))
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
