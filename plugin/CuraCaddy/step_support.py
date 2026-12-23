# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Fetching and loading cascadio (OpenCASCADE), used only to read STEP files.

No Cura imports here, so it can be tested on its own. Nothing is downloaded unless the caller
was told to by the user. The wheel is pinned by URL and SHA-256.
"""
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile

try:
    from . import vendor_loader
except ImportError:
    import vendor_loader

VERSION = "0.1.1"
_BASE = "https://files.pythonhosted.org/packages/"
_NAME = "cascadio-0.1.1-cp312-abi3-"
_NAME_310 = "cascadio-0.1.1-cp310-cp310-"
# platform key -> (file name suffix, URL path, sha256, bytes)
WHEELS = {
    "linux_x86_64": ("manylinux_2_27_x86_64.manylinux_2_28_x86_64",
                     "93/d1/163c6847b40650cbb2347407c7f8e79f7e735d7e4a8bca785833b2d28d17/",
                     "9f17efee8ac97483984eedee315d3637f5f28375af524005bd62035d8d2546c6", 28350060),
    "linux_aarch64": ("manylinux_2_27_aarch64.manylinux_2_28_aarch64",
                      "72/f7/c7ca466cfa90ea959c16fda3812f77f472a021abf54e1f09c981235260c1/",
                      "88c0cc218f29942a98c806c4377b93c1ef57154221813cf95a1e0f352e95b96f", 27011399),
    "win_amd64": ("win_amd64",
                  "c2/8c/3c2968a30f8f49edb24834eb7d93016b1f7f99ff2b6a063e07767dffed13/",
                  "b89abd140fb84e27914535d116ffac2bd98bbf14f59436f2cbca0fdda6bf8b86", 16900144),
    "macos_arm64": ("macosx_11_0_arm64",
                    "b4/59/e8e6cc3f2fa07a4cbd36829d5e3fdefeb6ec0c9ef8e48303ff0f0378507f/",
                    "32b6f4f2a749e99c54609a1afcf03b8e522344d84c42b69d221eaff783946f30", 22268234),
    "macos_x86_64": ("macosx_11_0_x86_64",
                     "94/72/c1c0bbddf983e7beab00bb674b969bcc650650011ef156b17f993f469a8b/",
                     "18303485bd19dc156dce54340a5327a3971a751490833e0c4db89eae120b4a7d", 24480742),
}
# The same, for Cura 5.0 to 5.9, which run Python 3.10
WHEELS_310 = {
    "macos_arm64": ("macosx_11_0_arm64",
        "79/d7/088ada15b7d44d00b0de1724fff72898333c3b636374dbe957812f06955b/",
        "fa89a2edde4a419c62fec84815e33503315a04c712347974f0a85352b9e471e6", 22270486),
    "macos_x86_64": ("macosx_11_0_x86_64",
        "d3/46/0946119ce7ddb8ee2b5397d121d0dccc737267a4274b1c766123af6022cd/",
        "31c9fe09cda86b275e941b26f899e5dd25c72a637e72f18edb2810a409bd0c22", 24482590),
    "linux_aarch64": ("manylinux_2_27_aarch64.manylinux_2_28_aarch64",
        "a5/99/5c63e9609eeaddec309f387c6323778cb44eea7bf8921c2f8f7b2a32498f/",
        "48eba1180fa8ad22a5396a556415f6eb14ba4194ded385f27e6394550105eefb", 27017173),
    "linux_x86_64": ("manylinux_2_27_x86_64.manylinux_2_28_x86_64",
        "b7/da/939c56bb3e953a9e66fb5a3619bdf1ce7da8877b69f0f57a0486d708181e/",
        "f3d2835dc6c4719acc33bdae12330c0a87dc8c01808bd7757d914be7fd1636e6", 28355899),
    "win_amd64": ("win_amd64",
        "85/65/e5c7f4ac1fcd997e4735930cf69eb8af71c9216690a009c828b062f841d9/",
        "4bf54cf0815b7dea798a6df8de5afc4e165437f6d89319737f37fc3b6717e044", 16902667),
}
_OLD = sys.version_info[:2] == (3, 10)


def wheel_info():
    """(file name, url, sha256, size) for this computer, or None."""
    entry = (WHEELS_310 if _OLD else WHEELS).get(vendor_loader.platform_key())
    if entry is None:
        return None
    name = (_NAME_310 if _OLD else _NAME) + entry[0] + ".whl"
    return name, _BASE + entry[1] + name, entry[2], entry[3]


def install_dir(base):
    return os.path.join(base, "cascadio-" + VERSION + ("-cp310" if _OLD else ""))


def installed(base):
    return os.path.isfile(os.path.join(install_dir(base), "cascadio", "__init__.py"))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def unpack(wheel_path, base):
    """Verify the wheel then unpack it; the final folder appears in one rename or not at all."""
    info = wheel_info()
    if info is None:
        raise RuntimeError("There is no STEP library for this computer.")
    if _sha256(wheel_path) != info[2]:
        raise RuntimeError("The STEP library file is damaged or not the expected one (checksum differs).")
    os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".unpack-", dir=base)
    try:
        with zipfile.ZipFile(wheel_path) as z:
            for n in z.namelist():
                if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                    raise RuntimeError("Unsafe path in the STEP library file.")
            z.extractall(tmp)
        final = install_dir(base)
        if os.path.isdir(final):
            shutil.rmtree(final)
        os.replace(tmp, final)
    finally:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


def unpack_hand_dropped(base):
    """A wheel the user put into the folder by hand. True if one was found and unpacked."""
    info = wheel_info()
    if info is None:
        return False
    path = os.path.join(base, info[0])
    if not os.path.isfile(path):
        return False
    unpack(path, base)
    return True


def download(base, progress=None):
    """Download the pinned wheel, verify, unpack. progress(fraction) is called as it goes."""
    info = wheel_info()
    if info is None:
        raise RuntimeError("There is no STEP library for this computer.")
    name, url, _sha, size = info
    os.makedirs(base, exist_ok=True)
    part = os.path.join(base, name + ".part")
    try:
        import ssl
        context = ssl.create_default_context()
        try:
            import certifi  # frozen Cura may not find the system certificates
            context.load_verify_locations(certifi.where())
        except ImportError:
            pass
        kwargs = {"context": context} if url.startswith("https:") else {}
        with urllib.request.urlopen(url, timeout=60, **kwargs) as src, open(part, "wb") as dst:
            done = 0
            while True:
                block = src.read(1 << 18)
                if not block:
                    break
                dst.write(block)
                done += len(block)
                if progress:
                    progress(min(1.0, done / float(size)))
        unpack(part, base)
    finally:
        if os.path.exists(part):
            os.remove(part)


def load(base):
    """Import cascadio from the data folder (or from anywhere it already is). None if absent."""
    folder = install_dir(base)
    if not installed(base):
        unpack_hand_dropped(base)
    if installed(base) and folder not in sys.path:
        sys.path.append(folder)
    try:
        import cascadio
    except ImportError:
        if installed(base):
            raise
        return None
    return cascadio


# (linear deflection in mm, angular deflection in radians)
QUALITY = {"normal": (0.05, 0.3), "fine": (0.01, 0.15)}


def step_to_glb_bytes(cascadio, step_path, quality="normal"):
    lin, ang = QUALITY.get(quality, QUALITY["normal"])
    work = tempfile.mkdtemp(prefix="cura_caddy_step_")
    try:
        out = os.path.join(work, "out.glb")
        code = cascadio.step_to_glb(step_path, out, tol_linear=lin, tol_angular=ang, include_brep=True)
        if code != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
            raise RuntimeError("OpenCASCADE could not read this STEP file (error %s)." % code)
        with open(out, "rb") as f:
            return f.read()
    finally:
        shutil.rmtree(work, ignore_errors=True)
