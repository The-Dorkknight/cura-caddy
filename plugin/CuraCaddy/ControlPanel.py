# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Control panel window for a Cura plug-in: movable, resizable, stays open while you work. PANEL_VERSION 2.

Shared by Matthew's Cura plug-ins: copy ControlPanel.py and ControlPanel.qml unchanged and pass a list of
sections. Needs nothing beyond what Cura ships. Seen working in Cura 5.4, 5.13 and 5.14.

    panel = ControlPanel("MyPlugin", "myplugin/", sections, handlers={"go": self.go}, footer=[...],
                         version="My Plugin v1.0.0 (Built ...)")
    panel.show()                    # from the tool-bar icon and the Extensions menu
    panel.setStatus("Done in 2 s")  # GUI thread only

A section:  {"title": "Tubes", "note": "", "fields": [...], "actions": [{"id": "go", "text": "Go", "primary": True}]}
A field:    {"key": "size", "label": "Size", "type": "number", "default": 3.0, "unit": "mm", "min": 1, "max": 9, "tip": ""}
            type: number, int, check, choice (with "options": [["value", "Text"], ...])
            "when": ["other key", "value"] greys it out unless the other setting has that value
Checks are kept as "1" / "0", choices as their value, all under prefix + key in Cura's own preferences.
"""
import json
import math
import os

from PyQt6.QtCore import QEvent, QObject, QTimer, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QOpenGLContext

from UM.Application import Application
from UM.Logger import Logger
from UM.Message import Message

_MOUSE = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseMove, QEvent.Type.MouseButtonDblClick)


class ControlPanel(QObject):
    changed = pyqtSignal()

    def __init__(self, title, prefix, sections, handlers, footer=(), version="", headline=None, parent=None):
        super().__init__(parent)
        self._title, self._prefix, self._version = title, prefix, version
        self._sections, self._footer = list(sections), list(footer)
        self._handlers, self._headline = dict(handlers), headline
        self._fields = {f["key"]: f for s in self._sections for f in s.get("fields", ())}
        self._status, self._window, self._main, self._gl = "", None, None, None
        prefs = Application.getInstance().getPreferences()
        for key, f in self._fields.items():
            prefs.addPreference(prefix + key, f["default"])
        prefs.addPreference(prefix + "panel_place", "")

    # ------------------------------------------------------------------ what the window reads
    @pyqtProperty(str, constant=True)
    def title(self):
        return self._title

    @pyqtProperty(str, constant=True)
    def version(self):
        return self._version

    @pyqtProperty(str, constant=True)
    def layoutJson(self):
        return json.dumps({"sections": self._sections, "footer": self._footer})

    @pyqtProperty(str, notify=changed)
    def status(self):
        return self._status

    @pyqtProperty(str, notify=changed)
    def headline(self):
        try:
            return str(self._headline()) if self._headline else ""
        except Exception:
            Logger.logException("w", "%s: control panel headline failed", self._title)
            return ""

    @pyqtProperty(str, notify=changed)
    def valuesJson(self):
        return json.dumps({k: self.text(k) for k in self._fields})

    def text(self, key):
        f = self._fields[key]
        value = Application.getInstance().getPreferences().getValue(self._prefix + key)
        if f["type"] in ("number", "int"):
            try:
                return "%g" % float(value)
            except (TypeError, ValueError):
                return "%g" % f["default"]
        return str(value)

    # ------------------------------------------------------------------ what the window does
    @pyqtSlot(str, str)
    def setValue(self, key, text):
        """Checks the value and keeps it. Nonsense is ignored: the box goes back to the last good value."""
        f = self._fields.get(key)
        if f is None or text == self.text(key):
            return
        self._status = ""
        if f["type"] in ("number", "int"):
            try:
                value = float(text.strip().replace(",", "."))
            except ValueError:
                value = float("nan")
            if not math.isfinite(value):
                self.setStatus("%s: \"%s\" is not a number, so nothing changed." % (f["label"], text))
                return
            kept = min(max(value, f.get("min", value)), f.get("max", value))
            if kept != value:
                self._status = "%s: kept at %g %s." % (f["label"], kept, f.get("unit", ""))
            value = int(round(kept)) if f["type"] == "int" else kept
        elif f["type"] == "check":
            value = "1" if text == "1" else "0"
        else:
            if text not in [o[0] for o in f["options"]]:
                return
            value = text
        Application.getInstance().getPreferences().setValue(self._prefix + key, value)
        self.changed.emit()

    @pyqtSlot(str)
    def act(self, name):
        try:
            if name == "reset":
                prefs = Application.getInstance().getPreferences()
                for key, f in self._fields.items():
                    prefs.setValue(self._prefix + key, f["default"])
                self.setStatus("All settings are back to their defaults.")
            else:
                self._handlers[name]()
        except Exception as exc:
            Logger.logException("e", "%s: control panel button %s failed", self._title, name)
            self.setStatus("That failed: %s. Details are in cura.log." % (str(exc) or type(exc).__name__))
        self.changed.emit()

    def setStatus(self, text):
        self._status = text
        self.changed.emit()

    def refresh(self, *_args):
        if self._window is not None and self._window.isVisible():
            self.changed.emit()

    # ------------------------------------------------------------------ the window itself
    def window(self):
        return self._window

    def showSoon(self):
        """For a tool's activate event: opens once Cura has finished switching tools."""
        QTimer.singleShot(0, self.show)

    def show(self):
        try:
            app = Application.getInstance()
            if self._window is None:
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ControlPanel.qml")
                self._window = app.createQmlComponent(path, {"panel": self})
                if self._window is None:
                    raise RuntimeError("ControlPanel.qml did not load")
                if app.getMainWindow() is not None:
                    self._window.setTransientParent(app.getMainWindow())    # stays above Cura, never blocks it
                    self._shareGraphics(app.getMainWindow())
                self._place(app.getMainWindow())
            self.changed.emit()
            self._window.show()
            self._window.raise_()
            self._window.requestActivate()
        except Exception:
            Logger.logException("e", "%s: could not open the control panel", self._title)
            Message("The control panel could not be opened. The reason is in cura.log.", title=self._title,
                    lifetime=20).show()

    def _shareGraphics(self, main):
        """Cura finds what you clicked by reading a hidden picture from the graphics context in use at that moment.

        A second window leaves its own context in use after drawing itself, so Cura then reads that window's
        picture and the click misses the model (Cura 5.4 to 5.14). Hand the context back after each drawing, and
        again just before Cura gets any mouse event: the first drawing of a new window can take it once more
        after its last "drawn" signal (measured in 5.13: every click missed until the window was redrawn).
        """
        self._main = main
        main.afterRendering.connect(self._noteContext)
        self._window.frameSwapped.connect(self._giveBack)
        main.installEventFilter(self)
        main.update()

    def eventFilter(self, _target, event):
        if event.type() in _MOUSE and self._window is not None and self._window.isVisible():
            self._giveBack()
        return False

    def _noteContext(self):
        self._gl = QOpenGLContext.currentContext()

    def _giveBack(self):
        try:
            if self._gl is not None and self._main.isExposed():
                self._gl.makeCurrent(self._main)
        except Exception:
            self._gl = None

    def _place(self, main):
        """Where it was last time, if that is still on a screen; otherwise beside Cura's tool bar."""
        w = self._window
        try:
            x, y, wide, high = json.loads(Application.getInstance().getPreferences().getValue(self._prefix + "panel_place"))
        except (TypeError, ValueError):
            x, y, wide, high = None, None, w.width(), w.height()
        screens = [s.availableGeometry() for s in QGuiApplication.screens()]
        if x is None or not any(s.contains(int(x) + 60, int(y) + 10) for s in screens):
            x, y = (main.x() + 110, main.y() + 170) if main is not None else (110, 170)
        room = next((s for s in screens if s.contains(int(x) + 60, int(y) + 10)), screens[0] if screens else None)
        if room is not None:
            wide, high = min(wide, room.width() - 20), min(high, room.height() - 60)
            x = max(room.left(), min(x, room.right() - wide))
            y = max(room.top() + 30, min(y, room.bottom() - high))
        w.setGeometry(int(x), int(y), int(wide), int(high))

    @pyqtSlot()
    def remember(self):
        w = self._window
        if w is not None and w.isVisible():
            Application.getInstance().getPreferences().setValue(
                self._prefix + "panel_place", json.dumps([w.x(), w.y(), w.width(), w.height()]))
