# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Checks that need neither Cura nor the network: package, installer, STEP library handling."""
import hashlib
import json
import os
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin", "CuraCaddy")
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools"), PLUGIN]

import build_package  # noqa: E402
import install  # noqa: E402
import step_support  # noqa: E402
import vendor_loader  # noqa: E402


def test_icon_has_no_fill_on_root_svg():
    assert build_package.svg_problems() == []       # a fill= there crashes Cura


def test_versions_agree():
    with open(os.path.join(PLUGIN, "plugin.json")) as fh:
        version = json.load(fh)["version"]
    with open(os.path.join(ROOT, "CHANGELOG.md")) as fh:
        assert "## " + version in fh.read()


def test_package_carries_every_platform(tmp_path):
    pkg = build_package.build(str(tmp_path))
    names = zipfile.ZipFile(pkg).namelist()
    for folder in ("linux_x86_64", "win_amd64", "macos_arm64", "macos_x86_64"):
        assert any("/vendor/%s/manifold3d" % folder in n for n in names), folder
    assert any(n.endswith("vendor/licenses/manifold3d-LICENSE.txt") for n in names)
    assert install.check_package(pkg)["package_id"] == "CuraCaddy"
    assert not any("cascadio" in n or "__pycache__" in n for n in names)
    assert os.path.getsize(pkg) < 10e6


def test_damaged_packages_json_is_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "cura_running", lambda: [])
    pj = tmp_path / "packages.json"
    pj.write_text("{ broken")
    inst = {"packages_json": str(pj), "cache": str(tmp_path / "cache"), "plugin_dir": str(tmp_path / "p"),
            "version": "5.13", "data": str(tmp_path)}
    ok, _msg = install.install(inst, build_package.build(str(tmp_path / "dist")))
    assert not ok and pj.read_text() == "{ broken"


def test_install_is_scheduled_the_marketplace_way(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "cura_running", lambda: [])
    inst = {"packages_json": str(tmp_path / "packages.json"), "cache": str(tmp_path / "cache"),
            "plugin_dir": str(tmp_path / "p"), "version": "5.13", "data": str(tmp_path)}
    ok, _msg = install.install(inst, build_package.build(str(tmp_path / "dist")))
    data = json.loads((tmp_path / "packages.json").read_text())
    assert ok and os.path.isfile(data["to_install"]["CuraCaddy"]["filename"])


def _fake_wheel(tmp_path, monkeypatch):
    wheel = tmp_path / "src.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("cascadio/__init__.py", "")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    monkeypatch.setattr(vendor_loader, "platform_key", lambda: "linux_x86_64")
    monkeypatch.setitem(step_support.WHEELS, "linux_x86_64", ("x", "", digest, wheel.stat().st_size))
    return wheel


def test_step_wheel_dropped_in_by_hand(tmp_path, monkeypatch):
    wheel = _fake_wheel(tmp_path, monkeypatch)
    base = tmp_path / "libs"
    base.mkdir()
    assert not step_support.unpack_hand_dropped(str(base))
    (base / step_support.wheel_info()[0]).write_bytes(wheel.read_bytes())
    assert step_support.unpack_hand_dropped(str(base)) and step_support.installed(str(base))


def test_step_wheel_with_wrong_checksum_is_refused(tmp_path, monkeypatch):
    wheel = _fake_wheel(tmp_path, monkeypatch)
    wheel.write_bytes(wheel.read_bytes() + b"x")
    with pytest.raises(RuntimeError):
        step_support.unpack(str(wheel), str(tmp_path / "libs"))
    assert not step_support.installed(str(tmp_path / "libs"))


def test_pins_are_complete():
    for suffix, path, sha, size in step_support.WHEELS.values():
        assert len(sha) == 64 and path.endswith("/") and 10e6 < size < 35e6


def _inst(tmp_path, log):
    folder = tmp_path / "plugins" / "CuraCaddy"
    (folder / "CuraCaddy").mkdir(parents=True)
    (folder / "CuraCaddy" / "plugin.json").write_text("{}")
    (tmp_path / "cura.log").write_text(log)
    return {"packages_json": str(tmp_path / "packages.json"), "plugin_dir": str(folder), "data": str(tmp_path),
            "version": "5.14"}


FAILED = "x Plugin [CuraCaddy] failed to register: No module named 'shapely'\nBooting Cura took 3 seconds\n"


def test_check_gives_curas_reason(tmp_path):
    state, text = install.status(_inst(tmp_path, FAILED))
    assert state == "bad" and "No module named 'shapely'" in text
    (tmp_path / "cura.log").write_text(FAILED + "Loaded plugin CuraCaddy 0.2.1\nBooting Cura took 3 seconds\n")
    assert install.status(_inst2(tmp_path))[0] == "confirmed"


def _inst2(tmp_path):
    return {"packages_json": str(tmp_path / "packages.json"), "plugin_dir": str(tmp_path / "plugins" / "CuraCaddy"),
            "data": str(tmp_path), "version": "5.14"}


def test_old_failure_is_not_shown_once_an_update_is_queued(tmp_path):
    inst = _inst(tmp_path, FAILED)
    (tmp_path / "packages.json").write_text(json.dumps({"to_install": {"CuraCaddy": {}}}))
    assert install.status(inst)[0] == "pending"
