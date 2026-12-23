# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Build the illustrated PDF manual from the repo's own documents.

Usage: python3 tools/make_pdf.py --out docs/CuraCaddy-manual.pdf
Needs: pip install markdown pillow playwright; python -m playwright install chromium
"""
import argparse
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import markdown
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/The-Dorkknight/cura-caddy"
BUILD_DATE = "2026-12-22"
ACCENT = "#1f6feb"
CHAPTERS = [("README.md", "README"), ("HOW_IT_WORKS.md", "How it works"),
            ("CAD_NOTES.md", "CAD notes in 3MF files"),
            ("research/RESEARCH.md", "Research notes"), ("CHANGELOG.md", "Changelog"),
            ("THIRD_PARTY.md", "Third-party parts"), ("LICENSE.md", "Licence")]


def version():
    with open(os.path.join(ROOT, "plugin", "CuraCaddy", "plugin.json"), encoding="utf-8") as f:
        return json.load(f)["version"]


def small_image(src, tmp):
    """Downscaled JPEG copy (keeps the PDF small); returns a file:// URI."""
    im = Image.open(src)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    if im.width > 900:
        im = im.resize((900, int(im.height * 900 / im.width)))
    out = os.path.join(tmp, "%d.jpg" % len(os.listdir(tmp)))
    im.save(out, "JPEG", quality=66, progressive=True)
    return "file://" + out


def render(md_file, idx, tmp, docs_map):
    base = os.path.dirname(os.path.join(ROOT, md_file))
    text = open(os.path.join(ROOT, md_file), encoding="utf-8").read()
    text = re.sub(r"\A\s*# .*\n", "", text, count=1)
    md = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists", "toc", "attr_list"],
                           extension_configs={"toc": {"slugify": lambda v, s: "c%d-%s" % (idx, re.sub(r"[^a-z0-9]+", "-", v.lower()).strip("-"))}})
    body = md.convert(text)

    def img(m):
        src = m.group(1)
        if src.startswith("http"):
            return ""
        p = os.path.normpath(os.path.join(base, src))
        return 'src="%s"' % small_image(p, tmp) if os.path.exists(p) else ""
    body = re.sub(r'src="([^"]+)"', img, body)
    body = re.sub(r"<p><a [^>]*><img[^>]*shields[^>]*></a></p>", "", body)

    def link(m):
        href = m.group(1)
        if href.startswith(("http", "#", "mailto")):
            return m.group(0)
        path = os.path.normpath(os.path.join(os.path.relpath(base, ROOT), href.split("#")[0])).replace("\\", "/")
        if path in docs_map:
            return 'href="#chapter-%d"' % docs_map[path]
        return 'href="%s/blob/main/%s"' % (REPO, path)
    return re.sub(r'href="([^"]+)"', link, body)


CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm; }
body { font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 10pt; color: #1b1b1f; line-height: 1.45; }
h1.ch { background: linear-gradient(90deg, %s, #ff8c1a); color: white; padding: 10px 14px; border-radius: 8px; font-size: 20pt; page-break-before: always; }
h2 { color: %s; border-bottom: 2px solid #cfe0ff; padding-bottom: 3px; }
h3 { color: #333; }
code, pre { background: #eef4ff; border-radius: 4px; font-size: 8.5pt; }
pre { padding: 8px; white-space: pre-wrap; }
table { border-collapse: collapse; width: 100%%; margin: 8px 0; font-size: 9pt; }
th { background: %s; color: white; text-align: left; padding: 4px 6px; }
td { border: 1px solid #cfdcf0; padding: 4px 6px; vertical-align: top; }
tr:nth-child(even) td { background: #f6f9ff; }
blockquote { background: #fff3e0; border-left: 5px solid #ff8c1a; margin: 8px 0; padding: 4px 12px; }
img { max-width: 100%%; max-height: 95mm; height: auto; display: block; margin: 6px auto; }
.cover { text-align: center; padding-top: 8mm; }
.cover h1 { font-size: 34pt; color: %s; margin-bottom: 0; }
.pill { display: inline-block; background: #ff8c1a; color: white; border-radius: 99px; padding: 3px 14px; font-weight: bold; }
.small { font-size: 8.5pt; color: #555; }
""" % (ACCENT, ACCENT, ACCENT, ACCENT)


def build(out):
    tmp = tempfile.mkdtemp(prefix="caddy_pdf_")
    docs_map = {md: i for i, (md, _t) in enumerate(CHAPTERS)}
    ver = version()
    cover = ('<div class="cover"><h1>Cura Caddy</h1><p style="font-size:14pt">A CAD mode for Cura: resize one wall, sketch, push and pull, round edges</p>'
             '<p><span class="pill">work in progress</span> &nbsp; v%s &nbsp; %s</p>'
             '<img src="%s" style="max-height:140mm;border-radius:10px">'
             '<p class="small">Source-available, non-commercial (PolyForm Noncommercial 1.0.0). No warranty, no liability. '
             'Not yet printed on a physical printer.</p></div>') % (
        ver, BUILD_DATE, small_image(os.path.join(ROOT, "docs", "images", "artwork.webp"), tmp))
    toc = "<h1 class='ch' style='page-break-before:always'>Contents</h1><ol>%s</ol>" % "".join(
        '<li><a href="#chapter-%d">%s</a></li>' % (i, t) for i, (_m, t) in enumerate(CHAPTERS))
    chapters = "".join('<div id="chapter-%d"><h1 class="ch">%s</h1>%s</div>' % (i, html.escape(t), render(m, i, tmp, docs_map))
                       for i, (m, t) in enumerate(CHAPTERS))
    page = "<html><head><meta charset='utf-8'><style>%s</style></head><body>%s%s%s</body></html>" % (CSS, cover, toc, chapters)
    hp = os.path.join(tmp, "manual.html")
    open(hp, "w", encoding="utf-8").write(page)
    from playwright.sync_api import sync_playwright
    footer = ("<div style='font-size:7pt;width:100%%;text-align:center;color:#777'>Cura Caddy %s - work in progress - "
              "PolyForm Noncommercial 1.0.0 - page <span class='pageNumber'></span> / <span class='totalPages'></span></div>") % ver
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-proxy-server", "--allow-file-access-from-files"])
        pg = b.new_page()
        pg.goto("file://" + hp)
        pg.pdf(path=out + ".raw", format="A4", print_background=True, display_header_footer=True,
               header_template="<div></div>", footer_template=footer)
        b.close()
    if shutil.which("qpdf"):
        subprocess.run(["qpdf", "--object-streams=generate", "--compress-streams=y", "--recompress-flate",
                        out + ".raw", out], check=True)
        os.remove(out + ".raw")
    else:
        os.replace(out + ".raw", out)
    shutil.rmtree(tmp, ignore_errors=True)
    print("%s  %.2f MB" % (out, os.path.getsize(out) / 1e6))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "CuraCaddy-manual.pdf"))
    a = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    build(a.out)


if __name__ == "__main__":
    sys.exit(main())
