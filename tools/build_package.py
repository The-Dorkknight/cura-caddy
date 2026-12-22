# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Build CuraCaddy.curapackage (what Cura's own package manager installs).

Usage: python3 tools/build_package.py [--out DIR]   (stdlib only)
Layout inside the zip: package.json + files/plugins/CuraCaddy/<plug-in files>
"""
import argparse
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGIN_DIR = os.path.join(ROOT, "plugin", "CuraCaddy")
PACKAGE_ID = "CuraCaddy"
ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
SKIP_DIRS = {"__pycache__"}
SKIP_FILES = set()


def plugin_info():
    with open(os.path.join(PLUGIN_DIR, "plugin.json"), encoding="utf-8") as f:
        return json.load(f)


def svg_problems(plugin_dir=PLUGIN_DIR):
    """Cura (UM/ColorImage.py) adds fill= to the root <svg>; a second fill= breaks the XML and
    crashes Cura while it builds its window. Return a list of offending files."""
    bad = []
    for base, dirs, files in os.walk(plugin_dir):
        for name in files:
            if name.lower().endswith(".svg"):
                with open(os.path.join(base, name), encoding="utf-8", errors="replace") as f:
                    m = re.search(r"<svg\b[^>]*>", f.read(), re.S)
                if m and re.search(r"\bfill\s*=", m.group(0)):
                    bad.append(os.path.relpath(os.path.join(base, name), plugin_dir))
    return bad


def package_json(info):
    return {
        "author": {"author_id": "The-Dorkknight", "display_name": "Matthew Armstrong",
                   "website": "https://github.com/The-Dorkknight"},
        "description": info.get("description", ""),
        "display_name": "Cura Caddy",
        "icon_url": "",
        "package_id": PACKAGE_ID,
        "package_type": "plugin",
        "package_version": info["version"],
        "sdk_version": "8.0.0",
        "sdk_version_semver": "8.0.0",
        "website": "https://github.com/The-Dorkknight/cura-caddy",
    }


def build(out_dir):
    if not ID_RE.match(PACKAGE_ID):
        raise SystemExit("bad package id")
    bad = svg_problems()
    if bad:
        raise SystemExit("Refusing to build: root <svg> has fill= in %s (it crashes Cura)" % ", ".join(bad))
    info = plugin_info()
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, PACKAGE_ID + ".curapackage")
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("package.json", json.dumps(package_json(info), indent=2))
        for base, dirs, files in os.walk(PLUGIN_DIR):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if name in SKIP_FILES or name.endswith(".pyc"):
                    continue
                full = os.path.join(base, name)
                rel = os.path.relpath(full, PLUGIN_DIR).replace(os.sep, "/")
                z.write(full, "files/plugins/%s/%s" % (PACKAGE_ID, rel))
    os.replace(tmp, path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args(argv)
    print(build(a.out))


if __name__ == "__main__":
    sys.exit(main())
