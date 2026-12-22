# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Cura Caddy installer: installs the plug-in the way Cura's own Marketplace does, then checks it.

Window by default (tkinter); `--text` for a menu in the terminal; or one-shot flags:
  --list | --install | --uninstall | --check   [--only 5.13]
It never writes while Cura is running, never overwrites a damaged packages.json, and only calls
the plug-in "confirmed" when Cura's own log shows it loaded AND the same start finished cleanly.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tools"))
import build_package  # noqa: E402

PACKAGE_ID = build_package.PACKAGE_ID
ID_RE = build_package.ID_RE
LIST_KEYS = {"installed": dict, "to_install": dict, "to_remove": list, "dismissed": list}
__version__ = build_package.plugin_info()["version"]


# ----------------------------------------------------------------------------- finding Cura
def _roots():
    """(label, data_root, config_root, cache_root) for each place a Cura keeps its folders."""
    home = os.path.expanduser("~")
    out = []
    if sys.platform.startswith("win"):
        app = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        loc = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        out.append(("Windows", app, app, loc))
    elif sys.platform == "darwin":
        sup = os.path.join(home, "Library", "Application Support")
        out.append(("macOS", sup, sup, None))
    else:
        out.append(("Linux", os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"),
                    os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"),
                    os.environ.get("XDG_CACHE_HOME") or os.path.join(home, ".cache")))
        fp = os.path.join(home, ".var", "app", "com.ultimaker.cura")
        out.append(("Flatpak", os.path.join(fp, "data"), os.path.join(fp, "config"), os.path.join(fp, "cache")))
    return out


def find_installs():
    """Every Cura version folder found, newest first: dicts with data/config/cache/packages paths."""
    found = []
    for label, data_root, config_root, cache_root in _roots():
        cura = os.path.join(data_root, "cura")
        if not os.path.isdir(cura):
            continue
        for ver in os.listdir(cura):
            data = os.path.join(cura, ver)
            if not re.match(r"^\d+\.\d+", ver) or not os.path.isdir(data):
                continue
            config = os.path.join(config_root, "cura", ver)
            if cache_root is None:
                cache = os.path.join(config, "cache")
            else:
                cache = os.path.join(cache_root, "cura", ver)
                if sys.platform.startswith("win"):
                    cache = os.path.join(cache, "cache")
            pj = os.path.join(data, "packages.json")  # Cura looks in data, then config
            if not os.path.exists(pj) and os.path.exists(os.path.join(config, "packages.json")):
                pj = os.path.join(config, "packages.json")
            found.append({"label": label, "version": ver, "data": data, "config": config,
                          "cache": cache, "packages_json": pj,
                          "plugin_dir": os.path.join(data, "plugins", PACKAGE_ID)})
    found.sort(key=lambda i: [int(p) for p in re.findall(r"\d+", i["version"])], reverse=True)
    return found


def cura_running():
    """Names of running Cura processes (never matches this installer)."""
    names = []
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                                 timeout=20).stdout
            procs = [l.split('","')[0].strip('"') for l in out.splitlines()]
        else:
            out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True,
                                 timeout=20).stdout
            procs = [l.strip() for l in out.splitlines()]
    except Exception:
        return names
    for p in procs:
        low = p.lower()
        if low in ("cura", "cura.exe", "ultimaker-cura", "ultimaker-cura.exe", "ultimaker_cura") \
                or low.startswith("ultimaker-cura") or low.startswith("ultimaker_cura") \
                or low == "cura-bin":
            names.append(p)
    return names


# ----------------------------------------------------------------------------- packages.json
class PackagesError(Exception):
    pass


def read_packages(path):
    """Return the dict in packages.json ({} if missing/empty). Raise PackagesError if it is damaged:
    a damaged file must never be treated as empty and written back (that would wipe Cura's record
    of every other plug-in)."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as exc:
        raise PackagesError("cannot read %s (%s)" % (path, exc))
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise PackagesError("%s is damaged (not valid JSON)" % path)
    if not isinstance(data, dict):
        raise PackagesError("%s is damaged (not a JSON object)" % path)
    for key, typ in LIST_KEYS.items():
        if key in data and not isinstance(data[key], typ):
            raise PackagesError("%s is damaged ('%s' has the wrong type)" % (path, key))
    return data


def write_packages(path, data):
    """Back up the previous good file, then write atomically with fsync."""
    if os.path.exists(path) and os.path.getsize(path) > 0:
        shutil.copy2(path, path + ".bak")
    tmp = path + ".curacaddy.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _hint(inst):
    bak = inst["packages_json"] + ".bak"
    return (" A readable backup may exist at %s." % bak) if os.path.exists(bak) else ""


# ----------------------------------------------------------------------------- actions
def check_package(pkg):
    """Validate the .curapackage before anything is written."""
    with zipfile.ZipFile(pkg) as z:
        names = z.namelist()
        for n in names:
            if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                raise ValueError("unsafe path in package: %s" % n)
        info = json.loads(z.read("package.json").decode("utf-8"))
    pid = info.get("package_id", "")
    if not ID_RE.match(pid) or ".." in pid:
        raise ValueError("bad package id %r" % pid)
    return info


def get_package(workdir):
    for cand in (os.path.join(HERE, "dist", PACKAGE_ID + ".curapackage"),
                 os.path.join(HERE, PACKAGE_ID + ".curapackage")):
        if os.path.exists(cand):
            return cand
    return build_package.build(workdir)  # always matches the code in this folder


def install(inst, pkg):
    """Schedule the install exactly like Cura's Marketplace does; Cura unpacks it on next start."""
    if cura_running():
        return False, "Close Cura first (it saves its settings when it exits and would undo this)."
    info = check_package(pkg)
    try:
        data = read_packages(inst["packages_json"])
    except PackagesError as exc:
        return False, "%s. Nothing was changed.%s" % (exc, _hint(inst))
    os.makedirs(os.path.join(inst["cache"], "cura_packages"), exist_ok=True)
    target = os.path.join(inst["cache"], "cura_packages", PACKAGE_ID + ".curapackage")
    shutil.copy2(pkg, target)
    data.setdefault("installed", {})
    data.setdefault("to_install", {})
    data.setdefault("to_remove", [])
    data.setdefault("dismissed", [])
    data["to_install"][PACKAGE_ID] = {"package_info": info, "filename": target}
    data["to_remove"] = [p for p in data["to_remove"] if p != PACKAGE_ID]
    os.makedirs(os.path.dirname(inst["packages_json"]), exist_ok=True)
    write_packages(inst["packages_json"], data)
    return True, ("Scheduled for Cura %s. Start Cura once and it appears as a button on the left tool bar "
                  "(Cura greys tool buttons until a model is selected; Extensions > Cura Caddy works without one)." % inst["version"])


def uninstall(inst):
    if cura_running():
        return False, "Close Cura first."
    try:
        data = read_packages(inst["packages_json"])
    except PackagesError as exc:
        # rescue path: move the folder aside, leave the damaged list alone
        if os.path.isdir(inst["plugin_dir"]):
            aside = inst["plugin_dir"] + ".removed-%d" % int(time.time())
            os.replace(inst["plugin_dir"], aside)
            return True, "%s. Moved the plug-in folder aside to %s and left packages.json alone." % (exc, aside)
        return False, "%s. Nothing was changed.%s" % (exc, _hint(inst))
    in_list = PACKAGE_ID in data.get("installed", {})
    queued = PACKAGE_ID in data.get("to_install", {})
    flat = os.path.isdir(inst["plugin_dir"]) and not in_list
    if not (in_list or queued or flat):
        return True, "Not installed in Cura %s." % inst["version"]
    if queued:
        del data["to_install"][PACKAGE_ID]
    if in_list:
        data.setdefault("to_remove", [])
        if PACKAGE_ID not in data["to_remove"]:
            data["to_remove"].append(PACKAGE_ID)
    if in_list or queued:
        write_packages(inst["packages_json"], data)
    if flat:
        aside = inst["plugin_dir"] + ".removed-%d" % int(time.time())
        os.replace(inst["plugin_dir"], aside)
    return True, "Will be removed the next time Cura starts."


def status(inst):
    """(state, text) for one Cura copy. 'confirmed' only when Cura's log proves it."""
    try:
        data = read_packages(inst["packages_json"])
    except PackagesError as exc:
        return "bad", str(exc) + ". The installer will not touch it." + _hint(inst)
    if PACKAGE_ID in data.get("to_remove", []):
        return "pending", "Removal scheduled; happens at Cura's next start."
    on_disk = os.path.isfile(os.path.join(inst["plugin_dir"], PACKAGE_ID, "plugin.json")) or \
        os.path.isfile(os.path.join(inst["plugin_dir"], "plugin.json"))
    if PACKAGE_ID in data.get("to_install", {}):        # also an update over an older copy
        return "pending", "Scheduled. Start Cura once to finish."
    if not on_disk:
        return "none", "Not installed."
    log = os.path.join(inst["data"], "cura.log")
    if not os.path.exists(log):
        return "unconfirmed", "Files are in place; Cura has not been started yet."
    with open(log, encoding="utf-8", errors="replace") as f:
        text = f.read()
    failed = re.findall(r"Plugin \[%s\] failed to register: (.+)" % PACKAGE_ID, text)
    if failed and text.rfind("failed to register: ") > text.rfind("Loaded plugin %s " % PACKAGE_ID):
        return "bad", "Cura %s could not start it: %s" % (inst["version"], failed[-1].strip())
    loaded = re.search(r"Loaded plugin %s " % PACKAGE_ID, text) is not None
    finished = ("Booting Cura took" in text) or ("closeApplication" in text)
    crashed = False
    for crash in (os.path.join(inst["data"], "stderr.log"), os.path.join(os.path.dirname(inst["data"]), "stderr.log")):
        if os.path.exists(crash):
            with open(crash, encoding="utf-8", errors="replace") as f:
                if "Fatal Python error" in f.read():
                    crashed = True
    if crashed:
        return "bad", "Cura's crash record (stderr.log) shows a fatal error. Uninstall, then start Cura."
    if loaded and finished:
        return "confirmed", "Loaded, and Cura finished starting."
    if loaded:
        return "unconfirmed", "Loaded, but Cura's log does not show a clean start. NOT confirmed."
    return "unconfirmed", "Files are in place; Cura's last start did not load it. Start Cura and check again."


def find_cura_exe():
    for name in ("UltiMaker-Cura", "cura", "Cura"):
        p = shutil.which(name)
        if p:
            return [p]
    home = os.path.expanduser("~")
    cands = []
    for base in (home, os.path.join(home, "Applications"), os.path.join(home, "Downloads"), "/opt", "/Applications"):
        if os.path.isdir(base):
            for n in os.listdir(base):
                if "cura" in n.lower():
                    cands.append(os.path.join(base, n))
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf and os.path.isdir(pf):
            for n in os.listdir(pf):
                if "cura" in n.lower():
                    cands.append(os.path.join(pf, n, "UltiMaker-Cura.exe"))
    for c in cands:
        if c.endswith(".AppImage") or c.endswith(".exe"):
            return [c]
        if c.endswith(".app"):
            return ["open", c]
    return None


# ----------------------------------------------------------------------------- front ends
ICON = {"confirmed": "OK ", "pending": "...", "unconfirmed": "?  ", "none": "-  ", "bad": "!! "}


def run_text(only=None):
    work = tempfile.mkdtemp(prefix="curacaddy_")
    pkg = None
    while True:
        installs = [i for i in find_installs() if not only or i["version"].startswith(only)]
        print("\nCura Caddy %s installer" % __version__)
        if not installs:
            print("No Cura data folder found. Start Cura once, close it, then run this again.")
        for n, i in enumerate(installs, 1):
            st, txt = status(i)
            print(" %d) Cura %s (%s)  [%s] %s" % (n, i["version"], i["label"], ICON[st], txt))
        if cura_running():
            print(" Cura is running: close it before installing.")
        try:
            ans = input("[i]nstall  [u]ninstall  [c]heck  [s]tart Cura  [q]uit > ").strip().lower()
        except EOFError:
            return 0
        if ans in ("q", ""):
            return 0
        if ans == "s":
            exe = find_cura_exe()
            print("Starting Cura..." if exe else "Could not find Cura; start it yourself.")
            if exe:
                subprocess.Popen(exe)
            continue
        if ans in ("i", "u"):
            for i in installs:
                if ans == "i":
                    pkg = pkg or get_package(work)
                    ok, msg = install(i, pkg)
                else:
                    ok, msg = uninstall(i)
                print(" Cura %s: %s" % (i["version"], msg))


def run_gui(only=None):
    import tkinter as tk
    from tkinter import messagebox, ttk
    work = tempfile.mkdtemp(prefix="curacaddy_")
    root = tk.Tk()
    root.title("Cura Caddy %s installer" % __version__)
    root.geometry("760x420")
    colours = {"confirmed": "#1b8a3a", "pending": "#b36b00", "unconfirmed": "#b36b00", "none": "#666", "bad": "#b00020"}
    ttk.Label(root, text="Cura Caddy for UltiMaker Cura", font=("TkDefaultFont", 14, "bold")).pack(anchor="w", padx=12, pady=(12, 0))
    ttk.Label(root, text="A CAD mode for Cura: resize one face, sketch and cut, push/pull, chamfer and fillet. "
                         "Work in progress, not yet printed on a real printer.", wraplength=720).pack(anchor="w", padx=12)
    frame = ttk.Frame(root)
    frame.pack(fill="both", expand=True, padx=12, pady=8)
    info = ttk.Label(root, text="", wraplength=720, foreground="#444")
    info.pack(anchor="w", padx=12)

    def refresh():
        for w in frame.winfo_children():
            w.destroy()
        installs = [i for i in find_installs() if not only or i["version"].startswith(only)]
        if not installs:
            ttk.Label(frame, text="No Cura data folder found. Start Cura once, close it, then press Check.").pack(anchor="w")
        for i in installs:
            st, txt = status(i)
            row = ttk.Frame(frame)
            row.pack(fill="x", pady=3)
            tk.Label(row, text="●", fg=colours[st]).pack(side="left")
            ttk.Label(row, text="Cura %s (%s): %s" % (i["version"], i["label"], txt), wraplength=660,
                      justify="left").pack(side="left", padx=6)
        run = cura_running()
        info.config(text="Cura is running: close it before installing." if run else "")

    def act(fn, *a):
        msgs = []
        for i in [x for x in find_installs() if not only or x["version"].startswith(only)]:
            if fn is install:
                ok, msg = install(i, get_package(work))
            else:
                ok, msg = uninstall(i)
            msgs.append("Cura %s: %s" % (i["version"], msg))
        messagebox.showinfo("Cura Caddy", "\n\n".join(msgs) or "Nothing to do.")
        refresh()

    def start():
        exe = find_cura_exe()
        if exe:
            subprocess.Popen(exe)
            info.config(text="Cura starting... close it again, then press Check to confirm.")
        else:
            messagebox.showinfo("Cura Caddy", "Could not find Cura. Start it yourself, then press Check.")

    bar = ttk.Frame(root)
    bar.pack(fill="x", padx=12, pady=10)
    for text, cmd in (("Install", lambda: act(install)), ("Uninstall", lambda: act(uninstall)),
                      ("Start Cura", start), ("Check", refresh), ("Close", root.destroy)):
        ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=4)
    refresh()
    root.mainloop()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--text", action="store_true", help="terminal menu instead of a window")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", help="only the Cura version starting with this, e.g. 5.13")
    ap.add_argument("--version", action="version", version="Cura Caddy installer " + __version__)
    a = ap.parse_args(argv)
    if a.list or a.install or a.uninstall or a.check:
        installs = [i for i in find_installs() if not a.only or i["version"].startswith(a.only)]
        if not installs:
            print("No Cura data folder found.")
            return 1
        rc = 0
        work = tempfile.mkdtemp(prefix="curacaddy_")
        for i in installs:
            if a.install:
                ok, msg = install(i, get_package(work))
            elif a.uninstall:
                ok, msg = uninstall(i)
            else:
                st, msg = status(i)
                ok = st != "bad"
                msg = "[%s] %s" % (st, msg)
            print("Cura %s (%s): %s" % (i["version"], i["label"], msg))
            rc |= 0 if ok else 2
        return rc
    if a.text:
        return run_text(a.only)
    try:
        return run_gui(a.only)
    except Exception as exc:  # no display or no tkinter
        print("Window not available (%s). Using the text menu instead.\n"
              "For the window on Debian/Ubuntu/Mint: sudo apt install python3-tk" % exc)
        return run_text(a.only)


if __name__ == "__main__":
    sys.exit(main())
