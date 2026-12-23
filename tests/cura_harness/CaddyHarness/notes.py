# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""CAD notes in 3MF files: open a STEP, edit it, save, clear the plate, open the 3MF, carry on editing."""
import inspect
import os
import sys

import numpy

from PyQt6.QtCore import QUrl

from UM.Mesh.MeshWriter import MeshWriter
from UM.OutputDevice import OutputDeviceError
from UM.Scene.Selection import Selection
from UM.Workspace.WorkspaceWriter import WorkspaceWriter

from .steps import bbox, slice_gcode, volume, world

MIME = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    controller.setActiveTool("CuraCaddy")
    yield 800
    # the tool may be off with nothing selected, so take it from the list
    h.tool = controller.getTool("CuraCaddy")
    base = type(h.tool).__module__.rsplit(".", 1)[0]
    support, notes, cs = (sys.modules[base + "." + k] for k in ("step_support", "cadnotes", "CaddyScene"))
    lib = sys.modules[base + ".StepReader"].lib_dir()
    wheel = os.environ["CC_HARNESS_WHEEL"]
    wheels = support.WHEELS_310 if support._OLD else support.WHEELS
    suffix, _path, sha, size = wheels[support.vendor_loader.platform_key()]
    support._BASE = "file://" + os.path.dirname(wheel) + "/"
    wheels[support.vendor_loader.platform_key()] = (suffix, "", sha, size)
    support.download(lib)

    def cad_ok(node):
        """(faces, share of triangles named, worst distance of a corner from its face)"""
        part = cs.part_of(node)
        if part is None or part.cad is None:
            return 0, 0.0, 99.0
        v, f = cs.local_mesh(node.getMeshData())
        worst = 0.0
        for i, t in notes._groups(part.cad.ids, len(part.cad.faces)):
            if part.cad.faces[i]["t"] != "free":
                worst = max(worst, float(notes.off_surface(part.cad.faces[i], v[f[t]].reshape(-1, 3))[0].max()))
        return len(part.cad.faces), float((part.cad.ids >= 0).mean()), worst

    def kinds(node):
        k = [f["t"] for f in cs.part_of(node).cad.faces]
        return {t: k.count(t) for t in sorted(set(k))}

    def opened(path, how=None):
        app.readLocalFile(QUrl.fromLocalFile(path), *((how,) if how else ()))
        for _ in range(40):
            yield 700
            if h.nodes():
                break
        yield 1500

    def tool(node):
        Selection.clear()
        Selection.add(node)
        yield 500
        controller.setActiveTool("CuraCaddy")
        h.tool = controller.getActiveTool()
        yield 800

    for w in opened(os.environ["CC_HARNESS_STEP"]):
        yield w
    node = h.nodes()[0]
    n, share, worst = cad_ok(node)
    h.check("STEP opens with its CAD faces", n == 13 and share == 1 and worst < 1e-3, (n, share, worst, kinds(node)))
    first = n
    h.camera()
    for w in tool(node):
        yield w
    h.check("panel says so", "CAD faces from surfaces.step" in state()["notesText"], state()["notesText"])
    top = bbox(node)[0][1] + 12

    # a fused pocket, a hole made bigger, a chamfer, one stretch and a live cut
    x0, _y, z0 = bbox(node)[0]
    cmd("mode=sketch"); cmd("shape=rect"); cmd("fuse=true"); cmd("depth=5")
    yield 400
    for w in h.drag3d((x0 + 25, top, z0 + 4), (x0 + 33, top, z0 + 10)):
        yield w
    h.check("pocket drawn", state()["sketch"], state()["error"])
    cmd("enter=1")
    yield 1500
    n, share, worst = cad_ok(node)
    h.check("faces kept after a fused pocket", n == first + 5 and share > 0.99 and worst < 0.06, (n, share, worst, kinds(node)))
    stack.undo()
    yield 700
    h.check("undo brings the old faces back", cad_ok(node)[0] == first and not cs.part_of(node).log)
    stack.redo()
    yield 700
    cmd("mode=resize"); cmd("stretch=true"); cmd("anchorX=0")
    yield 300
    cmd("sizeX=%g" % (state()["sizeX"] + 10))
    yield 900
    n, share, worst = cad_ok(node)
    h.check("faces kept after a stretch", n == first + 5 and share > 0.99 and worst < 0.06, (n, share, worst, kinds(node)))
    cmd("mode=sketch"); cmd("shape=circle"); cmd("fuse=false")
    yield 400
    x0, _y, z0 = bbox(node)[0]
    for w in h.drag3d((x0 + 30, top, z0 + 30), (x0 + 33, top, z0 + 30)):
        yield w
    cmd("enter=1")
    yield 1200
    vols = cs.live_volumes(node)
    h.check("a live cut hangs under the part", len(vols) == 1, state()["error"])
    drawn = dict(vols[0].callDecoration("getCaddyParams"))
    log = [e["text"] for e in cs.part_of(node).log]
    h.check("the edits are noted, in order", len(log) == 2 and "Resized" in log[1], log)
    h.shot("notes_panel")
    before, faces_before = volume(node), kinds(node)

    # ---------- the Export button, with the file dialog answered for us
    device = app.getOutputDeviceManager().getOutputDevice("local_file")
    asked = []
    real = device.requestWrite

    def fake(nodes, file_name=None, limit_mimetypes=None, file_handler=None, **kw):
        asked.append((nodes, file_name, limit_mimetypes, kw))
        t = [t for t in file_handler.getSupportedFileTypesWrite() if t["mime_type"] == MIME][0]
        args = (os.path.join(h.out, "part.3mf"), t, file_handler, nodes, True, {})
        device._performWrite(*args[:len(inspect.signature(device._performWrite).parameters)])     # 4 in old Curas
    device.requestWrite = fake
    cmd("export3mf=1")
    yield 3000
    h.check("Export 3MF writes the selected part", len(asked) == 1 and asked[0][0] == [node]
            and os.path.getsize(os.path.join(h.out, "part.3mf")) > 1000, asked and asked[0][1:3])
    from .ghosts import sound
    ok, info, solid = sound(os.path.join(h.out, "part.3mf"))
    cut = before - volume(vols[0]) * 5 / 5.05       # the tool sticks out 0.05 mm on purpose
    h.check("the export is one watertight solid with the cut made real", ok and abs(solid - cut) < 0.5, (info, solid, cut))
    h.check("nothing in Cura changed", kinds(node) == faces_before and len(cs.live_volumes(node)) == 1)

    def cancelled(*a, **k):
        raise OutputDeviceError.UserCanceledError()
    device.requestWrite = cancelled
    cmd("export3mf=1")
    h.check("cancelling the save dialog is fine", not state()["error"], state()["error"])
    device.requestWrite = real

    # ---------- a project file as well
    device.writeStarted.emit(device)
    project = os.path.join(h.out, "project.3mf")
    writer = app.getWorkspaceFileHandler().getWriterByMimeType(MIME)
    with open(project, "wb") as fh:
        h.check("project saves", writer.write(fh, [controller.getScene().getRoot()], WorkspaceWriter.OutputMode.BinaryMode))

    for path, name in ((os.path.join(h.out, "part.3mf"), "3MF part"), (project, "project file")):
        controller.setActiveTool("TranslateTool")
        Selection.clear()
        app.deleteAll()
        yield 1500
        for w in opened(path, "open_as_model"):
            yield w
        ns = h.nodes()
        if name == "3MF part":
            h.check("3MF part: opens as one solid", len(ns) == 1 and abs(volume(ns[0]) - cut) < 0.5, (len(ns), volume(ns[0])))
            for w in tool(ns[0]):
                yield w
            st = state()
            h.check("3MF part: the sketch is offered back", st["live"] == 1 and st["ghostCount"] >= 1, (st["live"], st["ghostCount"]))
            place = bbox(ns[0])
            n_baked, share, worst = cad_ok(ns[0])
            h.check("3MF part: faces of the finished solid are there", n_baked == first + 7 and share > 0.99 and worst < 0.06,
                    (n_baked, share, worst, kinds(ns[0])))
            h.shot("notes_revive")
            controller.setActiveTool("TranslateTool")
            Selection.clear()
            for _try in range(3):               # the engine drops its connection now and then in a test box
                for w in slice_gcode(h):
                    yield w
                if (h.gcode or "").count("G1") > 1000:
                    break
            with open(os.path.join(h.out, "part.gcode"), "w") as fh:
                fh.write(h.gcode or "")
            h.check("3MF part: slices, and no notes end up in the G-code", (h.gcode or "").count("G1") > 1000
                    and "caddy" not in h.gcode.lower().replace("cura caddy", ""), len(h.gcode or ""))
            for w in tool(ns[0]):
                yield w
            cmd("revive=1")
            yield 1200
            h.check("3MF part: taken apart in place", numpy.allclose(bbox(ns[0]), place, atol=0.01)
                    and abs(volume(ns[0]) - before) < 0.5 and state()["live"] == 0, (bbox(ns[0]), place, volume(ns[0]), before))
            stack.undo()
            yield 600
            h.check("3MF part: that can be undone", state()["live"] == 1 and len(h.nodes()) == 1 and abs(volume(ns[0]) - cut) < 0.5)
            stack.redo()
            yield 600
            ns = h.nodes()
        part = [k for k in ns if any(c.getMeshData() is not None for c in k.getChildren())] or \
               [k for k in ns if k.getName().startswith("surfaces")]
        h.log([(k.getName(), k.getParent().getName(), len(k.getChildren()), list(k.metadata)) for k in ns])
        h.check(name + ": part and volume are back", len(ns) == 2 and part, len(ns))
        node = part[0]
        for w in tool(node):
            yield w
        n, share, worst = cad_ok(node)
        h.check(name + ": every face is back", kinds(node) == faces_before and share > 0.99 and worst < 0.06,
                (n, share, worst))
        h.check(name + ": the edits are listed", [e["text"] for e in cs.part_of(node).log] == log)
        v = [k for k in ns if k is not node][0]
        cmd("mode=sketch")
        Selection.clear()
        Selection.add(v)
        yield 900
        st = state()
        h.check(name + ": the sketch can be edited again", st["editing"] and abs(st["w"] - drawn["w"]) < 0.01
                and st["shape"] == "circle" and abs(st["depth"] - drawn["depth"]) < 1e-6, (st["editing"], st["w"], drawn["w"], st["note"], st["error"]))
        lo, hi = bbox(v)
        cmd("w=10")
        yield 600
        lo2, hi2 = bbox(v)
        h.check(name + ": a new diameter keeps its middle", abs((hi2 - lo2)[0] - 10) < 0.02
                and numpy.allclose((lo + hi)[[0, 2]], (lo2 + hi2)[[0, 2]], atol=0.02) and abs(hi2[1] - hi[1]) < 0.02,
                (lo, hi, lo2, hi2))
        h.shot("notes_reopened")

    # ---------- notes must not outlive the shape they describe
    node.metadata["cura:caddy_part"] = "x"
    device.writeStarted.emit(device)
    h.check("broken notes are replaced by good ones", "hardpoints" in node.metadata["cura:caddy_part"])
    keep = node.metadata["cura:caddy_part"]
    Selection.clear()
    app.deleteAll()
    yield 1000
    for w in opened(os.environ["CC_HARNESS_MODEL"]):
        yield w
    other = h.nodes()[0]
    device.writeStarted.emit(device)
    h.check("a model Caddy never touched gets nothing", not [k for k in other.metadata if "caddy" in k])
    other.metadata["caddy_part"] = keep
    cs.adopt(other)
    h.check("notes of another shape are not believed", cs.part_of(other) is None and "caddy_part" not in other.metadata)
    for w in tool(other):
        yield w
    cmd("mode=resize"); cmd("stretch=false")
    cmd("sizeX=80")
    yield 700
    device.writeStarted.emit(device)
    text = other.metadata.get("cura:caddy_part", "")
    h.check("an edited STL gets the faces that can be found", '"from":"found"' in text and "Resized" in text, len(text))
    cmd("notes=false")
    device.writeStarted.emit(device)
    h.check("the tick turns it all off", not [k for k in other.metadata if "caddy" in k])
    cmd("notes=true")
