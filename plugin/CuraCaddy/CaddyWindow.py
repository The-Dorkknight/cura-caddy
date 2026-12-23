# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Cura Caddy's control panel window: the shared ControlPanel window, showing CaddyPanel.qml.

What is on show depends on the mode, so it reads the tool's state instead of a fixed list of settings.
"""
import os

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot

from UM.Application import Application
from UM.Logger import Logger
from UM.Message import Message

from .ControlPanel import ControlPanel


class CaddyWindow(ControlPanel):
    stateChanged = pyqtSignal()          # PyQt refuses a base class signal in a subclass property

    def __init__(self, tool, version):
        super().__init__("Cura Caddy", "cura_caddy/", [], {}, version=version)
        self._tool = tool
        self.changed.connect(self.stateChanged)

    @pyqtProperty("QVariantMap", notify=stateChanged)
    def caddy(self):
        try:
            return self._tool.getState()
        except Exception:
            Logger.logException("w", "Cura Caddy: could not read the state for the panel")
            return {}

    @pyqtSlot(str)
    def send(self, text):
        try:
            self._tool.command(text)
        except Exception:
            Logger.logException("e", "Cura Caddy: panel command %s failed", text)

    def giveBack(self):
        if self._window is not None and self._window.isVisible():
            self._giveBack()

    def hide(self):
        if self._window is not None and self._window.isVisible():
            self.remember()
            self._window.hide()

    def show(self):
        try:
            app = Application.getInstance()
            if self._window is None:
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "CaddyWindow.qml")
                self._window = app.createQmlComponent(path, {"panel": self})
                if self._window is None:
                    raise RuntimeError("CaddyWindow.qml did not load")
                if app.getMainWindow() is not None:
                    self._window.setTransientParent(app.getMainWindow())
                    self._shareGraphics(app.getMainWindow())
                self._place(app.getMainWindow())
            self._window.show()
            self._window.raise_()
            self.changed.emit()
        except Exception:
            Logger.logException("e", "Cura Caddy: could not open the control panel")
            Message("The control panel could not be opened. The reason is in cura.log.", title="Cura Caddy",
                    lifetime=20).show()
