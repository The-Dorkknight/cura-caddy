# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Sketch snapping, distances from edges and centres, with real mouse events.
Run with: smoke_cura.py ... --steps snap

The top face of the sample runs from x -35 to 35 and z 22.5 (front) to -14.5 (the back wall). Holes at x +-25, z 6."""
import os

import numpy

from PyQt6.QtCore import QEvent, QPointF, Qt, QUrl

from UM.Scene.Selection import Selection

from .steps import bbox, world


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()
    top = 12.0

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    def hover(at):
        h.mouse(QEvent.Type.MouseMove, h.pixel(at), Qt.MouseButton.NoButton)

    def near(a, b, tol=1e-2):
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
    yield 1500
    controller.setActiveTool("CuraCaddy")
    h.tool = controller.getActiveTool()
    yield 1000
    before = world(node)[0].copy()
    h.clickItem(h.item("caddyMode_sketch"))
    yield 1000

    # ---------------------------------------------------------------- pointing, before any button
    hover((11, top, 11))            # Cura needs two moves to notice a new place
    yield 300
    hover((10, top, 10))
    yield 1500
    t = h.tool
    names = [c[2] for c in t._hover["features"].centres] if t._hover else []
    h.check("pointing at a face finds its centres", names.count("centre of the hole") == 2 and "middle of the face" in names, names)
    hover((25.6, top, 5.6))
    yield 400
    h.check("pointing into a hole snaps to its centre", t._mark is not None and t._mark["text"] == "centre of the hole"
            and near(t._mark["uv"], (25, -2)), t._mark)
    h.shot_here("snap_hole_centre", (25.6, top, 5.6))
    hover((34.5, top, 22.1))
    yield 400
    h.check("corner found", t._mark is not None and t._mark["kind"] == "corner" and near(t._mark["uv"], (35, -18.5)), t._mark)
    hover((0.6, top, 22.0))
    yield 400
    h.check("middle of an edge found", t._mark is not None and t._mark["kind"] == "middle" and near(t._mark["uv"], (0, -18.5)), t._mark)
    hover((12, top, 21.9))
    yield 400
    h.check("edge found", t._mark is not None and t._mark["text"] == "edge" and abs(t._mark["uv"][1] + 18.5) < 1e-6, t._mark)

    # ---------------------------------------------------------------- a counterbore: pressed inside the hole
    cmd("shape=circle")
    for wait in h.drag3d((25.5, top, 5.7), (32.2, top, 5.8)):
        yield wait
    st = state()
    h.check("circle drawn from inside the hole is centred on it", st["sketch"] and near((st["x"], st["y"]), (25, -2)),
            "%s %s %s %s" % (st["x"], st["y"], st["w"], st["error"]))
    h.check("circles are measured to the middle", st["dims"] and st["toCentre"] and near((st["dimHiX"], st["dimLoY"]), (10, 16.5)),
            "%s %s" % (st.get("dimHiX"), st.get("dimLoY")))
    h.check("sides have Cura's names", st["names"] == ["Left", "Right", "Front", "Back"], st["names"])
    h.shot("snap_circle_dims")
    cmd("cancel=1")
    for wait in h.drag3d((-5, top, 12), (-5, top, 22.0)):
        yield wait
    st = state()
    h.check("a circle can touch the edge exactly", near(st["w"] / 2, st["dimLoY"]), "%s %s" % (st["w"], st.get("dimLoY")))
    cmd("cancel=1")

    # ---------------------------------------------------------------- rectangle, typed distances
    cmd("shape=rect")
    for wait in h.drag3d((-10, top, 8), (6.2, top, -14.1)):
        yield wait
    st = state()
    h.check("rectangle drawn up to the back edge", st["sketch"] and near(st["dimHiY"], 0), st.get("dimHiY"))
    cmd("w=20")
    cmd("h=10")
    cmd("dimLoX=5")
    cmd("dimLoY=4")
    st = state()
    h.check("typed distances move it, size kept", near((st["w"], st["h"], st["dimLoX"], st["dimLoY"], st["dimHiX"]), (20, 10, 5, 4, 45)),
            {k: st[k] for k in ("w", "h", "x", "y", "dimLoX", "dimLoY", "dimHiX", "dimHiY")})
    field = h.item("caddy_dimLoX")
    h.check("panel shows the distance", field is not None and field.property("text") == "5", field and field.property("text"))
    yield 500
    h.shot("snap_rect_dims")
    cmd("toCentre=true")
    h.check("measured to the middle instead", near((state()["dimLoX"], state()["dimLoY"]), (15, 9)))
    cmd("toCentre=false")

    # measure from a hole
    h.clickItem(h.item("caddyPickRef"))
    yield 500
    h.check("asks what to measure from", state()["pickRef"] and "edge or a hole" in state()["hint"])
    h.click3d((-24, top, 7))
    yield 600
    st = state()
    h.check("hole picked", st["ref"] == "centre" and not st["pickRef"] and near((st["refX"], st["refY"]), (5, -7.5)),
            "%s %s %s" % (st["ref"], st.get("refX"), st.get("refY")))
    cmd("refX=12.5")
    cmd("refY=0")
    st = state()
    h.check("placed from the hole centre", near((st["x"], st["y"]), (-12.5, -2)), "%s %s" % (st["x"], st["y"]))
    yield 400
    h.shot("snap_from_hole")
    h.clickItem(h.item("caddyPickRef"))
    yield 400
    h.check("same button goes back to the edges", state()["ref"] == "" and not state()["pickRef"])
    cmd("pickRef=1")
    h.click3d((35, top, 14))
    yield 600
    st = state()
    h.check("edge picked", st["ref"] == "edge" and near(st["refD"], st["dimHiX"]), "%s %s" % (st["ref"], st.get("refD")))
    cmd("refD=20")
    h.check("placed from the picked edge", near(state()["dimHiX"], 20), state()["dimHiX"])
    cmd("pickRef=1")
    h.key(Qt.Key.Key_Escape)
    yield 300
    h.check("Esc leaves picking, keeps the sketch", not state()["pickRef"] and state()["sketch"])

    # ---------------------------------------------------------------- dragging the shape
    st = state()
    start = numpy.array((st["x"], top, 4 - st["y"]))
    for wait in h.drag3d(start + (2, 0, 1), numpy.array((0.7, top, 3.5)) + (2, 0, 1)):
        yield wait
    st = state()
    h.check("dragged shape snaps to the middle of the face", near((st["x"], st["y"]), (0, 0)) and near((st["w"], st["h"]), (20, 10)),
            "%s %s" % (st["x"], st["y"]))
    for wait in h.drag3d((3, top, 5), (-21.4, top, 9.2)):
        yield wait
    st = state()
    h.check("dragged side snaps to the edge", near(st["dimLoX"], 0), "%s %s" % (st["dimLoX"], st["x"]))
    h.clickItem(h.item("caddyMiddle"))
    yield 400
    h.check("Centre on face", near((state()["x"], state()["y"]), (0, 0)))
    cmd("snap=false")
    for wait in h.drag3d((3, top, 5), (3.6, top, 8.1)):
        yield wait
    st = state()
    h.check("with snapping off it keeps to whole mm only", not near((st["x"], st["y"]), (0, 0)) and near(st["dimLoX"] % 1, 0),
            "%s %s" % (st["x"], st["y"]))
    cmd("snap=true")

    # ---------------------------------------------------------------- the cut lands where the numbers say
    cmd("dimLoX=8")
    cmd("dimHiY=3")
    cmd("depth=4")
    cmd("apply=1")
    yield 1500
    vol = [n for n in h.nodes() if n.getParent() is node]
    lo, hi = bbox(vol[0]) if vol else (numpy.zeros(3), numpy.zeros(3))
    h.check("live volume is where the distances put it", len(vol) == 1 and near((lo[0], hi[0], lo[2], hi[2]), (-27, -7, -11.5, -1.5)),
            "%s %s" % (lo, hi))
    hover((20, top, 15))
    yield 500
    h.check("the live volume's centre can be snapped to", any("volume" in c[2] for c in t._hover["features"].centres) if t._hover else False)
    Selection.clear()
    Selection.add(vol[0])
    yield 1200
    st = state()
    h.check("an applied volume shows its distances again", st["editing"] and st["dims"] and near((st["dimLoX"], st["dimHiY"]), (8, 3)),
            "%s %s %s" % (st["editing"], st.get("dimLoX"), st.get("dimHiY")))
    cmd("dimLoX=2")
    yield 600
    h.check("typing one moves the volume", near(bbox(vol[0])[0][0], -33), bbox(vol[0])[0])
    h.shot("snap_edit_volume")
    stack.undo()
    yield 600
    h.check("undo puts it back", near(bbox(vol[0])[0][0], -27), bbox(vol[0])[0])
    c = (bbox(vol[0])[0] + bbox(vol[0])[1]) / 2
    for wait in h.drag3d((c[0], top, c[2]), (c[0] + 9, top, c[2] + 6)):
        yield wait
    c2 = (bbox(vol[0])[0] + bbox(vol[0])[1]) / 2
    h.check("an applied volume can be dragged", numpy.linalg.norm(c2 - c) > 5 and abs(c2[1] - c[1]) < 1e-3, "%s -> %s" % (c, c2))
    stack.undo()
    yield 500
    stack.undo()
    yield 800
    h.check("part itself never changed", numpy.allclose(world(node)[0], before, atol=1e-4) and len(h.nodes()) == 1, len(h.nodes()))

    # ---------------------------------------------------------------- an upright face, and an empty plate
    Selection.clear()
    Selection.add(node)
    yield 800
    cmd("mode=sketch")
    for wait in h.drag3d((-10, 4, 22.5), (8, 9, 22.5)):
        yield wait
    st = state()
    h.check("front face: named left, right, bottom, top", st["names"] == ["Left", "Right", "Bottom", "Top"]
            and near(st["dimLoX"] + st["w"] + st["dimHiX"], 70) and near(st["dimLoY"] + st["h"] + st["dimHiY"], 12), st["names"])
    cmd("cancel=1")
    cmd("newBody=1")
    for wait in h.drag3d((50, 0, 50), (62, 0, 60)):
        yield wait
    st = state()
    h.check("on the plate: offsets as before, no edge distances", st["sketch"] and not st["dims"] and st["error"] == "", st["error"])
    cmd("cancel=1")
    yield 300
