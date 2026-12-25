# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""A finished sketch stays put, is moved and sized by mouse, and takes Tab and E. smoke_cura.py ... --steps draw

The keys are real X11 key presses (XTest), so Cura's own shortcuts get their chance at them too.
"""
import ctypes
import ctypes.util

import numpy

from UM.Scene.Selection import Selection

from .steps import bbox, volume


class Keys:
    def __init__(self):
        self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.t = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XStringToKeysym.restype = ctypes.c_ulong
        self.d = ctypes.c_void_p(self.x.XOpenDisplay(None))

    def press(self, *names):
        for name in names:
            code = self.x.XKeysymToKeycode(self.d, ctypes.c_ulong(self.x.XStringToKeysym(name.encode())))
            for down in (1, 0):
                self.t.XTestFakeKeyEvent(self.d, code, down, 0)
        self.x.XFlush(self.d)


def run(h):
    app, controller = h.app, h.app.getController()
    root = controller.getScene().getRoot()
    keys = Keys()

    def st():
        return h.tool.getState()

    def cmd(*texts):
        for t in texts:
            h.tool.command(t)

    def top():
        return [n for n in h.nodes() if n.getParent() is root]

    def focus():
        item = h.panel().activeFocusItem()
        return item.objectName() if item is not None else None

    def main_focus():
        app.getMainWindow().requestActivate()

    h.camera((60, 170, 130), (0, 5, 0))
    controller.setActiveTool("CuraCaddy")
    h.tool = controller.getTool("CuraCaddy")
    cmd("mode=sketch", "shape=rect", "fuse=false")
    yield 1000
    for w in h.drag3d((-20, 0, -20), (20, 0, 20)):
        yield w
    cmd("depth=10")
    h.check("drew a body", st()["sketch"], st())
    for w in h.drag3d((30, 0, 30), (50, 0, 50)):
        yield w
    h.check("drawing beside a finished sketch starts nothing", (st()["w"], st()["x"]) == (40, 0) and "Apply" in st()["note"], (st()["w"], st()["x"], st()["note"]))
    for w in h.drag3d((20, 0, 0), (25, 0, 0)):
        yield w
    h.check("dragging a side sizes it; the other side stays", (st()["w"], st()["h"], st()["x"]) == (45, 40, 2.5), (st()["w"], st()["h"], st()["x"], st()["y"]))
    for w in h.drag3d((25, 0, 20), (20, 0, 25)):
        yield w
    h.check("dragging a corner sizes both ways", (st()["w"], st()["h"]) == (40, 45), (st()["w"], st()["h"], st()["x"], st()["y"]))
    for w in h.drag3d((0, 0, 0), (0, 0, -10)):
        yield w
    h.check("dragging the middle moves it", (st()["w"], st()["h"]) == (40, 45) and abs(st()["y"] - 7.5) < 0.6, (st()["w"], st()["h"], st()["x"], st()["y"]))
    cmd("w=40", "h=40", "x=0", "y=0", "apply=1")
    yield 900
    body = top()[0]
    h.check("body made", len(top()) == 1 and abs(volume(body) - 16000) < 5, volume(body))

    # a finished body: move and size its sketch, or click a face to draw on it
    Selection.clear()
    Selection.add(body)
    yield 700
    h.check("a selected body can be edited", st()["editing"] and st()["w"] == 40, st())
    for w in h.drag3d((20, 0, 5), (24, 0, 5)):
        yield w
    h.check("dragging its edge sizes the body", bbox(body)[1][0] - bbox(body)[0][0] == 44, bbox(body))
    app.getOperationStack().undo()
    yield 700
    for w in h.drag3d((21, 0, 21), (24, 0, 24)):       # taken just outside the part
        yield w
    h.check("so does dragging its corner from just outside", Selection.getSelectedObject(0) is body and bbox(body)[1][0] == 24, bbox(body))
    app.getOperationStack().undo()
    yield 700
    h.click3d((-60, 0, 20))
    yield 700
    h.check("a click well beside it still deselects", not Selection.hasSelection())
    Selection.add(body)
    yield 700
    h.click3d((3, 10, 3))
    yield 900
    h.check("a click on its top starts a sketch on that face", st()["onPart"] and not st()["editing"] and not st()["sketch"]
            and abs(h.tool._sk["frame"].o[1] - 10) < 0.01, st())
    h.check("and leaves the body alone", len(top()) == 1 and abs(volume(body) - 16000) < 5)
    for w in h.drag3d((-6, 10, -6), (6, 10, 6)):
        yield w
    h.check("draws on it", st()["sketch"] and st()["w"] == 12, st())
    cmd("op=join")
    h.shot("draw_finished")

    # keys, pressed in Cura's own window
    main_focus()
    yield 600
    keys.press("Tab")
    yield 500
    seen = [focus()]
    h.check("Tab goes to the first number", seen[0] == "caddy_w", seen)
    for _ in range(8):
        keys.press("Tab")
        yield 250
        seen.append(focus())
    ring = seen[1:]
    h.check("Tab goes round all the numbers and nothing else", len(set(seen)) >= 7 and "caddy_depth" in seen and None not in seen
            and all(s.startswith("caddy_") for s in seen) and seen.count("caddy_w") == 2 and ring[-1] != "caddy_depth", seen)
    keys.press("Tab")
    yield 200
    for _ in range(12):
        if focus() == "caddy_h":
            break
        keys.press("Tab")
        yield 200
    keys.press("1", "4", "Tab")
    yield 600
    h.check("a typed number is used when Tab moves on", st()["h"] == 14, st()["h"])
    main_focus()
    yield 600
    tools = controller.getActiveTool()
    keys.press("e")
    yield 900
    h.check("E goes to the depth, and not to Cura's support blocker", focus() == "caddy_depth" and controller.getActiveTool() is tools
            and not st()["flat"], (focus(), controller.getActiveTool().getPluginId()))
    h.shot("draw_extrude")
    keys.press("7", "Return")
    yield 1500
    kids = [c for c in body.getChildren() if c.getMeshData() is not None]
    h.check("a depth and Enter make the extrusion", len(kids) == 1 and abs(bbox(kids[0])[1][1] - 17) < 0.01, [bbox(k) for k in kids])

    # E in a number box, and E when there is no sketch belongs to Cura
    Selection.clear()
    Selection.add(body)
    yield 700
    h.check("the platform keeps its height when it is selected again", abs(volume(body) - 16000) < 5 and st()["depth"] == 10, (volume(body), st()["depth"]))
    main_focus()
    yield 500
    h.check("leaving a number box changes nothing", abs(volume(body) - 16000) < 5, volume(body))
    cmd("mode=resize")
    yield 300
    keys.press("e")
    yield 700
    h.check("without a sketch E is Cura's own again", controller.getActiveTool() is not tools, controller.getActiveTool().getPluginId())

    # on a live volume, fused: both go into the part
    controller.setActiveTool("CuraCaddy")
    cmd("mode=sketch")
    Selection.clear()
    Selection.add(kids[0])
    yield 700
    h.click3d((3, 17, 3))
    yield 800
    h.check("a click on a live volume's top starts a sketch there", not st()["editing"] and h.tool._sk is not None and h.tool._sk["on"] is kids[0], st())
    for w in h.drag3d((-3, 17, -3), (3, 17, 3)):
        yield w
    cmd("op=cut", "w=6", "h=6", "depth=4", "fuse=true")
    h.log("before: %s" % st())
    cmd("apply=1")
    yield 1500
    h.log("after: %s %s" % (st(), [(n.getName(), bbox(n)) for n in h.nodes()]))
    want = 16000 + 12 * 14 * 7 - 6 * 6 * 4
    h.check("a fused pocket in it takes the volume along", len(h.nodes()) == 1 and abs(volume(body) - want) < 5,
            "%d %.0f want %d %s" % (len(h.nodes()), volume(body), want, st()["error"]))
    app.getOperationStack().undo()
    yield 700
    h.check("undo", len(h.nodes()) == 2 and abs(volume(body) - 16000) < 5, len(h.nodes()))
    h.check("numbers are finite", numpy.isfinite(volume(body)))
