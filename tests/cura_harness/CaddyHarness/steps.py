# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The smoke test proper. Scene coordinates: X right, Y up, +Z towards the front."""
import os
import re
import shutil

import numpy

from PyQt6.QtCore import Qt, QUrl

from UM.Math.Vector import Vector
from UM.Scene.Selection import Selection


def world(node):
    d = node.getMeshData()
    v = numpy.asarray(d.getVertices(), float)
    f = d.getIndices()
    f = numpy.arange(len(v)).reshape(-1, 3) if f is None else numpy.asarray(f)
    m = numpy.array(node.getWorldTransformation().getData(), float)
    return v @ m[:3, :3].T + m[:3, 3], f


def bbox(node):
    v, _f = world(node)
    return numpy.round(v.min(axis=0), 3), numpy.round(v.max(axis=0), 3)


def volume(node):
    v, f = world(node)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(numpy.einsum("ij,ij->i", a, numpy.cross(b, c)).sum() / 6)


def hole_width(node):
    """Width in X of the left hole, from its wall vertices."""
    v, _f = world(node)
    mid = (v[:, 0].min() + v[:, 0].max()) / 2
    lo = v[:, 0].min()
    sel = v[(v[:, 0] > lo + 0.5) & (v[:, 0] < mid) & (abs(v[:, 2] - 6) < 4.5)]
    return float(sel[:, 0].max() - sel[:, 0].min())


def run(h):
    app = h.app
    controller = app.getController()
    stack = app.getOperationStack()

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    model = os.environ["CC_HARNESS_MODEL"]
    app.readLocalFile(QUrl.fromLocalFile(model))
    for _ in range(40):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    Selection.clear()
    Selection.add(node)
    h.camera()
    yield 2000
    lo0, hi0 = bbox(node)
    vol0 = volume(node)
    h.check("sample loaded", numpy.allclose(hi0 - lo0, (70, 24, 45), atol=0.05) and abs(lo0[1]) < 0.01,
            "%s %s vol %.0f" % (lo0, hi0, vol0))

    icon = None
    for it in h.items():
        try:
            if it.isVisible() and str(it.property("source").toString()).endswith("CuraCaddy/tool_icon.svg"):
                icon = it
                break
        except Exception:
            pass
    h.check("toolbar button present", icon is not None)
    h.clickItem(icon)
    yield 2500
    h.tool = controller.getActiveTool()
    h.check("tool activates", h.tool is not None and h.tool.getPluginId() == "CuraCaddy",
            h.tool and h.tool.getPluginId())
    h.check("panel loads", h.item("caddyMode_resize") is not None)
    h.check("solid library loaded", state()["noSolid"] == "", state()["noSolid"])
    h.shot("resize")
    v_before = world(node)[0].copy()

    # ---------------------------------------------------------------- resize by dragging
    handle = h.tool.getHandle()
    lo, hi = bbox(node)
    centre = (lo + hi) / 2
    base = numpy.array((hi[0], centre[1], centre[2]))
    tip = handle.arrowTip(base, (1, 0, 0))
    for wait in h.drag3d(tip, tip + (15.3, 0, 0)):
        yield wait
    lo1, hi1 = bbox(node)
    grown = (hi1 - lo1)[0] - 70
    h.check("drag right arrow: wall moves in whole mm", 13 <= grown <= 17 and abs(grown - round(grown)) < 1e-3,
            "grew %.3f" % grown)
    h.check("drag right arrow: left wall stays", abs(lo1[0] - lo[0]) < 1e-3, "%s -> %s" % (lo[0], lo1[0]))
    h.check("other sizes unchanged", numpy.allclose((hi1 - lo1)[1:], (hi - lo)[1:], atol=1e-3))
    stack.undo()
    yield 800
    h.check("one undo restores drag exactly", numpy.allclose(world(node)[0], v_before, atol=1e-4))
    stack.redo()
    yield 800
    h.check("redo", abs((bbox(node)[1] - bbox(node)[0])[0] - 70 - grown) < 1e-3)
    stack.undo()
    yield 800

    # left arrow dragged far past the right wall must not flip
    lo, hi = bbox(node)
    tip = handle.arrowTip((lo[0], centre[1], centre[2]), (-1, 0, 0))
    for wait in h.drag3d(tip, tip + (110, 0, 0)):
        yield wait
    lo1, hi1 = bbox(node)
    h.check("dragging past the far wall stops, never flips",
            abs(hi1[0] - hi[0]) < 1e-3 and 0 < hi1[0] - lo1[0] <= 1.01 and volume(node) > 0,
            "size %.3f vol %.1f" % (hi1[0] - lo1[0], volume(node)))
    stack.undo()
    yield 800

    # typed sizes and anchors
    cmd("anchorX=2")
    cmd("sizeX=90")
    yield 800
    lo1, hi1 = bbox(node)
    h.check("typed X=90 keeping right side", abs(hi1[0] - hi0[0]) < 1e-3 and abs(hi1[0] - lo1[0] - 90) < 1e-3,
            "%s %s" % (lo1, hi1))
    stack.undo()
    yield 600
    cmd("anchorX=1")
    cmd("sizeX=80")
    yield 600
    lo1, hi1 = bbox(node)
    h.check("typed X=80 keeping centre", abs(hi1[0] + lo1[0] - hi0[0] - lo0[0]) < 1e-3
            and abs(hi1[0] - lo1[0] - 80) < 1e-3)
    stack.undo()
    yield 600
    cmd("anchorX=0")
    cmd("sizeZ=30")
    yield 600
    lo1, hi1 = bbox(node)
    h.check("typed Z=30, bottom stays on plate", abs(lo1[1]) < 1e-3 and abs(hi1[1] - 30) < 1e-3, "%s %s" % (lo1, hi1))
    stack.undo()
    yield 600
    w0 = hole_width(node)
    cmd("stretch=true")
    cmd("sizeX=100")
    yield 800
    lo1, hi1 = bbox(node)
    h.check("stretch to 100: hole keeps its size", abs(hi1[0] - lo1[0] - 100) < 1e-3
            and abs(hole_width(node) - w0) < 0.02, "hole %.3f -> %.3f note %s" % (w0, hole_width(node), state()["error"]))
    h.shot("resize_stretch")
    stack.undo()
    yield 600
    cmd("stretch=false")
    cmd("proportional=true")
    cmd("sizeX=105")
    yield 800
    lo1, hi1 = bbox(node)
    h.check("keep proportions x1.5", numpy.allclose(hi1 - lo1, (105, 36, 67.5), atol=1e-2) and abs(lo1[1]) < 1e-3,
            "%s" % (hi1 - lo1))
    stack.undo()
    yield 600
    cmd("proportional=false")
    h.check("all resize undone", numpy.allclose(world(node)[0], v_before, atol=1e-4))

    # turned and mirrored part, then live: Cura's own transforms must not confuse the walls
    from UM.Math.Quaternion import Quaternion
    saved = node.getLocalTransformation()
    node.rotate(Quaternion.fromAngleAxis(numpy.radians(30), Vector(0, 1, 0)))
    node.scale(Vector(-1, 1, 1))
    yield 1200
    lo, hi = bbox(node)
    turned = world(node)[0].copy()
    cmd("anchorX=0")
    cmd("sizeX=90")
    yield 800
    lo1, hi1 = bbox(node)
    h.check("turned and mirrored part: typed size keeps the left wall", abs(lo1[0] - lo[0]) < 1e-3
            and abs(hi1[0] - lo1[0] - 90) < 1e-3 and numpy.allclose((hi1 - lo1)[1:], (hi - lo)[1:], atol=1e-3),
            "%s %s -> %s %s" % (lo, hi, lo1, hi1))
    stack.undo()
    yield 600
    h.check("turned part undo", numpy.allclose(world(node)[0], turned, atol=1e-4))
    node.setTransformation(saved)
    yield 800

    # ---------------------------------------------------------------- sketch
    cmd("mode=sketch")
    yield 800
    top = 12.0
    for wait in h.drag3d((-12, top, 3), (10, top, 17)):
        yield wait
    st = state()
    h.check("drag draws a rectangle on the clicked face",
            st["sketch"] and abs(st["w"] - 22) <= 2 and abs(st["h"] - 14) <= 2, "w %s h %s x %s y %s err %s" %
            (st["w"], st["h"], st["x"], st["y"], st["error"]))
    cmd("w=24")
    cmd("h=12")
    cmd("r=3")
    cmd("depth=6")
    yield 800
    h.shot("sketch")
    n_nodes = len(h.nodes())
    # depth arrow
    sk = h.tool._sk
    abase, adir = h.tool._depthArrow(sk)
    tip = handle.arrowTip(abase, adir)
    for wait in h.drag3d(tip, tip + adir * 3):
        yield wait
    h.check("depth arrow drags", 8 <= state()["depth"] <= 10, state()["depth"])
    cmd("depth=6")
    cmd("apply=1")
    yield 1500
    vols = [n for n in h.nodes() if n.getParent() is node]
    h.check("live cut volume is a child", len(h.nodes()) == n_nodes + 1 and len(vols) == 1)
    cut = vols[0]
    s = cut.callDecoration("getStack")
    h.check("live cut settings", s.getProperty("cutting_mesh", "value") is True
            and s.getProperty("wall_line_count", "value") == 0 and s.getProperty("infill_sparse_density", "value") == 0)
    clo, chi = bbox(cut)
    h.check("live cut size", numpy.allclose(chi - clo, (24, 6.05, 12), atol=0.05) and abs(clo[1] - 6) < 1e-3,
            "%s %s" % (clo, chi))
    import copy as _copy
    twin = _copy.deepcopy(node)
    h.check("duplicating a part copies its volumes and their sketch",
            len(twin.getChildren()) == 1 and twin.getChildren()[0].callDecoration("getCaddyParams")["w"] == 24)
    h.check("part mesh untouched by live volume", numpy.allclose(world(node)[0], v_before, atol=1e-4))
    cmd("mode=sketch")
    yield 800
    h.shot("live_cut_volume")

    Selection.clear()
    Selection.add(cut)
    yield 1200
    h.check("re-select volume edits its sketch", state()["editing"] and state()["w"] == 24, state())
    cmd("w=30")
    yield 800
    clo, chi = bbox(cut)
    h.check("edit width rebuilds volume", abs(chi[0] - clo[0] - 30) < 1e-3, chi - clo)
    stack.undo()
    yield 800
    h.check("undo volume edit", abs((bbox(cut)[1] - bbox(cut)[0])[0] - 24) < 1e-3)

    # moved with Cura's own tools, then edited again: the sketch follows the volume
    from UM.Operations.TranslateOperation import TranslateOperation
    TranslateOperation(cut, Vector(5, 0, 0)).push()
    yield 800
    Selection.clear()
    yield 300
    Selection.add(cut)
    yield 1200
    h.tool = controller.getActiveTool()
    if h.tool.getPluginId() != "CuraCaddy":
        controller.setActiveTool("CuraCaddy")
        yield 800
        h.tool = controller.getActiveTool()
    cmd("mode=sketch")
    before = (bbox(cut)[0] + bbox(cut)[1]) / 2
    cmd("h=14")
    yield 800
    after = (bbox(cut)[0] + bbox(cut)[1]) / 2
    h.check("moved volume keeps its new place when edited", state()["editing"] and abs(before[0] - 4) < 1e-2
            and numpy.allclose(before, after, atol=1e-3), "%s %s %s" % (before, after, state()["error"]))
    stack.undo()
    yield 600
    stack.undo()
    yield 800
    clo, chi = bbox(cut)

    # slice with the live cut in place: there must be a void
    Selection.clear()
    yield 500
    for wait in slice_gcode(h):
        yield wait
    check_void(h, (clo + chi) / 2, 24, 12, 6, 12)

    Selection.add(node)
    yield 800
    h.tool = controller.getActiveTool()
    cmd("mode=sketch")
    yield 500
    h.check("fuse all offered", state()["volumes"] == 1 and h.item("caddyFuseAll") is not None, state()["volumes"])
    cmd("fuseAll=1")
    yield 1500
    lost = vol0 - volume(node)
    want = 6 * (24 * 12 - (4 - numpy.pi) * 9)
    h.check("fuse all cuts the pocket", abs(lost - want) < 12 and not [n for n in h.nodes() if n.getParent() is node],
            "lost %.0f want %.0f err %s" % (lost, want, state()["error"]))
    stack.undo()
    yield 1000
    h.check("one undo restores part and volume", abs(volume(node) - vol0) < 0.5
            and len([n for n in h.nodes() if n.getParent() is node]) == 1)
    stack.undo()
    yield 800
    h.check("undo removes the live volume", len(h.nodes()) == n_nodes)

    # fuse directly, and Add
    for wait in h.drag3d((-10, top, 6), (10, top, 6)):
        yield wait
    cmd("shape=circle")
    Selection.clear()
    Selection.add(node)
    yield 600
    for wait in h.drag3d((0, top, 10), (8, top, 10)):
        yield wait
    cmd("w=16")
    cmd("op=join")
    cmd("depth=8")
    cmd("fuse=true")
    cmd("apply=1")
    yield 1200
    gained = volume(node) - vol0
    h.check("fused round boss", abs(gained - numpy.pi * 64 * 8) < 25, "gained %.0f err %s" % (gained, state()["error"]))
    h.shot("sketch_fused_boss")
    stack.undo()
    yield 800
    h.check("undo boss", numpy.allclose(world(node)[0], v_before, atol=1e-4))

    # free polygon by clicking
    cmd("shape=poly")
    cmd("fuse=false")
    cmd("op=cut")
    yield 500
    for p in ((-14, top, 2), (12, top, 4), (-2, top, 18)):
        h.click3d(p)
        yield 500
    h.click3d((-14, top, 2))
    yield 800
    st = state()
    h.check("polygon closes on first point", st["sketch"] and st["points"] == 3, "points %s err %s" % (st["points"], st["error"]))
    h.shot("sketch_polygon")
    h.key(Qt.Key.Key_Escape)
    yield 500
    h.check("Esc cancels sketch", not state()["sketchFace"])
    cmd("shape=slot")
    cmd("fuse=false")
    for wait in h.drag3d((-14, top, 4), (10, top, 12)):
        yield wait
    st = state()
    h.check("slot drags out", st["sketch"] and st["w"] > st["h"] > 4, "%s x %s %s" % (st["w"], st["h"], st["error"]))
    h.key(Qt.Key.Key_Escape)
    yield 400

    # ---------------------------------------------------------------- push / pull
    cmd("mode=pushpull")
    yield 600
    h.click3d((0, top, 10))
    yield 1000
    st = state()
    h.check("click picks the face", st["pick"] and st["pickLabel"].startswith("Flat face"), st["pickLabel"] + st["error"])
    base, direction = h.tool._pp["base"], h.tool._pp["dir"]
    tip = handle.arrowTip(base, direction)
    for wait in h.drag3d(tip, tip + (0, 5, 0)):
        yield wait
    st = state()
    h.check("drag arrow sets distance", 4 <= st["dist"] <= 6, st["dist"])
    cmd("dist=4")
    yield 500
    h.shot("pushpull")
    h.key(Qt.Key.Key_Return)
    yield 1500
    lo1, hi1 = bbox(node)
    h.check("push/pull applied", volume(node) > vol0 + 4000 and abs(hi1[1] - hi0[1]) < 0.01,
            "vol +%.0f err %s" % (volume(node) - vol0, state()["error"]))
    stack.undo()
    yield 800
    h.check("undo push/pull", numpy.allclose(world(node)[0], v_before, atol=1e-4))
    h.camera((-5, 260, 70), (-10, 6, 0))      # look down into the holes
    yield 1200
    h.click3d((-25, 7, 6 - 3.99))             # back wall of the left hole
    yield 1000
    st = state()
    h.check("click picks a hole", st["pick"] and st["cylinder"] and abs(st["diameter"] - 8) < 0.1,
            "%s %s %s" % (st["pickLabel"], st["diameter"], st["error"]))
    cmd("diameter=12")
    yield 500
    h.camera()
    yield 1000
    h.shot("pushpull_hole")
    cmd("apply=1")
    yield 1500
    lost = vol0 - volume(node)
    h.check("hole resized to 12", abs(lost - numpy.pi * (36 - 16) * 12) < 30 and abs(hole_width(node) - 12) < 0.05,
            "lost %.0f width %.2f %s" % (lost, hole_width(node), state()["error"]))
    stack.undo()
    yield 800

    # ---------------------------------------------------------------- edge
    cmd("mode=edge")
    yield 500
    h.click3d((5, top, 22.3))
    yield 1000
    st = state()
    h.check("click picks an edge", st["edge"], st["edgeLabel"] + st["error"])
    cmd("kind=fillet")
    cmd("size=3")
    yield 500
    h.shot("edge")
    cmd("apply=1")
    yield 1500
    lost = vol0 - volume(node)
    h.check("fillet applied", abs(lost - 9 * (1 - numpy.pi / 4) * 70) < 8, "lost %.1f %s" % (lost, state()["error"]))
    h.shot("edge_done")
    stack.undo()
    yield 800
    h.check("undo fillet", numpy.allclose(world(node)[0], v_before, atol=1e-4))
    h.click3d((5, top, 22.3))
    yield 800
    cmd("kind=chamfer")
    cmd("whole=true")
    cmd("size=2")
    h.check("mixed loop is refused in plain words", not state()["edge"] and "inside edge" in state()["error"],
            state()["error"])
    cmd("whole=false")
    h.click3d((5, 24, -16))           # front edge of the back wall's top
    yield 800
    cmd("whole=true")
    yield 500
    cmd("size=1.5")
    cmd("apply=1")
    yield 1500
    h.check("whole loop chamfer", vol0 - volume(node) > 130, "lost %.1f %s" % (vol0 - volume(node), state()["error"]))
    h.shot("edge_loop_chamfer")
    stack.undo()
    yield 800
    cmd("whole=false")

    # ---------------------------------------------------------------- not watertight: live volume instead
    from UM.Mesh.MeshData import MeshData
    good = node.getMeshData()
    broken = good.getVertices()[3:].copy()          # one triangle missing
    cmd("mode=pushpull")
    node.setMeshData(MeshData(vertices=broken, normals=good.getNormals()[3:].copy()))
    yield 800
    h.click3d((0, top, 10))
    yield 800
    cmd("dist=-3")
    cmd("apply=1")
    yield 1500
    vols = [n for n in h.nodes() if n.getParent() is node]
    h.check("broken mesh: push becomes a live cut", len(vols) == 1
            and vols[0].callDecoration("getStack").getProperty("cutting_mesh", "value") is True,
            state()["note"] + state()["error"])
    stack.undo()
    node.setMeshData(good)
    yield 800

    # ---------------------------------------------------------------- the background-job route for big meshes
    import sys
    module = sys.modules[type(h.tool).__module__]
    heavy, module.HEAVY = module.HEAVY, 10
    cmd("mode=pushpull")
    yield 600
    h.click3d((0, top, 10))
    yield 800
    cmd("dist=2")
    cmd("apply=1")
    yield 2500
    h.check("big-mesh job applies and clears busy", volume(node) > vol0 + 2000 and not state()["busy"],
            "vol +%.0f err %s" % (volume(node) - vol0, state()["error"]))
    module.HEAVY = heavy
    stack.undo()
    yield 800

    # ---------------------------------------------------------------- leave the tool
    cmd("mode=resize")
    yield 500
    controller.setActiveTool("TranslateTool")
    yield 800
    root = controller.getScene().getRoot()
    h.check("deactivate leaves nothing in the scene",
            handle.getParent() is None and handle not in root.getChildren() and len(h.nodes()) == n_nodes)

    # ---------------------------------------------------------------- new body on an empty plate
    Selection.clear()
    app.deleteAll()
    yield 1200
    ext = [e for e in app.getExtensions() if e.getMenuName() == "Cura Caddy"][0]
    ext.openTool()
    yield 1500
    h.tool = controller.getActiveTool()
    h.check("menu on an empty plate: block made, tool open, panel showing",
            h.tool is not None and h.tool.getPluginId() == "CuraCaddy" and len(h.nodes()) == 1
            and h.item("caddyMode_resize") is not None, h.nodes() and bbox(h.nodes()[0]))
    block = h.nodes()[0]
    block.setPosition(Vector(-50, block.getPosition().y, -30))
    cmd("mode=sketch")
    cmd("shape=hex")
    h.camera()
    yield 800
    cmd("newBody=1")
    yield 500
    for wait in h.drag3d((10, 0, 10), (30, 0, 10)):
        yield wait
    cmd("depth=10")
    yield 500
    h.shot("sketch_new_body")
    cmd("apply=1")
    yield 1500
    new = [n for n in h.nodes() if n is not block]
    want = 3 * 3 ** 0.5 / 2 * 20 ** 2 * 10
    h.check("new body sketched on the plate", len(new) == 1 and abs(bbox(new[0])[0][1]) < 0.01
            and abs(volume(new[0]) - want) < want * 0.05,
            new and "%s %s vol %.0f want %.0f" % (bbox(new[0])[0], bbox(new[0])[1], volume(new[0]), want))
    stack.undo()
    yield 800
    h.check("undo new body", len(h.nodes()) == 1)
    Selection.clear()
    app.deleteAll()
    yield 1200

    # ---------------------------------------------------------------- STEP: ask, then download
    step = os.environ.get("CC_HARNESS_STEP")
    if step:
        import sys
        support = sys.modules[type(h.tool).__module__.rsplit(".", 1)[0] + ".step_support"]
        reader_module = sys.modules[support.__name__.rsplit(".", 1)[0] + ".StepReader"]
        wheel = os.environ["CC_HARNESS_WHEEL"]
        key = support.vendor_loader.platform_key()
        wheels = support.WHEELS_310 if support._OLD else support.WHEELS
        suffix, _path, sha, size = wheels[key]
        support._BASE = "file://" + os.path.dirname(wheel) + "/"        # offline stand-in for pypi.org
        wheels[key] = (suffix, "", sha, size)
        app.readLocalFile(QUrl.fromLocalFile(step))
        yield 4000
        offers = [m for m in app.getVisibleMessages() if m.getTitle() == "STEP support"]
        h.check("first STEP file asks before downloading", len(offers) == 1
                and not support.installed(reader_module.lib_dir()) and not h.nodes(),
                offers and offers[0].getText()[:120])
        h.app.getMainWindow().grabWindow().save(os.path.join(h.out, "step_offer.png"))
        if offers:
            offers[0].actionTriggered.emit(offers[0], "download")
        for _ in range(60):
            yield 1000
            if h.nodes():
                break
        yield 1500
        ns = h.nodes()
        size_ok = ns and numpy.allclose(bbox(ns[0])[1] - bbox(ns[0])[0], (40, 10, 30), atol=0.05)
        h.check("after the click: downloaded, verified, STEP opens upright",
                support.installed(reader_module.lib_dir()) and size_ok,
                ns and "%s %s vol %.0f" % (bbox(ns[0])[0], bbox(ns[0])[1], volume(ns[0])))
        bad = os.path.join(h.out, "bad.step")
        with open(bad, "w") as fh:
            fh.write("ISO-10303-21;\nHEADER;\nthis is not a step file\n")
        app.readLocalFile(QUrl.fromLocalFile(bad))
        yield 4000
        h.check("a broken STEP file is refused and Cura carries on", len(h.nodes()) == len(ns))
        if ns:
            Selection.clear()
            Selection.add(ns[0])
            h.camera((110, 130, 150), (0, 5, 0))
            yield 1000
            h.tool = controller.getActiveTool()
            if h.tool.getPluginId() != "CuraCaddy":
                controller.setActiveTool("CuraCaddy")
                yield 800
                h.tool = controller.getActiveTool()
            cmd("mode=pushpull")
            yield 500
            h.click3d((12, 10, 5))
            yield 1000
            h.check("STEP part: face picks", state()["pick"], state()["pickLabel"] + state()["error"])
            cmd("mode=resize")
            yield 800
            h.shot("step_part")


def slice_gcode(h):
    """Slice, and slice again if Cura drops its connection to the engine (it does now and then here)."""
    for attempt in range(3):
        for wait in _slice_once(h):
            yield wait
        if h.gcode:
            return
        h.log("Cura returned no G-code, attempt %d" % (attempt + 1))


def _slice_once(h):
    backend = h.app.getBackend()
    scene = h.app.getController().getScene()
    h.app.getPreferences().setValue("info/send_engine_crash", False)
    try:
        backend._terminate()
    except Exception:
        pass
    yield 4000
    backend.forceSlice()
    yield 4000
    h.gcode = ""
    for _ in range(45):
        plate = h.app.getMultiBuildPlateModel().activeBuildPlate
        gl = getattr(scene, "gcode_dict", {}).get(plate) or []
        if int(getattr(backend, "_backend_state", 0)) == 3 and gl:
            h.gcode = "".join(gl)
            break
        yield 1000
    with open(os.path.join(h.out, "live_cut.gcode"), "w") as fh:
        fh.write(h.gcode)


def check_void(h, centre, w, d, z0, z1):
    """No plastic may be laid inside the pocket (shrunk by 1 mm) between its floor and the top."""
    stack = h.app.getGlobalContainerStack()
    ox = float(stack.getProperty("machine_width", "value")) / 2
    oy = float(stack.getProperty("machine_depth", "value")) / 2
    cx, cy = centre[0] + ox, -centre[2] + oy
    x = y = z = 0.0
    e = last_e = 0.0
    inside = walls = 0
    for line in h.gcode.splitlines():
        if line.startswith("G92"):
            m = re.search(r"E(-?[\d.]+)", line)
            if m:
                e = float(m.group(1))
            continue
        if not line.startswith(("G0", "G1")):
            continue
        vals = {k: float(v) for k, v in re.findall(r"([XYZE])(-?[\d.]+)", line.split(";")[0])}
        nx, ny = vals.get("X", x), vals.get("Y", y)
        z = vals.get("Z", z)
        ne = vals.get("E", e)
        if ne > e and (nx, ny) != (x, y) and z0 + 0.3 < z <= z1:
            for t in (0.1, 0.3, 0.5, 0.7, 0.9):
                px, py = x + (nx - x) * t, y + (ny - y) * t
                if abs(px - cx) < w / 2 - 1 and abs(py - cy) < d / 2 - 1:
                    inside += 1
                elif abs(px - cx) < w / 2 + 1.5 and abs(py - cy) < d / 2 + 1.5:
                    walls += 1
        x, y, e = nx, ny, ne
    h.check("sliced live cut leaves a void with walls round it", h.gcode and inside == 0 and walls > 50,
            "gcode %d bytes, samples inside %d, round it %d" % (len(h.gcode), inside, walls))
