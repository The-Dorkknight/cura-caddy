# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Fused sketches stay as ghosts that new ones line up with; they follow the part when it is resized or cut."""
import os
import sys
import zipfile

import numpy

from PyQt6.QtCore import QEvent, Qt, QUrl

from UM.Scene.Selection import Selection

from .steps import bbox, volume


def sound(path):
    """(every edge is shared by exactly two triangles, a line about it, volume) of a 3MF with one object."""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    root = ET.fromstring(zipfile.ZipFile(path).read("3D/3dmodel.model"))
    obj = list(root.iter(ns + "object"))
    v = numpy.array([[float(e.get(k)) for k in "xyz"] for e in obj[0].iter(ns + "vertex")])
    f = numpy.array([[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in obj[0].iter(ns + "triangle")])
    e = numpy.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    there = set(map(tuple, e.tolist()))
    ok = len(obj) == 1 and obj[0].get("id") == "1" and len(there) == len(e) and all((b, a) in there for a, b in there)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return ok, "%d objects, %d corners, %d triangles" % (len(obj), len(v), len(f)), \
        float(numpy.einsum("ij,ij->i", a, numpy.cross(b, c)).sum() / 6)


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    def hover(p):
        h.mouse(QEvent.Type.MouseMove, h.pixel(p), Qt.MouseButton.NoButton)

    def near(a, b, tol=1e-3):
        return numpy.allclose(a, b, atol=tol)

    app.readLocalFile(QUrl.fromLocalFile(os.environ["CC_HARNESS_MODEL"]))
    for _ in range(40):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    Selection.clear()
    Selection.add(node)
    h.camera()
    yield 1200
    controller.setActiveTool("CuraCaddy")
    yield 1000
    h.tool = t = controller.getActiveTool()
    cs = sys.modules[type(t).__module__.rsplit(".", 1)[0] + ".CaddyScene"]
    top = 12.0

    def ghosts():
        return [(loop.mean(axis=0), numpy.ptp(loop, axis=0)) for loop, _n, kid in t._alongside(node) if kid is None]

    # ---------- a fused round pocket and a fused rectangle
    cmd("mode=sketch"); cmd("shape=circle"); cmd("fuse=true")
    for w in h.drag3d((-5, top, 10), (-1, top, 10)):
        yield w
    cmd("w=8"); cmd("x=-5"); cmd("depth=5")
    h.check("circle drawn", state()["sketch"], state()["error"])
    spot = t._sk["frame"].to3d((t._sk["x"], t._sk["y"]))[0]
    cmd("enter=1")
    yield 1200
    h.check("fused: a ghost is left where it was drawn", state()["ghostCount"] == 1 and near(ghosts()[0][0], spot, 0.01), (ghosts(), spot))
    h.shot_here("ghost_seen", spot)

    # ---------- the new circle finds it
    hover(spot + (0.5, 0, 0.4))
    yield 400
    h.check("pointing near it snaps to its centre", t._mark is not None and t._mark["kind"] == "centre"
            and near(t._mark["uv"], (spot[0], -spot[2]), 0.01) or near(t._mark["uv"], t._hover["frame"].to2d(spot)[0], 0.01), t._mark)
    for w in h.drag3d(spot + (0.4, 0, 0.3), spot + (4.3, 0, 0.3)):
        yield w
    st = state()
    h.check("a new circle takes its centre and its size", st["sketch"] and near(t._sk["frame"].to3d((t._sk["x"], t._sk["y"]))[0], spot, 0.01)
            and near(st["w"], 8, 0.02), (st["w"], st["x"], st["y"]))
    cmd("cancel=1")

    # ---------- from the other side: the pocket is blind, so only the ghost and the round wall tell
    h.camera((90, -170, 150), (0, 6, 0))
    yield 900
    under = numpy.array((spot[0], 0.0, spot[2]))
    hover(under + (0.6, 0, 0.5))
    yield 500
    h.check("seen from underneath, where no hole shows", t._mark is not None and t._hover["frame"].n[1] < -0.99
            and near(t._mark["uv"], t._hover["frame"].to2d(spot)[0], 0.01), t._mark)
    h.shot_here("ghost_underneath", under)
    cmd("ghosts=false")
    hover(under + (9, 0, 4)); yield 300
    hover(under + (0.6, 0, 0.5))
    yield 500
    h.check("with ghosts off the round wall is still found", not ghosts() and t._mark is not None
            and t._mark["text"] == "centre of a round part", t._mark)
    cmd("ghosts=true")
    h.camera()
    yield 900

    # ---------- a rectangle on top; its corners and edges can be used
    cmd("shape=rect"); cmd("depth=2")
    for w in h.drag3d((4, top, 8), (14, top, 14)):
        yield w
    cmd("depth=2")
    sk = t._sk
    corner = sk["frame"].to3d(t._polygon(sk).pts)[0]
    cmd("enter=1")
    yield 1200
    cmd("shape=circle")
    hover(corner + (0.3, 0, 0.2))
    yield 400
    h.check("a corner of a fused rectangle is found", t._mark is not None and t._mark["kind"] == "corner"
            and near(t._mark["uv"], t._hover["frame"].to2d(corner)[0], 0.01), t._mark)
    for w in h.drag3d((-20, top, 14), (-17, top, 14)):
        yield w
    cmd("pickRef=1")
    h.click3d(spot + (0.3, 0, 0.2))
    yield 500
    cmd("refX=-15"); cmd("refY=0")
    h.check("distances can be measured from it", near(t._sk["frame"].to3d((t._sk["x"], t._sk["y"]))[0], spot + (-15, 0, 0), 0.01)
            and state()["ref"] == "centre", (state()["ref"], t._sk["x"], t._sk["y"]))
    h.shot("ghost_measure")
    cmd("cancel=1")

    # ---------- resizing: the ghost goes with the hole
    def holes():
        geom = sys.modules[type(t).__module__.rsplit(".", 1)[0] + ".geom"]
        return [c for c, r in geom.round_parts(t._topo(node), numpy.array((0.0, 1.0, 0.0))) if abs(r - 4) < 0.02 and c[1] > 6]

    def on_hole():
        g, c = [k for k in ghosts() if abs(k[1][0] - 8) < 0.05], holes()
        return len(g) == 1 and len(c) == 1 and near(g[0][0][[0, 2]], c[0][[0, 2]], 0.01), (g, c)
    h.check("ghost sits on the hole", *on_hole())
    cmd("mode=resize"); cmd("stretch=true"); cmd("anchorX=2")
    cmd("sizeX=95")
    yield 800
    ok, info = on_hole()
    h.check("still on the hole after a stretch", ok and state()["ghostCount"] == 2, info)
    stack.undo()
    yield 500
    h.check("and after undo", *on_hole())
    cmd("stretch=false"); cmd("sizeX=105")
    yield 800
    h.check("scaled one way: the circle is no circle now, the rectangle still is",
            state()["ghostCount"] == 1 and near(ghosts()[0][1][0], 15, 0.05), (state()["ghostCount"], ghosts()))
    stack.undo()
    yield 500

    # ---------- moved and turned with Cura's own tools
    from UM.Math.Quaternion import Quaternion
    from UM.Math.Vector import Vector
    node.rotate(Quaternion.fromAngleAxis(0.6, Vector.Unit_Y))
    node.translate(Vector(11, 0, -7))
    yield 600
    h.check("turned and moved with Cura's tools", *on_hole())

    # ---------- cut in two and laid flat
    cmd("mode=plane"); cmd("axis=x")
    yield 700
    before = len(h.nodes())
    cmd("lay=true"); cmd("keep=both")
    cmd("enter=1")
    yield 2500
    halves = h.nodes()
    total = []
    for k in halves:
        part = cs.part_of(k)
        got = [loop for loop, _n, kid in t._alongside(k) if kid is None]
        lo, hi = bbox(k)
        inside = all((loop.mean(axis=0) > lo - 0.05).all() and (loop.mean(axis=0) < hi + 0.05).all() for loop in got)
        total.append((len(got), inside, len(part.log)))
    h.check("each ghost stays with the half it is on", len(halves) == before + 1 and sum(k[0] for k in total) == 2
            and all(k[1] for k in total), (total, state()["error"]))
