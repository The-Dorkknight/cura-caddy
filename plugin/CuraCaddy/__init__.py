# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
from . import vendor_loader

vendor_loader.setup()     # before anything imports manifold3d


def getMetaData():
    return {
        "tool": {
            "name": "Cura Caddy",
            "description": "CAD mode: resize one side, sketch, push/pull, chamfer and fillet",
            "icon": "tool_icon.svg",
            "tool_panel": "ToolButtonPanel.qml",
            "weight": 4,
        },
        "mesh_reader": [
            {"extension": "step", "description": "STEP CAD file"},
            {"extension": "stp", "description": "STEP CAD file"},
        ],
    }


def register(app):
    try:
        from . import CaddyExtension, CaddyTool, StepReader
        reader = StepReader.StepReader()
        tool = CaddyTool.CaddyTool()
        return {
            "tool": tool,
            "mesh_reader": reader,
            "extension": CaddyExtension.CaddyExtension("CuraCaddy", reader, tool),
        }
    except Exception as exc:        # Cura only says "could not be loaded": say why as well
        _explain(exc)
        raise


def _explain(exc):
    try:
        import html
        from UM.Application import Application
        from UM.Message import Message
        version = Application.getInstance().getVersion()
        Message("Cura Caddy can't start in Cura %s: %s. Please send this line to the author."
                % (html.escape(str(version), quote=False), html.escape("%s: %s" % (type(exc).__name__, exc), quote=False)),
                title="Cura Caddy", lifetime=0, message_type=Message.MessageType.ERROR).show()
    except Exception:
        pass
