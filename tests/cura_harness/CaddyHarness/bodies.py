# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Bodies built on each other, then cut with a plane: no plastic may vanish. smoke_cura.py ... --steps bodies"""
from UM.Scene.Selection import Selection

from .steps import bbox, volume


def run(h):
    app, controller = h.app, h.app.getController()
    stack = app.getOperationStack()
    root = controller.getScene().getRoot()

    def wait_tool():
        controller.setActiveTool("CuraCaddy")
        h.tool = controller.getTool("CuraCaddy")

    def top():
        return [n for n in h.nodes() if n.getParent() is root]

    def cmd(*texts):
        for t in texts:
            h.tool.command(t)

    def draw(y, x0, x1, *settings):
        """A square on the level y, x0..x1 both ways, by mouse, then the settings, then Apply."""
        for w in h.drag3d((x0, y, x0), (x1, y, x1)):
            yield w
        cmd(*settings)
        yield 300
        st = h.tool.getState()
        cmd("apply=1")
        yield 900
        h.log("drew at %s: %s -> %s | %s" % (y, {k: st[k] for k in ("sketch", "onPart", "add", "w", "h", "x", "y", "depth", "fuse", "error")},
                                             [(n.getName(), round(volume(n)), bbox(n)[0].tolist(), bbox(n)[1].tolist()) for n in h.nodes()], h.tool.getState()["note"] + h.tool.getState()["error"]))

    def build(second, third=None):
        for n in top():
            root.removeChild(n)
        Selection.clear()
        yield 500
        wait_tool()
        cmd("mode=sketch", "shape=rect", "fuse=false")
        yield 700
        for w in draw(0, -20, 20, "w=40", "h=40", "x=0", "y=0", "depth=10"):
            yield w
        plate = top()[0]
        Selection.clear()
        Selection.add(plate)
        yield 600
        h.click3d((15, 10, 15))
        yield 700
        for w in draw(10, -6, 6, "op=join", "w=12", "h=12", "depth=12", "fuse=" + second):
            yield w
        if third:
            boss = [c for c in plate.getChildren() if c.getMeshData() is not None]
            Selection.clear()
            Selection.add(boss[0] if boss else plate)
            yield 600
            if boss:                                     # a click on its top, then draw there
                h.click3d((4, 22, 4))
                yield 700
            for w in draw(22, -3, 3, "op=" + third, "w=6", "h=6", "depth=5", "fuse=false"):
                yield w
        Selection.clear()
        Selection.add(plate)
        yield 400
        h.plate = plate

    h.camera((60, 170, 130), (0, 5, 0))
    yield 1000
    for name, second, third, total in (
            ("fused boss", "true", None, 16000 + 1728),
            ("live boss", "false", None, 16000 + 1728),
            ("boss on a live boss", "false", "join", 16000 + 1728 + 180),
            ("pocket in a live boss", "false", "cut", 16000 + 1728 - 180),
            ("boss on a fused boss", "true", "join", 16000 + 1728 + 180)):
        for level in (10, 9, 15):
            for w in build(second, third):
                yield w
            cmd("mode=plane", "axis=z", "pos=%s" % level, "keep=both", "lay=false")
            yield 700
            shown = h.tool._solidNow(h.plate)[1]
            view = shown.volume() if shown is not None else 0
            if level == 10:
                h.shot("bodies_" + name.replace(" ", "_"))
            cmd("apply=1")
            yield 1500
            got = [round(volume(n)) for n in h.nodes()]
            h.check("%s, cut at %d: all the plastic is still there" % (name, level),
                    len(got) == 2 and abs(sum(got) - total) < 12 and abs(view - total) < 12,
                    "%s = %d, view %d, expected %d %s" % (got, sum(got), view, total, h.tool.getState()["error"]))
            stack.undo()
            yield 700
            parts = [volume(n) for n in top()]
            h.check("%s, cut at %d: undo" % (name, level), len(parts) == 1, parts)
