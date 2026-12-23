#!/usr/bin/env python3
# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Read the CAD notes out of a 3MF saved by Cura Caddy, without Cura.

    python3 tools/caddy_3mf.py part.3mf                         what is in it
    python3 tools/caddy_3mf.py part.3mf --hardpoint-stl out/    one hardpoint STL per part, for mesh-to-CAD apps

From another program:  for part in caddy_3mf.read("part.3mf"): part["V"], part["F"], part["cad"], part["edits"]
V is in mm, Z up, where the part stands on the plate. cad.ids gives the face of each triangle and
cad.faces the exact surfaces, in the same coordinates. Needs numpy. The format is in CAD_NOTES.md.
"""
import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "plugin", "CuraCaddy")]
import cadnotes  # noqa: E402

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
MAX_MODEL = 1 << 30


def _matrix(text):
    m = np.identity(4)
    if text:
        m[:3, :] = np.array(text.split(), float).reshape(4, 3).T
    return m


def _notes(obj, key):
    for e in obj.iter(NS + "metadata"):
        if e.get("name", "").split(":")[-1] == key:
            return cadnotes.loads(e.text or "")
    return None


def _mesh(obj):
    mesh = obj.find(NS + "mesh")
    if mesh is None:
        return None
    V = np.array([(e.get("x"), e.get("y"), e.get("z")) for e in mesh.iter(NS + "vertex")], float).reshape(-1, 3)
    F = np.array([(e.get("v1"), e.get("v2"), e.get("v3")) for e in mesh.iter(NS + "triangle")], np.int64).reshape(-1, 3)
    return (V, F) if len(F) else None


def read(path):
    """A list of dicts: name, V, F, cad (or None), edits, source, sketch (for a live volume), kind."""
    with zipfile.ZipFile(path) as z:
        if z.getinfo("3D/3dmodel.model").file_size > MAX_MODEL:
            raise ValueError("The model inside is too big.")
        text = z.read("3D/3dmodel.model")
    if b"<!DOCTYPE" in text[:4096] or b"<!ENTITY" in text:
        raise ValueError("Not a normal 3MF file.")
    root = ET.fromstring(text)
    objects = {o.get("id"): o for o in root.iter(NS + "object")}
    out = []

    def walk(oid, m, depth=0):
        obj = objects.get(oid)
        if obj is None or depth > 8:
            return
        got = _mesh(obj)
        notes, volume = _notes(obj, cadnotes.PART_KEY), _notes(obj, cadnotes.VOLUME_KEY)
        parts = [(c.get("objectid"), _matrix(c.get("transform"))) for c in obj.iter(NS + "component")]
        if got is None and (notes or volume) and parts:     # Cura keeps the mesh of a part with children in a component
            for i, (cid, cm) in enumerate(parts):
                own = _mesh(objects[cid]) if cid in objects else None
                if own is not None and any(cadnotes.same_mesh(n.get("mesh"), *own) is not None for n in (notes, volume) if n):
                    got, m_own = own, m @ cm
                    parts.pop(i)
                    break
        else:
            m_own = m
        if got is not None:
            V, F = got
            item = {"name": obj.get("name") or "Object %s" % oid, "V": V @ m_own[:3, :3].T + m_own[:3, 3], "F": F,
                    "kind": "volume" if volume else "part", "cad": None, "edits": [], "source": "", "sketch": None}
            for d in (notes, volume):
                by = cadnotes.same_mesh(d.get("mesh"), V, F) if d else None
                if by is None:
                    continue
                to = m_own.copy()
                to[:3, 3] += m_own[:3, :3] @ by
                if d is volume:
                    item["sketch"] = d.get("sketch")
                else:
                    item["edits"], item["source"] = d.get("edits") or [], d.get("source") or ""
                    if isinstance(d.get("hardpoints"), dict):
                        item["cad"] = cadnotes.moved(cadnotes.unpack_cad(d["hardpoints"], len(F)), to)
            out.append(item)
        for cid, cm in parts:
            walk(cid, m @ cm, depth + 1)
    for item in root.iter(NS + "item"):
        walk(item.get("objectid"), _matrix(item.get("transform")))
    return out


def hardpoint_stl(part, path):
    import hstl
    kinds = {"plane": hstl.T_PLANE, "cylinder": hstl.T_CYL, "sphere": hstl.T_SPHERE, "cone": hstl.T_CONE,
             "torus": hstl.T_TORUS, "free": hstl.T_FREE}
    cad = part["cad"]
    return hstl.write(path, part["V"].reshape(-1).tolist(), part["F"].reshape(-1).tolist(), cad.ids.tolist(),
                      {i: kinds[f["t"]] for i, f in enumerate(cad.faces)},
                      [tuple(c) for c in cadnotes.corners(cad, part["V"], part["F"]).tolist()],
                      tol=0.05, by="cura-caddy")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("--hardpoint-stl", metavar="FOLDER", help="write one hardpoint STL per part that has CAD faces")
    a = ap.parse_args()
    parts = read(a.file)
    for i, p in enumerate(parts):
        print("%s: %d triangles (%s)" % (p["name"], len(p["F"]), p["kind"]))
        if p["source"]:
            print("  came from %s" % p["source"])
        if p["sketch"]:
            s = p["sketch"]
            print("  sketch: %s %g x %g mm, %s%s" % (s["shape"], s["w"], s["h"], s["op"],
                                                       ", through" if s["through"] else ", depth %g mm" % s["depth"]))
        for e in p["edits"]:
            print("  edit: %s" % e.get("text", e.get("do", "")))
        if p["cad"] is None:
            continue
        kinds = [f["t"] for f in p["cad"].faces]
        print("  CAD faces: %d (%s), %d of %d triangles named, %d hardpoints" % (
            len(kinds), ", ".join("%d %s" % (kinds.count(k), k) for k in sorted(set(kinds))),
            int((p["cad"].ids >= 0).sum()), len(p["F"]), len(cadnotes.corners(p["cad"], p["V"], p["F"]))))
        if a.hardpoint_stl and p["kind"] == "part":
            os.makedirs(a.hardpoint_stl, exist_ok=True)
            safe = re.sub(r"[^\w.-]+", "_", os.path.splitext(p["name"])[0]).strip(".") or "part"
            path = os.path.join(a.hardpoint_stl, "%s_%d_hardpoint.stl" % (safe, i + 1))
            hardpoint_stl(p, path)
            print("  wrote %s" % path)
    if not any(p["cad"] or p["edits"] or p["sketch"] for p in parts):
        print("No CAD notes in this file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
