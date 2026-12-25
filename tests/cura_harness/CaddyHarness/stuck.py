# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Getting out of the cut-open view, next to Staligtights, and Cura's factory reset. smoke_cura.py ... --steps stuck"""
import os
import shutil
import sys

from PyQt6.QtCore import Qt, QUrl

from UM.PluginRegistry import PluginRegistry
from UM.Scene.Iterator.DepthFirstIterator import DepthFirstIterator
from UM.Scene.Selection import Selection

from .steps import bbox


def run(h):
    app, controller = h.app, h.app.getController()
    root = controller.getScene().getRoot()

    def state():
        return h.tool.getState()

    def tool():
        controller.setActiveTool("CuraCaddy")
        h.tool = controller.getTool("CuraCaddy")

    def whole():
        return node.isVisible() and not h.tool._section.isShowing() and not h.tool._layers.isShowing() \
            and not [n for n in DepthFirstIterator(root) if n.getName() == "Cura Caddy section"]

    def esc():
        h.target = None
        h.key(Qt.Key.Key_Escape)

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

    tubes = []
    if os.environ.get("CC_HARNESS_WITH"):
        other = [e for e in app.getExtensions() if type(e).__name__ == "Staligtights"][0]
        prefs = app.getPreferences()
        for key, value in (("tube_diameter", 3), ("spacing", 6), ("keep_out", 1), ("min_length", 3), ("anchor", "0")):
            prefs.setValue("staligtights/" + key, value)
        other.showSettings()
        yield 800
        other.addTubes()
        for _ in range(60):
            yield 500
            if other._job is None:
                break
        tubes = other.tubeNodes()
        h.check("Staligtights added its tubes", bool(tubes), other.panel.status)
    Selection.clear()
    Selection.add(node)
    yield 500
    tool()
    yield 1000

    h.clickItem(h.item("caddyMode_plane"))
    yield 1000
    h.check("the cut-open view is on", state()["sectionOn"] and not node.isVisible())
    h.shot("stuck_view")
    lo, hi = bbox(node)
    at = (lo[0] + 60, 11, 13)
    if tubes:
        t_lo, t_hi = bbox(tubes[0])
        at = tuple((t_lo + t_hi) / 2)
    for spot in (at, (lo[0] + 60, 12, 13), (lo[0] + 20, 12, 13), (lo[0] + 40, 11.9, 5)):
        h.click3d(spot)
        yield 700
    h.check("clicks on the opened part never pick what is inside it", Selection.getSelectedObject(0) is node,
            [n.getName() for n in Selection.getAllSelectedObjects()])
    Selection.clear()
    Selection.add(node)
    yield 500
    h.tool.command("mode=plane")
    yield 500

    close = h.item("caddyCancel")
    h.check("Plane has its own button to close the view", close is not None and close.property("text") == "Close cut view",
            close and close.property("text"))
    if close is not None:
        h.clickItem(close)
        yield 800
    h.check("the button brings the whole part back", whole() and state()["mode"] != "plane", state()["mode"])
    h.shot("stuck_closed")

    h.tool.command("mode=plane")
    yield 700
    esc()
    yield 700
    h.check("Esc brings the whole part back", whole())

    h.tool.command("mode=plane")
    yield 500
    h.tool.command("mode=pushpull")
    yield 500
    h.check("the view stays for other modes", state()["sectionOn"])
    esc()
    yield 700
    h.check("and Esc closes it there too", whole(), state()["mode"])

    h.tool.command("mode=plane")
    yield 700
    h.panel().close()
    yield 1000
    h.check("closing the window with X brings the part back",
            whole() and state()["mode"] != "plane", state()["mode"])
    tool()
    yield 1000
    h.check("the icon opens it again", h.panel().isVisible() and h.tool._active)

    # as after a slice: no tool bar there, so the window is the only way out
    h.tool.command("mode=plane")
    controller.setActiveStage("PreviewStage")
    yield 1200
    h.panel().close()
    yield 1000
    h.check("closing it in Preview too", whole() and not state()["sectionOn"])
    controller.setActiveStage("PrepareStage")
    yield 1000

    # Cura's factory reset empties its folders while it is still running
    here = os.path.dirname(os.path.dirname(os.path.abspath(PluginRegistry.getInstance().getPluginPath("CuraCaddy"))))
    folder = os.path.join(here, "CuraCaddy")
    controller.setActiveTool("TranslateTool")
    yield 500
    shutil.move(folder, folder + "_away")
    extension = [e for e in app.getExtensions() if type(e).__name__ == "CaddyExtension"][0]
    crashes = []
    sys.excepthook = lambda kind, value, _tb: crashes.append("%s: %s" % (kind.__name__, value))   # Cura's crash report
    extension.openTool()
    yield 1000
    texts = " | ".join(m.getText() for m in app.getVisibleMessages())
    h.check("opening Caddy after Cura's reset doesn't crash it", not crashes, crashes)
    h.check("it says to restart Cura", "estart Cura" in texts, texts)
    crashes.clear()
    controller.setActiveTool("CuraCaddy")        # what the tool bar does
    yield 800
    h.check("nor does the tool-bar icon", not crashes, crashes)
    controller.setActiveTool("TranslateTool")
    shutil.move(folder + "_away", folder)
    yield 500
