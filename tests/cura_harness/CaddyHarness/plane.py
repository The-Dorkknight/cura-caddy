# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Section view and plane cut in real Cura. Run with: smoke_cura.py ... --steps plane"""
import copy
import os
import time

import numpy

from PyQt6.QtCore import QPointF, QUrl

from UM.Mesh.MeshData import MeshData
from UM.Scene.Iterator.DepthFirstIterator import DepthFirstIterator
from UM.Scene.Selection import Selection

from .deep import kids, plastic
from .steps import bbox, slice_gcode, volume, world


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()
    root = controller.getScene().getRoot()

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    def tool():
        controller.setActiveTool("CuraCaddy")
        h.tool = controller.getActiveTool()

    def pixel(at):
        for m in list(app.getVisibleMessages()):     # Cura's own pop-ups can cover the part
            m.hide()
        for _ in range(30):
            app.processEvents()
            time.sleep(0.02)
        h.tool._panel.giveBack()
        img = app.getMainWindow().grabWindow()
        p = h.pixel(at)
        c = img.pixelColor(int(p.x() * img.width() / app.getMainWindow().width()),
                           int(p.y() * img.height() / app.getMainWindow().height()))
        return c.red(), c.green(), c.blue()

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
    tool()
    yield 1000
    vol0, before = volume(node), world(node)[0].copy()
    lo0, hi0 = bbox(node)
    top = 12.0

    h.clickItem(h.item("caddyMode_plane"))
    yield 1200
    st = state()
    h.check("Plane mode opens with a level plane half way up and the view on",
            st["mode"] == "plane" and st["axis"] == "z" and st["pos"] == 12 and st["section"], st)
    h.check("the real part is hidden, the cut-open copy is drawn, nothing sliceable is added",
            not node.isVisible() and h.tool._section.isShowing() and len(h.nodes()) == 1)
    h.check("the part itself is untouched", numpy.array_equal(world(node)[0], before))
    cmd("axis=x")
    cmd("pos=60")
    yield 1000
    panel = h.item("caddyApply")
    bottom = panel.mapToScene(QPointF(0, panel.height())).y()
    h.check("the Cut here button is in sight", bottom <= h.panel().height(), "%.0f" % bottom)
    r, g, b = pixel((lo0[0] + 60, 6, 13))
    h.check("the cut face shows in its own colour (red-orange, not Cura yellow)", r > 120 and r > 1.4 * g and g < 1.3 * b, "%s" % ((r, g, b),))
    h.shot("plane_section")
    cmd("pos=10")
    cmd("flip=1")
    yield 500
    pos = state()["pos"]
    base = h.tool._plane["base"] + h.tool._plane["normal"] * pos
    tip = h.tool.getHandle().arrowTip(base, h.tool._plane["normal"])
    for wait in h.drag3d(tip, tip + h.tool._plane["normal"] * 8):
        yield wait
    h.check("arrow drags the plane in whole mm", 16 <= state()["pos"] <= 20 and state()["pos"] % 1 == 0, state()["pos"])
    cmd("tiltA=20")
    yield 600
    h.check("tilt works", state()["tiltA"] == 20 and h.tool._section.isShowing(), state()["error"])
    h.shot("plane_tilt")

    # the view stays on in other modes, and clicks go through the missing half
    cmd("tiltA=0")
    cmd("pos=10")
    cmd("mode=pushpull")
    h.camera((-230, 90, 40), (-25, 6, 0))
    yield 1500
    h.check("view stays on in Push/Pull", state()["sectionOn"] and not node.isVisible())
    h.click3d((lo0[0] + 10, 6, 13))
    yield 800
    h.check("clicking the cut face says it is not a real face", not state()["pick"] and "section view" in state()["error"], state()["error"])
    h.click3d((lo0[0] + 13.9, 8, 6))              # far wall of the hole, seen through the cut
    yield 800
    h.check("a hole can be picked from the inside", state()["pick"] and state()["cylinder"], state()["pickLabel"] + state()["error"])
    cmd("diameter=11")
    cmd("apply=1")
    yield 1200
    h.check("and resized with the view on", volume(node) < vol0 - 400 and h.tool._section.isShowing(), state()["error"])
    h.shot("plane_inside_edit")
    stack.undo()
    yield 1000
    h.check("undo with the view on", numpy.allclose(world(node)[0], before, atol=1e-4) and h.tool._section.isShowing())

    # nothing may stay hidden
    twin = copy.deepcopy(node)
    twin.callDecoration("setBuildPlateNumber", 0)      # as Cura's own Duplicate does
    root.addChild(twin)
    yield 500
    h.check("a copy made while the view is on is visible", twin.isVisible())
    root.removeChild(twin)
    yield 300
    controller.setActiveStage("PreviewStage")
    yield 1500
    h.check("going to Preview shows the whole part", node.isVisible())
    controller.setActiveStage("PrepareStage")
    yield 1500
    h.tool = controller.getActiveTool() or h.tool
    controller.setActiveTool("TranslateTool")
    yield 800
    h.check("leaving the tool brings the part back", node.isVisible() and h.nodes() == [node]
            and not [c for c in root.getChildren() if c.getName() == "Cura Caddy section"])
    tool()
    cmd("mode=plane")
    yield 800
    Selection.clear()
    yield 600
    h.check("deselecting brings the part back", node.isVisible())
    Selection.add(node)
    yield 800
    cmd("section=true")
    app.getOutputDeviceManager().writeStarted.emit(None)
    yield 500
    h.check("saving brings the part back first", node.isVisible() and not state()["section"])

    # the view includes live cuts; the cut bakes them in
    h.camera()
    cmd("mode=sketch")
    cmd("shape=rect")
    yield 500
    for wait in h.drag3d((-12, top, 3), (10, top, 17)):
        yield wait
    cmd("depth=6")
    cmd("apply=1")
    yield 1000
    pocket = -(bbox(kids(node)[0])[0] - bbox(kids(node)[0])[1])
    lost = pocket[0] * pocket[2] * 6
    Selection.clear()
    Selection.add(node)
    yield 500
    cmd("mode=plane")
    cmd("axis=y")
    cmd("pos=12")
    yield 1000
    man = h.tool._solidNow(node)[1]
    h.check("the view shows the live pocket", man is not None and abs(vol0 - man.volume() - lost) < 5, "%.0f vs %.0f" % (vol0 - man.volume(), lost))
    h.shot("plane_live_pocket")
    cmd("axis=x")
    cmd("pos=30")
    yield 600
    h.clickItem(h.item("caddyApply"))
    yield 1500
    halves = [n for n in h.nodes()]
    total = sum(volume(n) for n in halves)
    boxes = [bbox(n) for n in halves]
    h.check("cut in two: volumes add up, live pocket baked in", len(halves) == 2 and abs(total - (vol0 - lost)) < 3 and not kids(node),
            "%d parts, %.1f vs %.1f %s" % (len(halves), total, vol0 - lost, state()["error"]))
    h.check("both halves on the plate, side by side, visible",
            all(abs(b[0][1]) < 1e-3 for b in boxes) and all(n.isVisible() for n in halves)
            and (boxes[0][1][0] < boxes[1][0][0] or boxes[1][1][0] < boxes[0][0][0]), boxes)
    yield 1500
    h.check("Cura leaves them where they were put", all(numpy.allclose(bbox(n), b, atol=0.02) for n, b in zip(halves, boxes)))
    cmd("section=false")
    h.shot("plane_cut_halves")
    Selection.clear()
    yield 500
    for wait in slice_gcode(h):
        yield wait
    h.check("both halves slice", plastic(h) > 1000 and h.gcode.count(";MESH:") > 2, "%.0f mm" % plastic(h))
    Selection.add(node)
    yield 500
    tool()
    stack.undo()
    yield 1200
    h.check("one undo puts the part and its live pocket back", len(h.nodes()) == 2 and len(kids(node)) == 1
            and abs(volume(node) - vol0) < 0.5)
    stack.redo()
    yield 1000
    h.check("redo", len(h.nodes()) == 2 and not kids(node))
    stack.undo()
    yield 800
    stack.undo()
    yield 800

    # lay flat, on a tilted plane
    cmd("mode=plane")
    cmd("axis=z")
    cmd("pos=8")
    cmd("tiltA=25")
    cmd("lay=true")
    yield 500
    cmd("apply=1")
    yield 1500
    ok = []
    for n in h.nodes():
        v = world(n)[0]
        t = v.reshape(-1, 3, 3)
        flat = (numpy.abs(t[:, :, 1]) < 2e-3).all(axis=1)
        ok.append(numpy.linalg.norm(numpy.cross(t[flat][:, 1] - t[flat][:, 0], t[flat][:, 2] - t[flat][:, 0]), axis=1).sum() / 2)
    h.check("lay flat: both cut faces lie on the plate", len(ok) == 2 and min(ok) > 1000 and abs(ok[0] - ok[1]) < 2, "%s %s" % (ok, state()["error"]))
    h.shot("plane_lay_flat")
    stack.undo()
    yield 1000
    cmd("lay=false")

    # face-aligned, one side only
    cmd("mode=plane")
    h.camera()
    cmd("section=false")
    yield 800
    h.click3d((0, top, 10))
    yield 800
    h.check("clicking a flat face lines the plane up", state()["axis"] == "face", state()["error"])
    cmd("pos=4")
    cmd("keep=shown")
    cmd("apply=1")
    yield 1200
    h.check("keep one side", len(h.nodes()) == 1 and abs(bbox(node)[1][1] - 8) < 1e-3, "%s %s" % (bbox(node), state()["error"]))
    stack.undo()
    yield 800
    cmd("axis=x")
    cmd("pos=0")
    cmd("apply=1")
    yield 500
    h.check("a plane that misses is refused in plain words", "misses the part" in state()["error"] and len(h.nodes()) == 1, state()["error"])

    # broken mesh
    good = node.getMeshData()
    node.setMeshData(MeshData(vertices=good.getVertices()[3:].copy(), normals=good.getNormals()[3:].copy()))
    yield 800
    cmd("axis=x")
    cmd("section=true")
    yield 800
    h.check("broken mesh: the view still opens it", h.tool._section.isShowing(), state()["error"])
    cmd("keep=both")
    cmd("apply=1")
    yield 500
    h.check("broken mesh: two halves refused in plain words", "can't be split" in state()["error"], state()["error"])
    cmd("keep=shown")
    cmd("apply=1")
    yield 1000
    h.check("broken mesh: one side becomes a live cut", len(kids(node)) == 1, state()["note"] + state()["error"])
    Selection.clear()
    yield 500
    for wait in slice_gcode(h):
        yield wait
    xs = [float(p[1:]) for line in h.gcode.splitlines() if line.startswith("G1") and " E" in line and " Y" in line
          for p in line.split() if p[0] == "X"]
    limit = float(app.getGlobalContainerStack().getProperty("machine_width", "value")) / 2 + (lo0[0] + hi0[0]) / 2
    body = h.gcode.split(";LAYER:3")[-1] if h.gcode else ""
    xs = [float(p[1:]) for line in body.splitlines() if line.startswith("G1") and " E" in line and " Y" in line
          for p in line.split() if p[0] == "X"]
    h.check("and slices as half a part", bool(xs) and max(xs) < limit + 0.5, "max X %.1f, plane at %.1f" % (max(xs or [0]), limit))
    Selection.clear()
    app.deleteAll()
    yield 1500

    # ---------- Preview: the sliced layers cut open, support included
    import manifold3d as m
    import trimesh
    table = (m.Manifold.cube((50, 40, 4)).translate((-25, -20, 21)) + m.Manifold.cube((10, 40, 22)).translate((-25, -20, 0))
             + m.Manifold.cube((10, 40, 22)).translate((15, -20, 0)))
    x = table.to_mesh()
    path = os.path.join(h.out, "table.stl")
    trimesh.Trimesh(x.vert_properties, x.tri_verts).export(path)
    app.readLocalFile(QUrl.fromLocalFile(path))
    for _ in range(40):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    app.getGlobalContainerStack().setProperty("support_enable", "value", True)
    for wait in slice_gcode(h):
        yield wait
    gcode = h.gcode
    Selection.add(node)
    controller.setActiveStage("PreviewStage")
    h.camera((90, 110, 150), (0, 8, 0))
    for _ in range(40):                         # Cura builds its layers once Preview is open
        yield 1000
        layered = [n for n in DepthFirstIterator(root) if n.callDecoration("getLayerData") is not None]
        if layered:
            break
    yield 1500
    tool()
    original = layered[0].callDecoration("getLayerData")
    verts = original.getVertices().copy()
    h.shot("preview_whole")
    cmd("mode=plane")
    yield 1500
    ours = layered[0].callDecoration("getLayerData")
    h.check("Preview: Plane mode cuts the layers open", ours is not original and state()["preview"] and state()["axis"] == "y", state()["error"])
    plane = h.tool._planeNow()
    i = ours.getIndices().reshape(-1, 2)
    w = layered[0].getWorldTransformation().getData()
    pts = ours.getVertices()[i] @ w[:3, :3].T + w[:3, 3]
    drawn = numpy.linalg.norm(pts[:, 1] - pts[:, 0], axis=1) > 0
    kinds = ours.getAttribute("line_types")["value"][i[:, 0]][drawn]
    h.check("nothing is drawn past the plane", (pts[drawn] @ plane.n - plane.off).max() < 1e-3 and 0.2 < drawn.mean() < 0.8, "%.2f of the lines" % drawn.mean())
    h.check("support is part of what is shown", (kinds == 4).sum() + (kinds == 7).sum() > 200, "%d support lines" % ((kinds == 4).sum() + (kinds == 7).sum()))
    h.check("layer slider still counts right", ours.getElementCounts() == original.getElementCounts() and len(ours.getIndices()) == len(original.getIndices()))
    h.shot("preview_section")
    d = h.tool._plane
    pos = d["pos"]
    tip = h.tool.getHandle().arrowTip(d["base"] + d["normal"] * pos, d["normal"])
    for wait in h.drag3d(tip, tip + d["normal"] * 8):
        yield wait
    h.check("Preview: the arrow drags the plane", 5 <= abs(state()["pos"] - pos) <= 11, "%s -> %s" % (pos, state()["pos"]))
    view = controller.getActiveView()
    cmd("pos=20")
    view.setLayer(70)
    yield 800
    h.shot("preview_section_layer")
    view.setLayer(view.getMaxLayers())
    cmd("section=false")
    yield 500
    h.check("view off: Cura's own layers are back", layered[0].callDecoration("getLayerData") is original
            and numpy.array_equal(original.getVertices(), verts))
    cmd("section=true")
    yield 500
    controller.setActiveStage("PrepareStage")
    yield 1200
    h.check("back in Prepare: layers restored, solid view takes over", layered[0].callDecoration("getLayerData") is original
            and h.tool._section.isShowing())
    controller.setActiveStage("PreviewStage")
    yield 1500
    h.check("Prepare plane carries on into Preview", layered[0].callDecoration("getLayerData") is not original and node.isVisible())
    controller.setActiveTool("TranslateTool")
    yield 800
    h.check("leaving the tool restores the layers", layered[0].callDecoration("getLayerData") is original)
    plate = app.getMultiBuildPlateModel().activeBuildPlate
    h.check("the G-code was never touched", "".join(controller.getScene().gcode_dict[plate]) == gcode and len(gcode) > 10000)
    # slicing again with the section on
    tool()
    cmd("mode=plane")
    cmd("section=true")
    app.getGlobalContainerStack().setProperty("infill_sparse_density", "value", 40)
    for wait in slice_gcode(h):
        yield wait
    for _ in range(40):
        yield 1000
        fresh = [n for n in DepthFirstIterator(root) if n.callDecoration("getLayerData") is not None]
        if fresh and fresh[0] is not layered[0]:
            break
    yield 1000
    h.check("a new slice is cut open too", fresh and fresh[0] is not layered[0] and h.tool._layers.isShowing()
            and fresh[0] in h.tool._layers._swapped, len(fresh))
    controller.setActiveStage("PrepareStage")
    yield 1000
