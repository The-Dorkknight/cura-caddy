# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Extensions > Cura Caddy: opens the tool even with nothing loaded, and STEP settings."""
import numpy

from UM.Extension import Extension
from UM.Message import Message
from UM.Operations.AddSceneNodeOperation import AddSceneNodeOperation
from UM.Scene.Selection import Selection

from cura.CuraApplication import CuraApplication

from . import CaddyScene as cs
from . import geom
from .CaddyTool import here
from .StepReader import QUALITY_PREF


class CaddyExtension(Extension):
    def __init__(self, plugin_id, reader, tool) -> None:
        super().__init__()
        self._id = plugin_id
        self._reader = reader
        self._tool = tool
        self.setMenuName("Cura Caddy")
        self.addMenuItem("Control panel", self.openTool)
        self.addMenuItem("New 20 mm block", self.newBlock)
        self.addMenuItem("Get STEP file support", reader.offerDownload)
        self.addMenuItem("STEP detail: normal", lambda: self._quality("normal"))
        self.addMenuItem("STEP detail: fine", lambda: self._quality("fine"))

    def newBlock(self) -> None:
        """A starting body: Cura only shows tool panels once there is something on the plate."""
        if not here():
            self._tool.sayRestart()
            return
        app = CuraApplication.getInstance()
        v = numpy.array([(x, y, z) for x in (-10, 10) for y in (0, 10) for z in (-10, 10)], dtype=numpy.float64)
        f = numpy.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])
        if geom.signed_volume(v - v.mean(0), f) < 0:
            f = f[:, ::-1]
        node = cs.new_volume("Caddy block", v, f, None, False, {})
        AddSceneNodeOperation(node, app.getController().getScene().getRoot()).push()
        app.getController().getScene().sceneChanged.emit(node)
        Selection.clear()
        Selection.add(node)
        self.openTool()

    def openTool(self) -> None:
        if not here():
            self._tool.sayRestart()
            return
        app = CuraApplication.getInstance()
        if not any(True for _ in cs.mesh_nodes()):
            self.newBlock()
            Message("The plate was empty, so here is a 20 x 20 x 10 mm block to start from.",
                    title="Cura Caddy", lifetime=10).show()
            return
        app.getController().setActiveStage("PrepareStage")
        app.getController().setActiveTool(self._id)
        self._tool.openPanel()

    def _quality(self, value) -> None:
        CuraApplication.getInstance().getPreferences().setValue(QUALITY_PREF, value)
