# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Development-only extension that drives Cura Caddy inside a real Cura with real mouse events.

Inert unless CC_HARNESS_OUT is set. tests/smoke_cura.py runs it.
"""
import json
import os
import time
import traceback

import numpy

from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter

from UM.Extension import Extension
from UM.Logger import Logger
from UM.Math.Vector import Vector
from UM.Scene.Selection import Selection

from cura.CuraApplication import CuraApplication

NOMOD = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


class CaddyHarness(Extension):
    def __init__(self):
        super().__init__()
        self.out = os.environ.get("CC_HARNESS_OUT", "")
        self.target = None
        if not self.out:
            return
        self.app = CuraApplication.getInstance()
        self.res = {"checks": [], "ok": False, "log": []}
        self.app.engineCreatedSignal.connect(self._engine)
        self.app.initializationFinished.connect(self._ready)

    # ------------------------------------------------------------ plumbing
    def save(self):
        with open(os.path.join(self.out, "results.json"), "w") as fh:
            json.dump(self.res, fh, indent=1, default=str)

    def log(self, msg):
        Logger.log("i", "[CaddyHarness] %s", msg)
        self.res["log"].append(str(msg))
        self.save()

    def check(self, name, ok, detail=""):
        self.res["checks"].append([name, bool(ok), str(detail)])
        self.log("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))

    def _engine(self):
        prefs = self.app.getPreferences()
        prefs.setValue("general/accepted_user_agreement", True)
        prefs.setValue("info/send_engine_crash", False)
        prefs.setValue("info/send_slice_info", False)
        prefs.setValue("info/automatic_update_check", False)
        mm = self.app.getMachineManager()
        if mm.activeMachine is None:
            mm.addMachine("creality_ender3")

    def _ready(self):
        win = self.app.getMainWindow()
        win.setWidth(1400)
        win.setHeight(900)
        # the older checks draw from one fixed view; the "view" ones test the turning
        self.app.getPreferences().setValue("cura_caddy/turn", os.environ.get("CC_HARNESS_STEPS") == "view")
        import importlib
        name = os.environ.get("CC_HARNESS_STEPS", "steps")
        self.gen = importlib.import_module("." + name, __package__).run(self)
        QTimer.singleShot(4000, self._next)

    def _next(self):
        try:
            wait = next(self.gen)
        except StopIteration:
            self.res["ok"] = True
            self.finish()
            return
        except Exception:
            self.res["error"] = traceback.format_exc()
            self.log(self.res["error"])
            self.shot("error")
            self.finish()
            return
        QTimer.singleShot(int(wait or 700), self._next)

    def finish(self):
        self.save()
        QTimer.singleShot(500, lambda: os._exit(0))

    # ------------------------------------------------------------ Cura helpers
    def panel(self):
        """Cura Caddy's own window."""
        tool = self.app.getController().getTool("CuraCaddy")
        return tool._panel.window() if tool is not None else None

    def grab(self, name):
        """Both windows in one picture, as they lie on the screen."""
        main, img = self.app.getMainWindow(), self.app.getMainWindow().grabWindow()
        win = self.panel()
        if win is not None and win.isVisible():
            painter = QPainter(img)
            x, y = win.x() - main.x(), win.y() - main.y()
            painter.fillRect(x - 1, y - 23, win.width() + 2, win.height() + 24, QColor(70, 75, 90))
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(x + 10, y - 7, win.title())
            painter.drawImage(x, y, win.grabWindow())
            painter.end()
        img.save(os.path.join(self.out, name + ".png"))

    def shot(self, name):
        for m in list(self.app.getVisibleMessages()):
            m.hide()
        self.mouse(QEvent.Type.MouseMove, QPointF(1100, 250), Qt.MouseButton.NoButton)
        for _ in range(30):               # let messages and tooltips fade
            QCoreApplication.processEvents()
            time.sleep(0.02)
        self.grab(name)

    def shot_here(self, name, at):
        """Screenshot with the mouse left on a scene point."""
        for m in list(self.app.getVisibleMessages()):
            m.hide()
        self.mouse(QEvent.Type.MouseMove, self.pixel(at), Qt.MouseButton.NoButton)
        for _ in range(30):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        self.grab(name)

    def camera(self, pos=(170, 190, 230), at=(0, 8, 0)):
        cam = self.app.getController().getScene().getActiveCamera()
        self.app.getController().getTool("CameraTool").setOrigin(Vector(*at))
        cam.setPosition(Vector(*pos))
        cam.lookAt(Vector(*at))

    def pixel(self, point):
        """Window pixel of a 3D scene point."""
        cam = self.app.getController().getScene().getActiveCamera()
        p = numpy.array(cam.getProjectionMatrix().getData(), dtype=float)
        v = numpy.linalg.inv(numpy.array(cam.getWorldTransformation().getData(), dtype=float))
        c = p @ v @ numpy.array([point[0], point[1], point[2], 1.0])
        c /= c[3]
        return QPointF((c[0] + 1) / 2 * cam.getViewportWidth(), (1 - c[1]) / 2 * cam.getViewportHeight())

    def mouse(self, kind, p, buttons):
        win = self.target or self.app.getMainWindow()
        p = QPointF(p.toPoint())
        button = LEFT if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        QCoreApplication.sendEvent(win, QMouseEvent(kind, p, QPointF(win.mapToGlobal(p.toPoint())),
                                                    button, buttons, NOMOD))

    def press(self, p):
        over = list(self.app.getVisibleMessages())          # a pop-up over the part would catch the click
        for m in over:
            m.hide()
        for _ in range(40 if over else 0):                  # they fade
            QCoreApplication.processEvents()
            time.sleep(0.02)
        self.mouse(QEvent.Type.MouseMove, p, Qt.MouseButton.NoButton)
        self.mouse(QEvent.Type.MouseButtonPress, p, LEFT)

    def move(self, p):
        self.mouse(QEvent.Type.MouseMove, p, LEFT)

    def release(self, p):
        self.mouse(QEvent.Type.MouseButtonRelease, p, Qt.MouseButton.NoButton)

    def click3d(self, point):
        p = self.pixel(point)
        self.press(p)
        self.release(p)

    def drag3d(self, a, b):
        """Generator: a real press-move-release from scene point a to b."""
        pa, pb = self.pixel(a), self.pixel(b)
        self.press(pa)
        yield 300
        for t in (0.4, 0.7, 1.0):
            self.move(pa + (pb - pa) * t)
            yield 120
        self.release(pb)
        yield 700

    def key(self, key):
        win = self.app.getMainWindow()
        QCoreApplication.sendEvent(win, QKeyEvent(QEvent.Type.KeyPress, key, NOMOD))
        QCoreApplication.sendEvent(win, QKeyEvent(QEvent.Type.KeyRelease, key, NOMOD))

    def items(self, item=None):
        if item is None:
            for win in (self.app.getMainWindow(), self.panel()):
                if win is not None and win.isVisible():
                    yield from self.items(win.contentItem())
            return
        yield item
        for child in item.childItems():
            yield from self.items(child)

    def item(self, name):
        for it in self.items():
            if it.objectName() == name and it.isVisible():
                return it
        return None

    def clickItem(self, it):
        p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        self.target = it.window()
        try:
            self.press(p)
            self.release(p)
        finally:
            self.target = None

    def nodes(self):
        root = self.app.getController().getScene().getRoot()
        out = []

        def walk(n):
            for c in n.getChildren():
                if c.getMeshData() is not None and c.callDecoration("isSliceable"):
                    out.append(c)
                walk(c)
        walk(root)
        return out


def getMetaData():
    return {}


def register(app):
    return {"extension": CaddyHarness()}
