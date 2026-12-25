# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Run Cura Caddy inside a real Cura under Xvfb, with a throwaway HOME.

    python3 tests/smoke_cura.py /path/to/squashfs-root/AppRun [--wheel cascadio-...whl] [--save-docs]

Needs xvfb-run, and manifold3d in this Python (to make the sample part). Installs the plug-in with
install.py, so the real install path is tested too. Your own Cura settings are never touched.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("apprun")
    ap.add_argument("--cura-version", default="5.13")
    ap.add_argument("--wheel", help="local cascadio wheel, used as the download source (tests STEP opening)")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "cura_caddy_smoke"))
    ap.add_argument("--save-docs", action="store_true", help="copy screenshots to docs/images")
    ap.add_argument("--steps", choices=["steps", "deep", "plane", "snap", "view", "notes", "ghosts", "stuck", "bodies", "draw", "prof"], default="steps", help="deep: project files, big model; plane: section view and cut; snap: sketch snapping and distances; view: turning to the sketch, and the window; notes: CAD notes in 3MF files (needs --wheel); ghosts: lining up with fused sketches; draw: a finished sketch, Tab and E; bodies: cutting stacked bodies; stuck: getting out of the section view, and Cura's reset; prof: timings")
    ap.add_argument("--with", dest="other", help="another plug-in's folder (e.g. Staligtights) to install as well")
    ap.add_argument("--no-manifold", action="store_true", help="with --steps deep: remove the bundled library first")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    home = tempfile.mkdtemp(prefix="cc_home_")
    data = os.path.join(home, ".local", "share", "cura", a.cura_version)
    os.makedirs(data)
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env.pop(k, None)
    env.update(HOME=home, USE_SENTRY="0", LANG="C.UTF-8", LC_ALL="C.UTF-8", LIBGL_ALWAYS_SOFTWARE="1",
               CC_HARNESS_OUT=out, CC_HARNESS_MODEL=os.path.join(out, "bracket.stl"))
    subprocess.run([sys.executable, os.path.join(HERE, "make_sample.py"), env["CC_HARNESS_MODEL"]], check=True)
    subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--install"], env=env, check=True)
    shutil.copytree(os.path.join(HERE, "cura_harness", "CaddyHarness"),
                    os.path.join(data, "plugins", "CaddyHarness"), ignore=shutil.ignore_patterns("__pycache__"))
    if a.other:
        name = os.path.basename(os.path.abspath(a.other))
        shutil.copytree(a.other, os.path.join(data, "plugins", name, name))
        env["CC_HARNESS_WITH"] = name
    env["CC_HARNESS_STEPS"] = a.steps
    if a.no_manifold:
        env["CC_NO_MANIFOLD"] = "1"
    if a.wheel:
        env["CC_HARNESS_WHEEL"] = os.path.abspath(a.wheel)
        env["CC_HARNESS_STEP"] = os.path.join(HERE, "data", "surfaces.step" if a.steps == "notes" else "plate.step")
    apprun = os.path.abspath(a.apprun)
    if a.no_manifold:           # one start installs the package, then the library goes missing
        subprocess.run(["timeout", "-s", "KILL", "60", "xvfb-run", "-a", apprun], cwd=os.path.dirname(apprun),
                       env=dict(env, CC_HARNESS_OUT=""), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(os.path.join(data, "plugins", "CuraCaddy", "CuraCaddy", "vendor", "linux_x86_64"))
    with open(os.path.join(out, "cura.stdout"), "w") as log:
        try:
            code = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", apprun], env=env,
                                  cwd=os.path.dirname(apprun), stdout=log, stderr=subprocess.STDOUT,
                                  timeout=900).returncode
        except subprocess.TimeoutExpired:
            code = 124
    logfile = os.path.join(data, "cura.log")
    if os.path.exists(logfile):
        shutil.copy(logfile, os.path.join(out, "cura.log"))
    try:
        with open(os.path.join(out, "results.json")) as fh:
            res = json.load(fh)
    except OSError:
        print("no results: Cura did not get as far as the harness (exit %s); see %s" % (code, out))
        return 1
    for name, ok, detail in res["checks"]:
        print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, detail[:300]))
    failed = sum(not c[1] for c in res["checks"])
    print("%d checks, %d failed, finished=%s, out=%s" % (len(res["checks"]), failed, res["ok"], out))
    if res.get("error"):
        print(res["error"])
    if a.save_docs:
        img = os.path.join(ROOT, "docs", "images")
        os.makedirs(img, exist_ok=True)
        for f in os.listdir(out):
            if f.endswith(".png") and f != "error.png":
                from PIL import Image
                Image.open(os.path.join(out, f)).convert("RGB").save(
                    os.path.join(img, f[:-4] + ".webp"), quality=88, method=6)
    shutil.rmtree(home, ignore_errors=True)
    return 0 if res["ok"] and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
