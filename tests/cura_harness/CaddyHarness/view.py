# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Turning to face the sketch, and the control panel window. Run with: smoke_cura.py ... --steps view"""
import os

import numpy

from PyQt6.QtCore import QPointF, QUrl

from UM.Math.Vector import Vector
from UM.Scene.Selection import Selection

from .steps import bbox


def run(h):
    app, controller = h.app, h.app.getController()
    cam = controller.getScene().getActiveCamera()
    top = 12.0

    def state():
        return h.tool.getState()

    def cmd(text):
        h.tool.command(text)

    def eye():
        p = cam.getWorldPosition()
        return numpy.array([p.x, p.y, p.z])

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
    yield 1200

    # ---------------------------------------------------------------- the window
    win = h.panel()
    h.check("the tool opens its window", win is not None and win.isVisible() and h.item("caddyMode_sketch") is not None)
    win.setGeometry(120, 260, 420, 560)
    yield 900
    wide = h.item("caddyMode_plane")
    wide = wide.mapToScene(QPointF(wide.width(), 0)).x()
    h.check("wider window, wider panel", wide > 360, wide)
    win.close()
    yield 500
    h.check("closing it leaves the tool on", not win.isVisible() and controller.getActiveTool() is h.tool)
    button = h.item("openPanel")
    h.check("the tool-bar panel offers to open it again", button is not None)
    h.clickItem(button)
    yield 700
    h.check("it comes back in the same place and size", win.isVisible() and (win.x(), win.y(), win.width(), win.height()) == (120, 260, 420, 560),
            (win.x(), win.y(), win.width(), win.height()))
    hits = 0
    for i in range(20):
        Selection.clear()
        h.tool.propertyChanged.emit()
        yield 60
        h.click3d((-30 + 3 * i, top, 14))
        yield 60
        hits += Selection.isSelected(node)
    h.check("20 clicks on the model find it with the window open", hits == 20, hits)
    Selection.clear()
    Selection.add(node)
    yield 500

    # ---------------------------------------------------------------- turning to the face
    h.clickItem(h.item("caddyMode_sketch"))
    yield 500
    before = eye()
    h.click3d((5, top, 10))
    yield 900
    st = state()
    n = numpy.array([0, 1, 0])
    h.check("clicking a face turns to look straight at it", h.tool._handle.faceOn(n) and st["flat"] and st["sketchFace"]
            and not st["sketch"], st["hint"])
    left, right = h.pixel((-35, top, 4)), h.pixel((35, top, 4))
    front, back = h.pixel((0, top, 22.5)), h.pixel((0, top, -14.5))
    h.check("the right way up: left is left, back is up", left.x() < right.x() - 100 and front.y() > back.y() + 50
            and abs(left.y() - right.y()) < 2, "%s %s %s %s" % (left, right, front, back))
    h.check("whole face in sight, beside the panel", left.x() > win.x() - app.getMainWindow().x() + win.width() and right.x() < cam.getViewportWidth() and back.y() > 0, left)
    for wait in h.drag3d((-10, top, 12.5), (12, top, 0.5)):
        yield wait
    st = state()
    h.check("drawn flat", st["sketch"] and near((st["w"], st["h"]), (22, 12)), "%s x %s" % (st["w"], st["h"]))
    h.check("no box and no arrow in the way", not h.tool._handle._arrows and len(h.tool._handle._fills) == 2)
    h.check("size and distances are written on it", sorted(l[1] for l in h.tool._handle._labels) ==
            sorted(["22", "12"] + [("%g" % min(st["dimLo" + a], st["dimHi" + a])) for a in "XY"]),
            [l[1] for l in h.tool._handle._labels])
    h.shot("view_flat_sketch")
    h.clickItem(h.item("caddyView"))
    yield 900
    h.check("3D view goes back, and shows the depth", near(eye(), before, 0.5) and len(h.tool._handle._arrows) == 1, eye())
    h.shot("view_3d_sketch")
    h.clickItem(h.item("caddyView"))
    yield 900
    h.check("and straight on again", state()["flat"] and not h.tool._handle._arrows)
    cmd("depth=4")
    h.clickItem(h.item("caddyApply"))
    yield 1500
    vol = [k for k in h.nodes() if k.getParent() is node]
    h.check("Apply makes the volume and turns back", len(vol) == 1 and near(eye(), before, 0.5)
            and near(bbox(vol[0])[1] - bbox(vol[0])[0], (22, 4, 12), 0.05), eye())

    # turned by hand in between: stay where the user is
    h.click3d((30, top, -8))
    yield 900
    for wait in h.drag3d((22, top, -4), (30, top, -11)):
        yield wait
    controller.getTool("CameraTool").setOrigin(Vector(0, 8, 0))
    cam.setPosition(Vector(-150, 180, 220))
    cam.lookAt(Vector(0, 8, 0))
    app.getMainWindow().requestUpdate() if hasattr(app.getMainWindow(), "requestUpdate") else None
    controller.getScene().sceneChanged.emit(node)
    yield 900
    h.check("orbiting away brings the depth back by itself", len(h.tool._handle._arrows) == 1 and not state()["flat"])
    cmd("cancel=1")
    yield 700
    h.check("a view you turned yourself is left alone", near(eye(), (-150, 180, 220), 0.5), eye())

    # ---------------------------------------------------------------- upright face, orthographic, underside
    h.camera()
    yield 500
    h.click3d((0, 5, 22.5))
    yield 900
    low, high = h.pixel((0, 0, 22.5)), h.pixel((0, 12, 22.5))
    h.check("front face: looked at from the front, up is up", h.tool._handle.faceOn(numpy.array([0, 0, 1.0])) and high.y() < low.y() - 20)
    controller.setActiveTool("TranslateTool")
    yield 900
    h.check("leaving the tool turns back and closes the window", near(eye(), (170, 190, 230), 0.5) and not win.isVisible(), eye())
    controller.setActiveTool("CuraCaddy")
    yield 900
    h.check("and coming back opens it", win.isVisible())
    cam.setPerspective(False)
    cmd("mode=sketch")
    yield 600
    zoom = cam.getZoomFactor()
    h.click3d((-28, top, 14))      # off the volume made above: a click on that selects it
    yield 900
    left, right = h.pixel((-35, top, 4)), h.pixel((35, top, 4))
    h.check("works in orthographic view too", h.tool._turn is None and state()["flat"] and 120 < right.x() - left.x() < cam.getViewportWidth(), right.x() - left.x())
    cmd("cancel=1")
    yield 900
    h.check("orthographic zoom put back", abs(cam.getZoomFactor() - zoom) < 1e-3 and near(eye(), (170, 190, 230), 0.5))
    cam.setPerspective(True)
    h.camera((120, -150, 170))
    yield 600
    h.click3d((5, 0, 5))
    yield 900
    left, right = h.pixel((-35, 0, 4)), h.pixel((35, 0, 4))
    h.check("the underside, seen from below", h.tool._handle.faceOn(numpy.array([0, -1.0, 0])) and abs(left.y() - right.y()) < 2,
            "%s %s" % (left, right))
    cmd("cancel=1")
    yield 700

    # ---------------------------------------------------------------- turning switched off
    h.camera()
    h.clickItem(h.item("caddyTurn"))
    yield 400
    h.check("the tick switches turning off", not state()["turn"])
    for wait in h.drag3d((-10, top, 12), (12, top, 0)):
        yield wait
    h.check("then one drag draws, as before, without turning", state()["sketch"] and near(eye(), (170, 190, 230), 0.5))
    cmd("cancel=1")
    yield 300
