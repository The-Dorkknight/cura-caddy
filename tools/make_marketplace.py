#!/usr/bin/env python3
# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Make the folder to submit a Cura plug-in to the UltiMaker Marketplace. MARKETPLACE_KIT 1.

    python3 tools/make_marketplace.py [--out dist]

Reads marketplace/listing.json, description.md and release_notes.md, checks the plug-in against UltiMaker's published rules, and writes
<out>/<repo>_v<version>_marketplace/ (and a zip of it):
    1_UPLOAD_THIS_<PackageId>.zip   the source zip the portal asks for: one folder named like the package id
    2_TEXT/                         name, summary, description, release notes, tags: copy and paste
    3_PICTURES/                     icon and screenshots as PNG, numbered in the order to add them
    4_READ_ME_FIRST.html            the steps, with every text and picture on one page
    CHECKS.txt                      what was checked, what a person still has to do
Same file in every plug-in: copy unchanged. Needs Pillow for the pictures.
"""
import argparse
import html
import json
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIMIT = 50 * 1000 * 1000                    # UltiMaker's own limit for a package
SKIP = {"__pycache__", ".git", ".DS_Store", "Thumbs.db"}
SHOT_W = 1400


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def release_notes(version):
    """The changelog entry; marketplace/release_notes.md, if there, is what users get to read instead."""
    m = re.search(r"^## v?%s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(version), read("CHANGELOG.md"), re.S | re.M)
    return m.group(1).strip() if m else ""


def plain(md):
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)\n?", "", md)
    md = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", md)
    return re.sub(r"\*\*|`", "", md)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args()
    cfg = json.loads(read("marketplace", "listing.json"))
    pid, src = cfg["package_id"], os.path.join(ROOT, cfg["plugin_dir"])
    info = json.loads(read(cfg["plugin_dir"], "plugin.json"))
    version = info["version"]
    name = "%s_v%s_marketplace" % (cfg["repo"], version)
    out = os.path.join(os.path.abspath(a.out), name)
    shutil.rmtree(out, ignore_errors=True)
    for d in ("2_TEXT", "3_PICTURES"):
        os.makedirs(os.path.join(out, d))
    notes, checks = plain(release_notes(version)), []

    def check(ok, text):
        checks.append(("OK    " if ok else "FIX   ") + text)

    # ---- the source zip
    upload = os.path.join(out, "1_UPLOAD_THIS_%s.zip" % pid)
    names, code = set(), ""
    with zipfile.ZipFile(upload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, dirs, files in os.walk(src):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            for f in sorted(files):
                if f in SKIP or f.endswith(".pyc"):
                    continue
                rel = os.path.relpath(os.path.join(base, f), src).replace(os.sep, "/")
                names.add(rel)
                z.write(os.path.join(base, f), pid + "/" + rel)
                if f.endswith((".py", ".qml")) and not rel.startswith("vendor/"):
                    with open(os.path.join(base, f), encoding="utf-8") as fh:
                        code += "\n" + fh.read()
        for want, given in (("LICENSE", cfg.get("licence_file", "LICENSE.md")), ("CHANGELOG.md", "CHANGELOG.md"),
                            ("THIRD_PARTY.md", "THIRD_PARTY.md")):
            if want not in names and os.path.exists(os.path.join(ROOT, given)):
                z.write(os.path.join(ROOT, given), pid + "/" + want)
                names.add(want)
    size = os.path.getsize(upload)
    check(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", pid) and os.path.basename(src) == pid,
          "The folder in the zip has the same name as the package id (%s)." % pid)
    check("LICENSE" in names, "There is a licence file in the plug-in's main folder.")
    check("CHANGELOG.md" in names and notes, "There is a changelog with an entry for %s." % version)
    check(size < LIMIT, "The zip is %.1f MB; the limit is 50 MB." % (size / 1e6))
    check(info.get("supported_sdk_versions") and info.get("api"), "plugin.json says which Cura versions it is for: SDK %s."
          % ", ".join(info.get("supported_sdk_versions", [])))
    check(re.fullmatch(r"\d+\.\d+\.\d+", version), "The version is three numbers (%s)." % version)
    title = cfg["name"]
    check(not re.search(r"plug-?in|\d+\.\d+|%s" % re.escape(cfg["author"]), title, re.I),
          "The name has no 'plugin', version or author in it (%s)." % title)
    check("sentry" not in code.lower() and "analytics" not in code.lower(), "No usage tracking code found.")
    if re.search(r"urllib\.request|requests\.|urlopen|HttpRequestManager|QNetworkAccessManager", code):
        checks.append("LOOK  It uses the internet: %s" % (cfg.get("network") or "say in listing.json what for, under network."))
    for t in cfg.get("tell_reviewer", []):
        checks.append("LOOK  " + t)
    for t in ["Scan the zip at virustotal.com (UltiMaker asks for this)."] + cfg.get("before_submitting", []):
        checks.append("TO DO " + t)

    # ---- texts
    if os.path.exists(os.path.join(ROOT, "marketplace", "release_notes.md")):
        notes = plain(read("marketplace", "release_notes.md")).strip()
        checks.append("TO DO Check that marketplace/release_notes.md is about version %s." % version)
    texts = [("1_name.txt", "Name", title), ("2_summary.txt", "Short description", cfg["summary"]),
             ("3_description.txt", "Description", plain(read("marketplace", "description.md")).strip()),
             ("4_release_notes.txt", "Release notes", notes), ("5_tags.txt", "Tags", ", ".join(cfg.get("tags", []))),
             ("6_links.txt", "Website and support", "%s\n%s" % (cfg["website"], cfg["support"])),
             ("7_licence.txt", "Licence", cfg["licence"]),
             ("8_note_to_reviewer.txt", "Note to the reviewer", "\n".join(cfg.get("tell_reviewer", [])))]
    for f, _t, body in texts:
        with open(os.path.join(out, "2_TEXT", f), "w", encoding="utf-8") as fh:
            fh.write(body + "\n")

    # ---- pictures
    from PIL import Image
    pics = []
    icon = Image.open(os.path.join(ROOT, cfg["icon"])).convert("RGBA")
    side = min(icon.size)
    check(icon.width == icon.height, "The icon is square (%d x %d)." % icon.size)
    icon = icon.crop(((icon.width - side) // 2, (icon.height - side) // 2, (icon.width + side) // 2, (icon.height + side) // 2))
    for s in (512, 128):
        icon.resize((s, s), Image.LANCZOS).save(os.path.join(out, "3_PICTURES", "0_icon_%d.png" % s))
    for i, (path, caption) in enumerate(cfg["pictures"], 1):
        im = Image.open(os.path.join(ROOT, path)).convert("RGB")
        if im.width > SHOT_W:
            im = im.resize((SHOT_W, round(im.height * SHOT_W / im.width)), Image.LANCZOS)
        f = "%d_%s.png" % (i, re.sub(r"[^a-z0-9]+", "_", caption.lower()).strip("_")[:40])
        im.save(os.path.join(out, "3_PICTURES", f))
        pics.append((f, caption))
    check(len(pics) >= 3, "%d screenshots." % len(pics))
    head = "%s %s for the UltiMaker Marketplace\n\n" % (title, version)
    with open(os.path.join(out, "CHECKS.txt"), "w", encoding="utf-8") as fh:
        fh.write(head + "\n".join(checks) + "\n\nThe rules checked are UltiMaker's own list:\n"
                 "https://github.com/Ultimaker/Cura/wiki/Creating-Packages-Plugins-For-The-Marketplace\n"
                 "Picture sizes and text lengths are not in that list: go by what the form on the portal says.\n")

    # ---- one page with everything
    e = html.escape
    colour = {"OK": "#1a7f37", "FIX": "#c62828", "LOOK": "#b26a00", "TO": "#1f6feb"}
    steps = ["Sign in at <a href='https://contribute.ultimaker.com'>contribute.ultimaker.com</a> with an UltiMaker account (free).",
             "Add a new plug-in. The package id is <b>%s</b>. It can't be changed later." % e(pid),
             "Copy the texts below into the form. Leave out any the form doesn't ask for.",
             "Add the icon and pictures from <b>3_PICTURES</b>.",
             "On the <b>Edit release</b> screen, upload <b>1_UPLOAD_THIS_%s.zip</b>." % e(pid),
             "Download the package the portal makes, drop it on Cura, restart Cura and try it.",
             "Submit. UltiMaker tests it and reads the code. If they want changes, they send a list.",
             "When they approve it, press publish yourself. Later versions: duplicate the release and raise the version."]
    page = ["<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>%s</title>" % e(head.strip()),
            "<style>body{font:17px/1.5 system-ui,sans-serif;max-width:860px;margin:auto;padding:24px;color:#1c2330;background:#fff}"
            "h1{font-size:28px}h2{margin-top:36px;color:#1f5fd0}pre{white-space:pre-wrap;background:#f2f6ff;padding:14px;border-radius:10px;font:15px/1.5 system-ui}"
            "img{max-width:100%;border-radius:10px;border:1px solid #cdd8ee}li{margin:8px 0}button{float:right;padding:6px 14px}</style>",
            "<h1>%s %s: Marketplace kit</h1><h2>Steps</h2><ol>%s</ol><h2>Checks</h2><ul>" % (
                e(title), e(version), "".join("<li>%s</li>" % s for s in steps))]
    page += ["<li style='color:%s'>%s</li>" % (colour[c.split()[0]], e(c)) for c in checks]
    page.append("</ul><h2>Texts</h2>")
    for i, (_f, t, body) in enumerate(texts):
        if body.strip():
            page.append("<h3>%s <button onclick=\"navigator.clipboard.writeText(document.getElementById('t%d').innerText)\">Copy</button></h3>"
                        "<pre id='t%d'>%s</pre>" % (e(t), i, i, e(body)))
    page.append("<h2>Pictures</h2><p><img src='3_PICTURES/0_icon_128.png' alt='Icon' width='128'></p>")
    page += ["<p><img src='3_PICTURES/%s' alt='%s'><br>%s</p>" % (f, e(c), e(c)) for f, c in pics]
    with open(os.path.join(out, "4_READ_ME_FIRST.html"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(page))
    done = shutil.make_archive(out, "zip", os.path.dirname(out), name)
    print("\n".join(checks))
    print("%s  %.1f MB" % (done, os.path.getsize(done) / 1e6))
    return 1 if any(c.startswith("FIX") for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
