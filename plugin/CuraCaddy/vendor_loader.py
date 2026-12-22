# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Put the bundled manifold3d for this computer on sys.path. Never raises; see problem()."""
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_problem = None


def platform_key():
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    x64 = machine in ("x86_64", "amd64", "x64")
    if sys.platform.startswith("linux"):
        return "linux_x86_64" if x64 else ("linux_aarch64" if arm else None)
    if sys.platform.startswith("win"):
        return "win_amd64" if x64 else None
    if sys.platform == "darwin":
        return "macos_arm64" if arm else ("macos_x86_64" if x64 else None)
    return None


def setup():
    """Import manifold3d from vendor/. Returns True when it works."""
    global _problem
    key = platform_key()
    folder = os.path.join(HERE, "vendor", key or "none")
    if os.path.isdir(folder):
        if folder not in sys.path:
            sys.path.append(folder)
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(folder)
            except OSError:
                pass
    try:
        import manifold3d  # noqa: F401
        _problem = None
        return True
    except Exception as exc:  # ImportError, or a loader error from the binary
        if sys.version_info[:2] not in ((3, 10), (3, 12)):
            why = "this Cura uses Python %d.%d, the bundled library is for 3.10 and 3.12" % sys.version_info[:2]
        elif not os.path.isdir(folder):
            why = "there is no bundled copy for this computer (%s %s)" % (sys.platform, platform.machine())
        else:
            why = str(exc)
        _problem = "Fusing is off: the solid-modelling library (manifold3d) did not load: %s. " \
                   "Resize and live volumes still work." % why
        return False


def problem():
    return _problem
