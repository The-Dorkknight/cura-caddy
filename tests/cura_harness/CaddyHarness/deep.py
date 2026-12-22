# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The slower checks: project save and reopen, a really big model, slicing fused and added parts,
Cura's own tools mixed in, several edits in a row. Run with: smoke_cura.py ... --steps deep"""
import os
import time

import numpy

from PyQt6.QtCore import Qt, QUrl

from UM.Math.Vector import Vector
from UM.Mesh.MeshData import MeshData
from UM.Scene.Selection import Selection

from .steps import bbox, slice_gcode, volume, world


def kids(node):
    return [c for c in node.getChildren() if c.getMeshData() is not None]


def plastic(h):
    """Extruded length in the last slice."""
    import re
    e = last = total = 0.0
    for line in h.gcode.splitlines():
        if line.startswith("G92") and "E" in line:
            last = 0.0
        elif line.startswith("G1") and "E" in line:
            e = float(re.search(r"E(-?[\d.]+)", line).group(1))
            total += max(0.0, e - last)
            last = e
    return total


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    def tool():
        controller.setActiveTool("CuraCaddy")
        h.tool = controller.getActiveTool()

    def pick(node):
        Selection.clear()
        Selection.add(node)

    def sliced():
        Selection.clear()
        yield 500
        for wait in slice_gcode(h):
            yield wait

    app.readLocalFile(QUrl.fromLocalFile(os.environ["CC_HARNESS_MODEL"]))
    for _ in range(40):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    pick(node)
    h.camera()
    yield 1500
    tool()
    yield 1000
    h.tool = controller.getActiveTool()
    vol0, top = volume(node), 12.0
    if os.environ.get("CC_NO_MANIFOLD"):
        h.check("missing library: said in the panel", "Fusing is off" in state()["noSolid"], state()["noSolid"])
        cmd("sizeX=90")
        yield 600
        h.check("missing library: resize works", abs(numpy.ptp(world(node)[0][:, 0]) - 90) < 1e-3)
        stack.undo()
        cmd("mode=pushpull")
        yield 500
        h.click3d((0, top, 10))
        yield 800
        cmd("dist=-3")
        cmd("apply=1")
        yield 1200
        h.check("missing library: push becomes a live cut", len(kids(node)) == 1, state()["note"] + state()["error"])
        h.shot("no_library")
        return

    # ---------- circle, live cut and live add, then slice the added one
    for wait in sliced():
        yield wait
    plain = plastic(h)
    h.check("plain part slices", plain > 100, "%.0f mm" % plain)
    pick(node)
    yield 500
    tool()
    cmd("mode=sketch")
    cmd("shape=circle")
    yield 500
    for wait in h.drag3d((0, top, 6), (5, top, 6)):
        yield wait
    cmd("depth=5")
    st = state()
    h.check("circle drags out", st["sketch"] and 8 <= st["w"] <= 12, "%s %s" % (st["w"], st["error"]))
    cmd("apply=1")
    yield 1200
    h.check("circle live cut made", len(kids(node)) == 1)
    cmd("shape=rect")
    for wait in h.drag3d((-14, top, 14), (12, top, 20)):
        yield wait
    cmd("op=join")
    cmd("depth=10")
    cmd("apply=1")
    yield 1200
    h.check("second volume (add) on the same part", len(kids(node)) == 2, state()["note"] + state()["error"])
    boxes = sorted(tuple(numpy.round(numpy.concatenate(bbox(k)), 2)) for k in kids(node))

    # ---------- save the project, clear, open it again
    path = os.path.join(h.out, "caddy.3mf")
    from UM.Workspace.WorkspaceWriter import WorkspaceWriter
    writer = app.getWorkspaceFileHandler().getWriterByMimeType("application/vnd.ms-package.3dmanufacturing-3dmodel+xml")
    with open(path, "wb") as fh:
        ok = writer.write(fh, app.getWorkspaceFileHandler() and [controller.getScene().getRoot()],
                          WorkspaceWriter.OutputMode.BinaryMode)
    h.check("project saves", ok and os.path.getsize(path) > 1000, os.path.getsize(path))
    Selection.clear()
    app.deleteAll()
    yield 1500
    app.readLocalFile(QUrl.fromLocalFile(path), "open_as_model")
    for _ in range(30):
        yield 1000
        if h.nodes():
            break
    yield 1500
    parents = [n for n in h.nodes() if kids(n)]
    h.log("reopened: %s" % [(n.getName(), n.getParent().getName(), str(bbox(n))) for n in h.nodes()])
    h.check("reopened project: part with its two volumes", len(h.nodes()) == 3, len(h.nodes()))
    cuts = [n for n in h.nodes() if n.callDecoration("getStack").getProperty("cutting_mesh", "value")]
    h.check("reopened project: the cut is still a cut", len(cuts) == 1)
    if parents:
        node = parents[0]
        pick(node)
        yield 800
        tool()
        cmd("mode=sketch")
        yield 500
        before = volume(node)
        h.check("reopened project: FUSE ALL finds both", state()["volumes"] == 2, state()["volumes"])
        cmd("fuseAll=1")
        yield 1500
        change = volume(node) - before
        h.check("reopened project: fuse all works", not kids(node) and change > 0 and not state()["error"],
                "change %.0f %s" % (change, state()["error"]))
        for wait in sliced():
            yield wait
        h.check("fused part slices, with more plastic than the plain one", plastic(h) > plain * 1.02,
                "%.0f vs %.0f" % (plastic(h), plain))
    Selection.clear()
    app.deleteAll()
    yield 1500

    # ---------- edits in a row on one part, with Cura's own tools between
    app.readLocalFile(QUrl.fromLocalFile(os.environ["CC_HARNESS_MODEL"]))
    for _ in range(40):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    pick(node)
    yield 1000
    tool()
    from UM.Operations.ScaleOperation import ScaleOperation
    ScaleOperation(node, Vector(1.2, 1.0, 1.0), set_scale=True).push()
    yield 1000
    start = volume(node)
    depth = len(stack.getOperations())
    h.check("stock Scale first", abs(numpy.ptp(world(node)[0][:, 0]) - 84) < 0.05)
    done = 0
    cmd("mode=pushpull")
    yield 400
    h.click3d((0, top, 10))
    yield 700
    cmd("dist=3")
    cmd("apply=1")
    yield 1000
    done += volume(node) > start + 5000
    cmd("mode=edge")
    cmd("kind=fillet")
    cmd("size=2")
    yield 400
    h.click3d((5, 15, 22.3))
    yield 700
    before = volume(node)
    cmd("apply=1")
    yield 1000
    done += 40 < before - volume(node) < 100
    cmd("mode=pushpull")
    yield 400
    h.click3d((0, 15, 8))
    yield 700
    before = volume(node)
    cmd("dist=-1.5")
    cmd("apply=1")
    yield 1000
    done += volume(node) < before - 2000
    cmd("mode=resize")
    cmd("stretch=true")
    cmd("sizeX=100")
    yield 800
    done += abs(numpy.ptp(world(node)[0][:, 0]) - 100) < 0.01
    cmd("stretch=false")
    cmd("mode=sketch")
    cmd("fuse=true")
    cmd("shape=slot")
    yield 400
    for wait in h.drag3d((-14, 13.5, 4), (12, 13.5, 11)):
        yield wait
    before = volume(node)
    cmd("op=cut")
    cmd("through=true")
    cmd("apply=1")
    yield 1200
    done += volume(node) < before - 1000
    cmd("fuse=false")
    h.check("five edits in a row all take", done == 5, "%d of 5 %s" % (done, state()["error"]))
    h.shot("deep_five_edits")
    for wait in sliced():
        yield wait
    h.check("much-edited part slices", plastic(h) > 100, "%.0f mm" % plastic(h))
    for _ in range(5):
        stack.undo()
        yield 400
    h.check("five undos bring it all back", abs(volume(node) - start) < 0.5, "%.2f vs %.2f" % (volume(node), start))

    # ---------- two models: only the selected one changes
    app.readLocalFile(QUrl.fromLocalFile(os.environ["CC_HARNESS_MODEL"]))
    for _ in range(40):
        yield 1000
        if len(h.nodes()) == 2:
            break
    yield 1500
    other = [n for n in h.nodes() if n is not node][0]
    keep = world(node)[0].copy()
    pick(other)
    yield 500
    tool()
    cmd("mode=resize")
    cmd("sizeX=60")
    yield 800
    h.check("two models: only the picked one changes", abs(numpy.ptp(world(other)[0][:, 0]) - 60) < 1e-2
            and numpy.allclose(world(node)[0], keep, atol=0.01))
    Selection.add(node)
    yield 600
    h.check("two selected: panel asks for one, no crash", not state()["hasNode"], state()["hint"])
    Selection.clear()
    app.deleteAll()
    yield 1500

    # ---------- a really big model
    import manifold3d as m
    n = 1000
    ball = (m.Manifold.sphere(40, n) - m.Manifold.cube((100, 100, 100)).translate((-50, -50, 30))
            - m.Manifold.cube((100, 100, 100)).translate((-50, -50, -130)))
    x = ball.rotate((-90, 0, 0)).to_mesh()
    import trimesh
    big = os.path.join(h.out, "big.stl")
    trimesh.Trimesh(x.vert_properties, x.tri_verts, process=False).apply_transform(
        trimesh.transformations.rotation_matrix(numpy.pi / 2, (1, 0, 0))).export(big)
    app.readLocalFile(QUrl.fromLocalFile(big))
    for _ in range(90):
        yield 1000
        if h.nodes():
            break
    node = h.nodes()[0]
    pick(node)
    yield 3000
    tool()
    lo, hi = bbox(node)
    count = len(world(node)[1])
    cmd("mode=pushpull")
    yield 1000
    t = time.time()
    h.click3d((0, hi[1], 0))
    took = time.time() - t
    yield 1500
    h.check("big model: face picks", state()["pick"], "%d triangles, %.1f s, %s" % (count, took, state()["pickLabel"] + state()["error"]))
    before = volume(node)
    cmd("dist=-5")
    t = time.time()
    cmd("apply=1")
    returned = time.time() - t
    busy = state()["busy"]
    for _ in range(60):
        yield 500
        if not state()["busy"]:
            break
    h.check("big model: push works in the background", volume(node) < before - 10000 and busy and returned < 1.0,
            "window free again after %.2f s, whole job %.1f s, busy %s %s" % (returned, time.time() - t, busy, state()["error"]))
    lo1, hi1 = bbox(node)
    h.check("big model: no skin left at the old height", abs(hi[1] - hi1[1] - 5) < 0.01, "%s -> %s" % (hi[1], hi1[1]))
    cmd("mode=resize")
    yield 800
    lo, hi = bbox(node)
    t = time.time()
    cmd("sizeX=%s" % (float(hi[0] - lo[0]) + 10))
    h.check("big model: typed resize", abs(numpy.ptp(world(node)[0][:, 0]) - (hi[0] - lo[0]) - 10) < 0.01, "%.1f s" % (time.time() - t))
    stack.undo()
    yield 1500
    stack.undo()
    yield 1500
    h.check("big model: undo", abs(volume(node) - before) < 5)

    # undo while a big job is running must not lose or mangle the part
    cmd("mode=pushpull")
    yield 500
    lo, hi = bbox(node)
    h.click3d((0, hi[1], 0))
    yield 1500
    cmd("dist=-5")
    cmd("apply=1")
    controller.setActiveTool("TranslateTool")
    yield 6000
    h.check("leaving the tool during a big job: part untouched", abs(volume(node) - before) < 5
            and handle_gone(h), volume(node) - before)
    h.check("no message left hanging", not [x for x in app.getVisibleMessages() if "Working on" in x.getText()])


def handle_gone(h):
    return h.tool.getHandle().getParent() is None
