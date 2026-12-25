# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The Cura Caddy tool: Resize, Sketch, Push/Pull and Edge, all in world millimetres.

Cura's scene is Y-up. The panel speaks like Cura does: X left-right, Y front-back, Z up.
"""
import copy
import html
import json
import os
import time

import numpy

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication

from UM.Event import Event, KeyEvent, MouseEvent
from UM.Job import Job
from UM.Logger import Logger
from UM.Math.Matrix import Matrix
from UM.Math.Vector import Vector
from UM.Message import Message
from UM.Operations.AddSceneNodeOperation import AddSceneNodeOperation
from UM.Operations.GroupedOperation import GroupedOperation
from UM.Operations.RemoveSceneNodeOperation import RemoveSceneNodeOperation
from UM.OutputDevice import OutputDeviceError
from UM.Scene.Iterator.DepthFirstIterator import DepthFirstIterator
from UM.Scene.Selection import Selection
from UM.Tool import Tool

from cura.CuraApplication import CuraApplication

from . import CaddyScene as cs
from . import cadnotes, geom, sharing, vendor_loader
from .CaddyHandle import CaddyHandle
from .CaddyWindow import CaddyWindow
from .SectionView import LayerSection, SectionView

HOVER_MAX = 150000       # triangles: above this, snapping shows once the button is down
HEAVY = 300000            # triangles: above this, work in a background job
LINES = 500000            # sliced lines: above this, the Preview section follows when you let go
LIVE = 60000              # above this, a dragged wall moves when you let go; the size still shows
AXES = (("x", 0, 1), ("y", 2, -1), ("z", 1, 1))   # panel axis, scene axis, direction
UP = numpy.array([0.0, 1.0, 0.0])
TURN_PREF = "cura_caddy/turn"
NOTES_PREF = "cura_caddy/notes"
GHOST_PREF = "cura_caddy/ghosts"
MIME_3MF = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"


def _fmt(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


def _np(vector):
    return numpy.array([vector.x, vector.y, vector.z], dtype=numpy.float64)


def _version():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugin.json"), encoding="utf-8") as fh:
            return json.load(fh)["version"]
    except Exception:
        return "?"


def here():
    """Whether our own files are still on the disk."""
    return os.path.isfile(os.path.abspath(__file__))


class CaddyTool(Tool):
    def __init__(self) -> None:
        super().__init__()
        self._app = CuraApplication.getInstance()
        self._handle = CaddyHandle()
        self._widgets = [int(w) for w in CaddyHandle.ExtraWidgets]
        self._mode = "resize"
        self._drag = None
        self._press_at = None
        self._sk = None
        self._pp = None
        self._edge = None
        self._new_body = False
        self._error = ""
        self._note = ""
        self._busy = False
        self._active = False
        self._own = False
        self._tool_hint = ""
        self._cache = {}
        self._opts = {"stretch": False, "proportional": False, "anchor": {"x": 0, "y": 0, "z": 0},
                      "shape": "rect", "r": 0.0, "depth": 5.0, "through": False, "fuse": False,
                      "kind": "chamfer", "size": 1.0, "whole": False}
        self._section = SectionView()
        self._layers = LayerSection()
        self._plane = None        # {"node", "axis", "base", "normal", "sign", "pos", "span", "a", "b", "flip"}
        self._solid = None        # (key, topo, Manifold or None): the part with its live volumes
        self._shown = None        # what the section view was last built from
        self._opts.update({"section": False, "keep": "both", "lay": False, "snap": True, "toCentre": None})
        self._mark = None         # {"kind", "uv", "text", "lines"}: what the mouse has snapped to
        self._hover = None        # the face under the mouse before anything is drawn, like _sk
        self._pick_ref = False    # the next click chooses an edge or hole to measure from
        self._last_move = 0.0
        self._pending_move = None
        self._move_timer = QTimer()
        self._move_timer.setSingleShot(True)
        self._move_timer.setInterval(50)
        self._move_timer.timeout.connect(self._flushMove)
        self._pending_hover = None
        self._hover_timer = QTimer()
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(60)
        self._hover_timer.timeout.connect(self._flushHover)
        self._view = None         # {"from": view to go back to, "n": what we turned to face}
        self._turn = None         # a turn of the camera that is under way
        self._turn_timer = QTimer()
        self._turn_timer.setInterval(15)
        self._turn_timer.timeout.connect(self._stepTurn)
        self._clips = {}
        self._app.getPreferences().addPreference(TURN_PREF, True)
        self._app.getPreferences().addPreference(NOTES_PREF, True)
        self._app.getPreferences().addPreference(GHOST_PREF, True)
        self._lined = None        # what else a new sketch can line up with, for the part being drawn on
        self._app.initializationFinished.connect(self._watchSaving)
        self._handle.onTurned = lambda: QTimer.singleShot(0, self._onTurned)
        self._panel = CaddyWindow(self, "Cura Caddy v%s-wip" % _version())
        self.propertyChanged.connect(self._panel.refresh)
        self.setExposedProperties("State", "ToolHint")
        if vendor_loader.problem() is None:
            import manifold3d
            geom.set_manifold(manifold3d)

    # ================================================================ CAD notes in 3MF files
    def _watchSaving(self):
        """All the time, not only while the tool is in use: a save must never lose the notes."""
        self._app.getOutputDeviceManager().writeStarted.connect(self._onSave)

    def _models(self):
        for node in DepthFirstIterator(self._controller.getScene().getRoot()):
            if node.getMeshData() is not None and node.callDecoration("isSliceable"):
                yield node

    def _onSave(self, *args):
        keep = str(self._app.getPreferences().getValue(NOTES_PREF)) == "True"
        for node in list(self._models()):
            try:
                cs.write_notes(node, _version(), keep)
            except Exception:               # never in the way of saving the model
                Logger.logException("w", "Cura Caddy: could not write the CAD notes of a model")

    def _adopt(self):
        for node in list(self._models()):
            try:
                cs.adopt(node)
            except Exception:
                Logger.logException("w", "Cura Caddy: could not read the CAD notes of a model")

    def export3mf(self):
        """One clean solid per part, with the cuts made real, for any slicer. The notes let Caddy take it apart again."""
        node = self._selected()
        if node is None:
            self._fail("Click a model first.")
            return
        parent = node.getParent()
        while parent is not None and parent.getParent() is not None and (
                parent.getMeshData() is not None or parent.callDecoration("isGroup")):
            node, parent = parent, parent.getParent()
        name = os.path.splitext(node.getName() or "part")[0]
        parts = [n for n in ([node] + list(node.getAllChildren())) if cs.printable(n)
                 and (n is node or n.getParent().getMeshData() is None)]
        keep = str(self._app.getPreferences().getValue(NOTES_PREF)) == "True"
        try:
            jobs = [self._shared(n, keep) for n in parts]
        except geom.NotSolid:
            self._fail("%s, so its cuts can't be made real for other slicers. Save it as a Cura project instead."
                       % self._whyLive())
            return
        if not jobs:
            self._fail("Nothing here can be exported.")
            return
        stack = self._app.getGlobalContainerStack()
        plate = [0.0, 0.0] if stack is None or stack.getProperty("machine_center_is_zero", "value") else \
            [float(stack.getProperty(k, "value")) / 2 for k in ("machine_width", "machine_depth")]
        writer = sharing.SharedWriter(jobs, plate, name, "Cura Caddy " + _version())
        device = self._app.getOutputDeviceManager().getOutputDevice("local_file")
        try:
            device.requestWrite([node], name, [MIME_3MF], sharing.Handler(writer), preferred_mimetypes=MIME_3MF)
        except OutputDeviceError.UserCanceledError:
            pass
        except OutputDeviceError.WriteRequestFailedError as exc:
            self._fail("Could not save it: %s" % exc)

    def _shared(self, node, keep):
        """Everything about a part that the export needs, taken now; the work is done while saving."""
        part = cs.part_of(node) or cs.Part(None, (), "")
        volumes = cs.live_volumes(node)
        v, f = cs.world_mesh(node)
        m = cs.matrix_of(node)
        job = {"name": node.getName() or "Part", "V": v, "F": f, "volumes": [], "keep": keep, "source": part.source,
               "cad": cadnotes.moved(part.cad, m), "log": [cadnotes.moved_entry(e, m) for e in part.log], "settings": {}}
        if part.live is not None and not volumes:       # exported before and not changed since
            try:
                base, volumes_then, log = self._livePieces(node, part)
                job.update({"V": base[0], "F": base[1], "log": log, "volumes": volumes_then, "cad":
                            cadnotes.carried(job["cad"], v, f, *base) if part.cad is not None else None})
            except (KeyError, TypeError, ValueError):
                pass
        if volumes:
            self._topo(node).manifold()                 # NotSolid if the cuts can't be made real
            for k in volumes:
                kv, kf = cs.world_mesh(k)
                job["volumes"].append({"name": k.getName(), "cut": cs.is_cut(k), "V": kv, "F": kf, "entry": self._fuseEntry(k)})
        stack = node.callDecoration("getStack")
        if stack is not None:
            for key in sorted(stack.getTop().getAllKeys()):
                job["settings"]["cura:" + key] = str(stack.getProperty(key, "value"))
        return job

    @staticmethod
    def _livePieces(node, part):
        """((V, F) of the part, its volumes, the edits before them), in the scene, from what an export kept."""
        d = part.live
        m = cs.matrix_of(node)
        off = numpy.identity(4)
        off[:3, 3] = d["off"]
        m = m @ off
        if numpy.linalg.det(m[:3, :3]) < 0:
            raise ValueError("mirrored")

        def mesh(e):
            v, f = cadnotes.unpack_mesh(e)
            return cs.apply(m, v), f
        volumes = []
        turn = m[:3, :3]
        rigid = numpy.allclose(turn.T @ turn, numpy.identity(3), atol=1e-4)
        for e in d["volumes"][:200]:
            v, f = mesh(e)
            entry = dict(e["entry"]) if isinstance(e.get("entry"), dict) and cs._entry_ok(e["entry"]) else {}
            entry = cadnotes.moved_entry(entry, m) if rigid else {k: x for k, x in entry.items() if k != "frame"}
            volumes.append({"name": str(e["name"]), "cut": bool(e["cut"]), "V": v, "F": f, "entry": entry})
        own = cs.matrix_of(node)
        log = [cadnotes.moved_entry(e, own) for e in part.log[:max(0, len(part.log) - len(volumes))]]
        return mesh(d), volumes, log

    def revive(self):
        """Undo what an export did: the cuts are live volumes again."""
        node = self._part()
        part = cs.part_of(node) if node is not None else None
        if part is None or part.live is None:
            return
        try:
            (v, f), volumes, log = self._livePieces(node, part)
        except Exception:
            Logger.logException("w", "Cura Caddy: could not take an exported part apart")
            self._fail("Those sketches can't be brought back.")
            return
        m = cs.matrix_of(node)
        old = cs.NodeState.of(node)
        vl, fl = cs.to_local(m, v, f)
        c = (vl.min(axis=0) + vl.max(axis=0)) / 2
        off = numpy.identity(4)
        off[:3, 3] = -c
        cad = cadnotes.carried(part.cad, *cs.local_mesh(old.mesh), vl, fl) if part.cad is not None else None
        back = off @ numpy.linalg.inv(m)
        state = cs.NodeState(cs.mesh_data_from_local(vl - c, fl, old.mesh.getFileName()),
                             old.transform @ numpy.linalg.inv(off), old.params,
                             cs.Part(cadnotes.moved(cad, off), tuple(cadnotes.moved_entry(e, back) for e in log), part.source))
        cs.set_state(node, state)                       # volumes are placed against the part as it will be
        ops = [cs.SetMeshOperation(node, old, state)]
        for e in volumes:
            params = {k: e["entry"][k] for k in ("frame", "shape", "r", "depth", "through", "op", "base", "w", "h", "x", "y")
                      if k in e["entry"]}
            if "frame" not in params or len(params) < 11:
                params = {}
            kid = cs.new_volume(e["name"], e["V"], e["F"], node, e["cut"], params)
            if params:
                params["matrix"] = (cs.matrix_of(node) @ numpy.array(kid.getLocalTransformation().getData())).tolist()
            ops.append(AddSceneNodeOperation(kid, node))
        cs.set_state(node, old)
        self._push(ops)
        self._note = "%d sketch%s can be edited again. Select a volume to edit it." % (len(volumes), "" if len(volumes) == 1 else "es")
        self._changed()

    @staticmethod
    def _notesText(part):
        if part is None:
            return ""
        out = []
        if part.cad is not None and part.cad.faces:
            out.append("%d CAD faces%s" % (len(part.cad.faces), " from " + part.source if part.source else ""))
        if part.log:
            out.append("%d edit%s" % (len(part.log), "" if len(part.log) == 1 else "s"))
        return ", ".join(out)

    # ================================================================ state for the panel
    def openPanel(self):
        if here():
            self._panel.show()
        else:
            self.sayRestart()

    def sayRestart(self):
        self._message("Cura has emptied its plug-in folder (a reset does that), so Cura Caddy can't open. "
                      "Restart Cura, then install Cura Caddy again if it is no longer there.")

    def getToolHint(self):
        return self._tool_hint

    def getState(self):
        node = self._selected()
        st = {"mode": self._mode, "error": self._error, "note": self._note, "busy": self._busy,
              "noSolid": vendor_loader.problem() or "", "newBody": self._new_body,
              "hasNode": node is not None and node.getMeshData() is not None,
              "isVolume": node is not None and node.callDecoration("getCaddyParams") is not None,
              "name": node.getName() if node is not None else "", "volumes": 0}
        part = self._part()
        if part is not None:
            st["volumes"] = len(cs.live_volumes(part))
        st.update({k: self._opts[k] for k in ("stretch", "proportional", "shape", "r", "depth", "through",
                                              "fuse", "kind", "size", "whole")})
        st["anchorX"], st["anchorY"], st["anchorZ"] = (self._opts["anchor"][a] for a in "xyz")
        size = {"x": 0.0, "y": 0.0, "z": 0.0}
        if st["hasNode"]:
            lo, hi = self._bounds(node)
            size = {a: round(float(hi[i] - lo[i]), 2) for a, i, _d in AXES}
        st["sizeX"], st["sizeY"], st["sizeZ"] = size["x"], size["y"], size["z"]
        sk = self._sk
        st["sketch"] = sk is not None and sk["valid"]
        st["sketchFace"] = sk is not None
        st["editing"] = sk is not None and sk["editing"] is not None
        st["points"] = len(sk["points"]) if sk is not None else 0
        st["onPart"] = sk is not None and sk["part"] is not None
        st["add"] = bool(sk and sk["op"] == "join")
        for k in ("w", "h", "x", "y"):
            st[k] = round(float(sk[k]), 2) if sk else 0.0
        st["snap"], st["toCentre"], st["pickRef"] = self._opts["snap"], self._toCentre(), self._pick_ref
        dims = self._dims(sk) if sk else None
        st["dims"] = dims is not None
        st["names"] = geom.side_names(sk["frame"]) if dims else ["", "", "", ""]
        st.update({"dim" + k: round(float(v[0]), 2) for k, v in (dims or {}).items()})
        st["ref"] = sk["ref"]["kind"] if sk and sk["ref"] else ""
        if sk:
            st.update({k: round(float(v), 2) for k, v in self._refValues(sk).items()})
        pp = self._pp
        st["pick"] = pp is not None
        st["pickLabel"] = pp["region"].label if pp else ""
        st["cylinder"] = bool(pp and pp["region"].kind == "cylinder")
        st["dist"] = round(float(pp["dist"]), 2) if pp else 0.0
        st["diameter"] = round(2 * (pp["region"].radius + pp["dist"]), 2) if st["cylinder"] else 0.0
        ed = self._edge
        st["edge"] = ed is not None and ed["chain"] is not None
        st["edgeLabel"] = ed["chain"].label if st["edge"] else ""
        pl = self._plane
        st["plane"] = pl is not None
        st["preview"] = self._inPreview()
        st["axis"] = pl["axis"] if pl else ""
        st["pos"] = round(float(pl["pos"]), 2) if pl else 0.0
        st["tiltA"], st["tiltB"] = (pl["a"], pl["b"]) if pl else (0.0, 0.0)
        st["sectionOn"] = pl is not None and self._opts["section"]
        st.update({k: self._opts[k] for k in ("section", "keep", "lay")})
        prefs = self._app.getPreferences()
        st["notes"] = str(prefs.getValue(NOTES_PREF)) == "True"
        st["live"] = len((getattr(cs.part_of(part), "live", None) or {}).get("volumes", ())) if part is not None else 0
        st["ghosts"] = str(prefs.getValue(GHOST_PREF)) == "True"
        st["ghostCount"] = len(cadnotes.ghosts_of(cs.part_of(part).log)) if part is not None and cs.part_of(part) else 0
        st["notesText"] = self._notesText(cs.part_of(part)) if part is not None else ""
        st["turn"] = str(prefs.getValue(TURN_PREF)) == "True"
        st["stepDetail"] = str(prefs.getValue("cura_caddy/step_quality"))
        st["flat"] = sk is not None and self._handle.faceOn(sk["frame"].n)
        m = self._mode
        ready = {"sketch": st["sketch"] and (not st["editing"] or st["fuse"]), "pushpull": st["pick"], "edge": st["edge"],
                 "plane": st["plane"] and not st["preview"]}.get(m, False)
        st["apply"] = ("Cut here" if m == "plane" else "Apply") if ready else ""
        started = m == "sketch" and (st["sketchFace"] and not st["editing"] or st["newBody"]) \
            or m == "pushpull" and st["pick"] or m == "edge" and st["edge"]
        st["cancel"] = "Cancel" if started else ("Close cut view" if st["sectionOn"] or m == "plane" and st["plane"] else "")
        st["hint"] = self._hint(st)
        return st

    def _hint(self, st):
        m = self._mode
        if m == "resize":
            if not st["hasNode"]:
                return "Click a model to select it."
            return "Drag an arrow: only that wall moves. Or type a size."
        if m == "sketch":
            if st["pickRef"]:
                return "Click an edge or a hole to measure from."
            if st["editing"]:
                return "Drag the shape to move it, its edge to size it, or press E and type a depth. Click a face to draw on it."
            if not st["sketchFace"]:
                if st["newBody"]:
                    return "Draw on the build plate."
                return "Click a flat face to sketch on." if st["hasNode"] else \
                    "Draw on the empty build plate, or click a model."
            if st["shape"] == "poly" and not st["sketch"]:
                return "Click points. Click the first point or press Enter to close."
            if not st["sketch"]:
                return "Drag on the face to draw the shape. It snaps to edges and centres; Shift turns that off."
            if st["flat"]:
                return "Drag the shape to move it, its edge to size it. Tab: next number. E: extrude. Enter: apply."
            return "Type a depth or drag the arrow, then Enter. Tab: next number. Drag the shape or its edge to change it."
        if m == "pushpull":
            if not st["pick"]:
                return "Click a face, a hole or a round post." if st["hasNode"] else "Click a model to select it."
            return "Drag the arrow or type a value, then Apply (or Enter)."
        if m == "plane":
            if not st["hasNode"]:
                return "Click a model to select it."
            if st["preview"]:
                return "Drag the arrow to look inside the sliced layers. The print itself doesn't change."
            return "Drag the arrow, or click a flat face to line the plane up with it."
        if not st["edge"]:
            return "Click near a sharp edge." if st["hasNode"] else "Click a model to select it."
        return "Choose chamfer or fillet and a size, then Apply."

    def _changed(self):
        self._draw()
        self.propertyChanged.emit()

    def _fail(self, text):
        self._error = str(text)
        self._changed()

    def _message(self, text):
        Message(html.escape(text), title="Cura Caddy", lifetime=15).show()

    # ================================================================ nodes and meshes
    def _selected(self):
        if Selection.getCount() != 1:
            return None
        return Selection.getSelectedObject(0)

    def _part(self):
        node = self._selected()
        if node is not None and node.callDecoration("getCaddyParams") is not None:
            parent = node.getParent()
            if parent is not None and parent.getMeshData() is not None:
                return parent
        return node if node is not None and node.getMeshData() is not None else None

    def _topo(self, node):
        data, m = node.getMeshData(), cs.matrix_of(node).tobytes()
        hit = self._cache.get(id(node))
        if hit is None or hit[0] is not data or hit[1] != m:
            v, f = cs.world_mesh(node)
            hit = (data, m, geom.Topo(v, f))
            hit[2].source = (data, m)
            if len(self._cache) > 6:
                self._cache.clear()
            self._cache[id(node)] = hit
        return hit[2]

    def _bounds(self, node):
        data, m = node.getMeshData(), cs.matrix_of(node)
        e = data.getExtents(node.getWorldTransformation(copy=True))
        return _np(e.minimum), _np(e.maximum)

    def _ray(self, x, y):
        ray = self._controller.getScene().getActiveCamera().getRay(x, y)
        d = _np(ray.direction)
        return _np(ray.origin), d / numpy.linalg.norm(d)

    def _lineParam(self, x, y, point, direction):
        """How far along a 3D line the mouse is."""
        o, r = self._ray(x, y)
        w = point - o
        b = float(direction @ r)
        if 1 - b * b < 1e-5:
            return None
        return float((b * (r @ w) - direction @ w) / (1 - b * b))

    def _planeHit(self, x, y, frame):
        o, r = self._ray(x, y)
        denom = float(r @ frame.n)
        if abs(denom) < 1e-6:
            return None
        t = float((frame.o - o) @ frame.n) / denom
        return o + r * t if t > 0 else None

    @staticmethod
    def _free():
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _step(self):
        return 0.1 if self._free() else 1.0

    def _snap(self, value):
        s = self._step()
        return round(value / s) * s

    # ================================================================ events
    def getMetaData(self):
        """Without our folder (Cura's factory reset empties it while Cura still runs) Cura stops with a crash
        report when it looks up the tool's panel, so leave the panel out."""
        data = super().getMetaData()
        if here():
            return data
        return {k: v for k, v in data.items() if k != "tool_panel"}

    def event(self, event):
        """Never raises: an error while Cura switches tools leaves every tool's panel stuck until a restart."""
        try:
            return self._event(event)
        except Exception:
            Logger.logException("e", "Cura Caddy: the tool failed")
            return False

    def _event(self, event):
        super().event(event)
        if event.type == Event.ToolActivateEvent:
            self._activate()
            return False
        if event.type == Event.ToolDeactivateEvent:
            self._deactivate()
            return False
        if not self._active:
            return False
        if event.type == Event.KeyPressEvent:
            if event.key == KeyEvent.EnterKey:
                self._enter()
                return True
            if event.key in (KeyEvent.EscapeKey, Qt.Key.Key_Escape):   # Uranium passes Esc through raw
                self.cancel()
                return True
            return False
        if event.type == Event.MousePressEvent and MouseEvent.LeftButton in event.buttons \
                and self._controller.getToolsEnabled() and not self._busy:
            self._press_at = (event.x, event.y)
            try:
                return self._press(event.x, event.y)
            except geom.GeomError as exc:
                self._fail(exc.args[0])
                return True
        if event.type == Event.MouseMoveEvent and self._drag is not None:
            self._pending_move = (event.x, event.y)
            if time.monotonic() - self._last_move >= 0.05:
                self._flushMove()
            else:
                self._move_timer.start()
            return True
        if event.type == Event.MouseMoveEvent and self._mode == "sketch" and not self._busy:
            self._pending_hover = (event.x, event.y)
            if not self._hover_timer.isActive():
                self._hover_timer.start()
            return False
        if event.type == Event.MouseReleaseEvent and MouseEvent.LeftButton in event.buttons:
            start, self._press_at = self._press_at, None
            try:
                if self._drag is not None:
                    self._drag["click"] = (event.x, event.y)
                    self._pending_move = (event.x, event.y)
                    self._flushMove()
                    self._finishDrag()
                    return True
                moved = start is not None and abs(start[0] - event.x) + abs(start[1] - event.y) > 0.01
                if not moved and not self._busy and self._mode in ("pushpull", "edge", "plane"):
                    self._pick(event.x, event.y)
                elif not moved and not self._busy and self._mode == "sketch" and self._sk is not None \
                        and self._sk["editing"] is not None and not self._pick_ref and self._picked(event.x, event.y) in (None, CaddyHandle.ExtraWidgets.Canvas):
                    self._drawOnVolume(event.x, event.y)
            except geom.GeomError as exc:
                self._drag = None
                self._fail(exc.args[0])
        return False

    def _activate(self):
        self._active = True
        self._handle.setParent(self._controller.getScene().getRoot())
        self._handle.setEnabled(True)
        Selection.selectionChanged.connect(self._onSelection)
        self._app.getOperationStack().changed.connect(self._onStack)
        self._controller.activeStageChanged.connect(self._onStage)
        self._controller.getScene().getRoot().childrenChanged.connect(self._onChildren)
        self._app.getOutputDeviceManager().writeStarted.connect(self._onWrite)
        self._error = self._note = ""
        QTimer.singleShot(0, self._onSelection)
        if here():
            self._panel.showSoon()
        else:
            self.sayRestart()

    def _deactivate(self):
        if not self._active:
            return
        self._active = False
        self._panel.hide()
        self._turnBack()
        if self._drag is not None:
            self._abortDrag()
        Selection.selectionChanged.disconnect(self._onSelection)
        self._app.getOperationStack().changed.disconnect(self._onStack)
        self._controller.activeStageChanged.disconnect(self._onStage)
        self._controller.getScene().getRoot().childrenChanged.disconnect(self._onChildren)
        self._app.getOutputDeviceManager().writeStarted.disconnect(self._onWrite)
        self._clearSection()
        self._onChildren()
        self._plane = self._solid = None
        self._opts["section"] = False
        self._sk = self._pp = self._edge = self._hover = self._mark = None
        self._new_body = self._pick_ref = False
        self._tool_hint = ""
        self._cache.clear()
        self._handle.clearAll()
        self._handle.setParent(None)
        self._handle.setEnabled(False)

    def _onSelection(self):
        if not self._active or self._own:
            return
        self._adopt()
        self._error = self._note = ""
        self._pp = self._edge = self._hover = self._mark = None
        self._pick_ref = False
        part = self._part()
        if self._plane is not None and self._plane["node"] is not part:
            self._clearSection()
            self._plane = self._solid = None
        if self._plane is None and self._mode == "plane" and part is not None:
            self._startPlane()
            self._opts["section"] = True
        if not self._new_body:
            self._turnBack()
            self._sk = None
            if self._mode == "sketch":
                self._loadVolume()
        self._changed()

    def _onStack(self):
        if not self._active or self._own:
            return
        self._pp = self._edge = self._hover = self._mark = None
        if self._sk is not None and (self._sk["editing"] is not None or self._sk["part"] is not None):
            self._sk = None
            if self._mode == "sketch":
                self._loadVolume()
        QTimer.singleShot(0, self._changed)

    def _push(self, ops):
        """One undo step for a list of operations, without reacting to our own change."""
        self._own = True
        try:
            if len(ops) == 1:
                ops[0].push()
            else:
                group = GroupedOperation()
                for op in ops:
                    group.addOperation(op)
                group.push()
        finally:
            self._own = False
        self._cache.clear()

    # ================================================================ mouse
    def _picked(self, x, y):
        if self._selection_pass is None:
            return None
        self._panel.giveBack()          # the panel's window must not be the one Cura reads from
        got = self._selection_pass.getIdAtPosition(x, y)
        return int(got) if got is not None and int(got) in self._widgets else None

    # ================================================================ looking straight at the sketch
    def _look(self):
        """(position, what it turns about, zoom) of the camera."""
        cam = self._controller.getScene().getActiveCamera()
        return _np(cam.getWorldPosition()), _np(self._controller.getTool("CameraTool").getOrigin()), cam.getZoomFactor()

    def _turnTo(self, sk, at=None):
        """Turn the view square on to the drawing plane, with the whole face in sight."""
        fr, f = sk["frame"], sk["features"]
        cam = self._controller.getScene().getActiveCamera()
        if f.has_face:
            middle, half = (f.lo + f.hi) / 2, (f.hi - f.lo) / 2
        else:
            middle = fr.to2d(at)[0] if at is not None else numpy.array((sk["x"], sk["y"]))
            half = numpy.maximum(numpy.array((sk["w"], sk["h"])), 50.0)
        pos, _origin, zoom = now = self._look()
        target = fr.to3d(middle)[0]
        p = numpy.array(cam.getProjectionMatrix().getData(), dtype=float)
        room, shift = self._freeSpace(cam)
        if cam.isPerspective():
            p = p / abs(p[3, 2]) if abs(p[3, 2]) > 1e-9 else p      # Cura keeps this matrix doubled
            far = max(half[0] * p[0, 0] / room, half[1] * p[1, 1], 15.0) * 1.35
            aside = shift * far / p[0, 0]
        else:
            far = max(float(numpy.linalg.norm(pos - target)), 200.0)
            wide, high = cam.getViewportWidth(), cam.getViewportHeight()
            zoom = max(max(half[0] / wide / room, half[1] / high) * 1.35 - 0.5, -0.49)
            aside = shift * wide * (0.5 + zoom)
        target = target - fr.x * aside              # beside the panel, not under it
        # a hair off square from above or below: otherwise Cura can't tell which way is up
        tilt = -fr.y * 0.0005 * numpy.sign(fr.n @ UP) if abs(fr.n @ UP) > 0.9 else 0.0
        if self._view is None:
            self._view = {"from": now, "n": fr.n}
        else:
            self._view["n"] = fr.n
        self._startTurn((target + (fr.n + tilt) * far, target, zoom))

    def _freeSpace(self, cam):
        """(share of the view's width the panel leaves free, where its middle is from -1 to 1)."""
        win, main = self._panel.window(), self._app.getMainWindow()
        wide = float(cam.getViewportWidth())
        if win is None or main is None or not win.isVisible():
            return 1.0, 0.0
        a, b = win.x() - main.x(), win.x() - main.x() + win.width()
        if b < 0 or a > wide or win.y() > main.y() + main.height() or win.y() + win.height() < main.y():
            return 1.0, 0.0
        low, high = (max(b, 0.0), wide) if a + b < wide else (0.0, min(a, wide))
        if high - low < 0.3 * wide:
            return 1.0, 0.0
        return (high - low) / wide, (high + low) / wide - 1.0

    def _turnBack(self):
        """To the view from before, unless the user has turned it since."""
        view, self._view = self._view, None
        if view is not None and (self._turn is not None or self._handle.faceOn(view["n"])):
            self._startTurn(view["from"])

    def _startTurn(self, to):
        self._turn = {"a": self._look(), "b": to, "t0": time.monotonic()}
        self._turn_timer.start()

    def _stepTurn(self):
        turn = self._turn
        if turn is None:
            self._turn_timer.stop()
            return
        t = min((time.monotonic() - turn["t0"]) / 0.25, 1.0)
        t = t * t * (3 - 2 * t)
        (pa, oa, za), (pb, ob, zb) = turn["a"], turn["b"]
        ra, rb = numpy.linalg.norm(pa - oa), numpy.linalg.norm(pb - ob)
        way = (pa - oa) / ra * (1 - t) + (pb - ob) / rb * t
        if numpy.linalg.norm(way) < 1e-3:           # from the exact opposite side
            t, way = 1.0, (pb - ob) / rb
        origin = oa * (1 - t) + ob * t
        pos = origin + way / numpy.linalg.norm(way) * (ra * (1 - t) + rb * t)
        cam = self._controller.getScene().getActiveCamera()
        self._controller.getTool("CameraTool").setOrigin(Vector(*origin))
        cam.setZoomFactor(za * (1 - t) + zb * t)
        cam.setPosition(Vector(*pos))
        cam.lookAt(Vector(*origin))
        if t >= 1.0:
            self._turn = None
            self._turn_timer.stop()
            if self._active:
                self._changed()

    def _onTurned(self):
        if self._active and self._turn is None and self._sk is not None:
            self._changed()

    def _press(self, x, y):
        if self._turn is not None:
            return True
        widget = self._picked(x, y)
        w = CaddyHandle.ExtraWidgets
        self._error = ""
        if widget is not None and widget != w.Canvas:
            if self._mode == "resize" and widget <= w.ZMax:
                self._startResize(x, y, (widget - w.XMin) // 2, 1 if (widget - w.XMin) % 2 else -1)
            elif self._mode == "sketch" and widget == w.Arrow and self._sk:
                self._startDepth(x, y)
            elif self._mode == "pushpull" and widget == w.Arrow and self._pp:
                self._startPushPull(x, y)
            elif self._mode == "plane" and widget == w.Arrow and self._plane:
                self._startPlaneDrag(x, y)
            return True
        if self._mode == "sketch":
            return self._sketchPress(x, y)
        return widget is not None

    def _flushHover(self):
        at, self._pending_hover = self._pending_hover, None
        if at is None or not self._active or self._drag is not None or self._mode != "sketch" or self._inPreview():
            return
        try:
            self._moveHover(*at)
        except Exception:
            Logger.logException("w", "Cura Caddy: hover failed")

    def _flushMove(self):
        self._move_timer.stop()
        if self._pending_move is None or self._drag is None:
            return
        x, y = self._pending_move
        self._pending_move = None
        self._last_move = time.monotonic()
        try:
            {"resize": self._moveResize, "draw": self._moveDraw, "depth": self._moveDepth, "move": self._moveShape, "size": self._moveSize,
             "pushpull": self._movePushPull, "plane": self._movePlane}[self._drag["type"]](x, y)
        except geom.GeomError as exc:
            self._error = exc.args[0]
        self._changed()

    def _finishDrag(self):
        drag, self._drag = self._drag, None
        self._tool_hint = ""
        self._mark = None
        if drag["type"] == "resize":
            try:
                if drag["result"] is not None:
                    self._commitResize(drag, drag["result"])
            finally:
                self.operationStopped.emit(self)
        elif drag["type"] == "draw":
            self._endDraw(drag)
        elif drag["type"] in ("depth", "move", "size") and self._sk and self._sk["editing"] is not None:
            if drag.get("moved", True):
                self._updateVolume()
            else:                                   # a plain click on the volume: draw on that face of it
                self._drawOnVolume(*drag["click"])
        self._changed()

    def _abortDrag(self):
        drag, self._drag = self._drag, None
        if drag["type"] == "resize":
            cs.set_state(drag["node"], drag["old"])
            for kid, _v, _f, state in drag["kids"]:
                cs.set_state(kid, state)
            self.operationStopped.emit(self)
        elif drag["type"] == "move" and self._sk is not None:
            self._sk["x"], self._sk["y"] = drag["at"]
        elif drag["type"] == "size" and self._sk is not None:
            self._sk.update(zip(("x", "y", "w", "h"), drag["box"]))
        self._tool_hint = ""
        self._mark = None

    # ================================================================ resize
    def _resizeData(self, node):
        v, f = cs.world_mesh(node)
        lo, hi = v.min(axis=0), v.max(axis=0)
        kids = []
        for kid in node.getChildren():
            if kid.getMeshData() is not None:
                kv, kf = cs.world_mesh(kid)
                kids.append((kid, kv, kf, cs.NodeState.of(kid)))
        gaps = [geom.stretch_gap(v, f, a) if self._opts["stretch"] else None for a in range(3)]
        return {"type": "resize", "node": node, "v": v, "f": f, "lo": lo, "hi": hi, "kids": kids,
                "gaps": gaps, "old": cs.NodeState.of(node), "result": None,
                "matrix": cs.matrix_of(node)}

    def _resize(self, data, axis, new_len, side, centre=False):
        """World vertices of the part and its volumes with one axis set to new_len."""
        mode = "stretch" if self._opts["stretch"] else "scale"
        lo, hi = data["lo"], data["hi"]
        old = hi - lo
        new_len = max(float(new_len), 0.2)
        steps = [(axis, new_len, side, -(new_len - old[axis]) / 2 * side if centre else 0.0)]
        if self._opts["proportional"] and old[axis] > 1e-6:
            factor = new_len / old[axis]
            for a in range(3):
                if a == axis:
                    continue
                grow = old[a] * factor - old[a]
                steps.append((a, old[a] * factor, 1, 0.0 if a == 1 else -grow / 2))
        v = data["v"]
        for a, length, sd, shift in steps:
            if mode == "stretch" and data["gaps"][a] is None:
                raise geom.GeomError("There is no plain section to stretch in that direction. Use Scale instead.")
            v = geom.drag_box(v, a, sd, length, mode, data["gaps"][a])
            v[:, a] += shift

        def move(points):
            out = points.copy()
            for a, length, sd, shift in steps:
                z = out[:, a]
                if mode == "stretch":
                    g0, g1 = data["gaps"][a]
                    d = max(length - old[a], -(g1 - g0) + 0.05)
                    c = (points[:, a].min() + points[:, a].max()) / 2   # volumes keep their size
                    z = z + d * numpy.clip((c - g0) / (g1 - g0), 0, 1) - (0 if sd > 0 else d)
                elif old[a] > 1e-9:
                    z = lo[a] + (z - lo[a]) * length / old[a] if sd > 0 else hi[a] - (hi[a] - z) * length / old[a]
                out[:, a] = z + shift
            return out
        data["move"] = move
        return v, [move(k[1]) for k in data["kids"]]

    def _startResize(self, x, y, axis, side):
        node = self._selected()
        if node is None or node.getMeshData() is None:
            return
        data = self._resizeData(node)
        if self._opts["stretch"] and data["gaps"][axis] is None:
            self._fail("There is no plain section to stretch in that direction. Use Scale instead.")
            return
        centre = (data["lo"] + data["hi"]) / 2
        centre[axis] = data["hi"][axis] if side > 0 else data["lo"][axis]
        direction = numpy.zeros(3)
        direction[axis] = side
        t0 = self._lineParam(x, y, centre, direction)
        if t0 is None:
            return
        data.update({"axis": axis, "side": side, "point": centre, "dir": direction, "t0": t0})
        self._drag = data
        self.operationStarted.emit(self)

    def _moveResize(self, x, y):
        d = self._drag
        t = self._lineParam(x, y, d["point"], d["dir"])
        if t is None:
            return
        a = d["axis"]
        start = d["hi"][a] - d["lo"][a]
        new = max(self._snap(start + t - d["t0"]), 0.2)
        if abs(new - start) < 1e-6 or abs(t - d["t0"]) < 0.05:
            if d["result"] is not None:
                self._showResize(d, d["v"], [k[1] for k in d["kids"]])
                d["result"] = None
            self._tool_hint = "%s mm" % _fmt(start)
            return
        v, kids = self._resize(d, a, new, d["side"])
        d["result"] = (v, kids)
        self._tool_hint = "%s mm" % _fmt(new)
        if len(d["f"]) <= LIVE:
            self._showResize(d, v, kids)

    def _showResize(self, data, v, kids):
        """Live preview: swap meshes without touching the undo stack."""
        node = data["node"]
        vl, fl = cs.to_local(data["matrix"], v, data["f"])
        node.setMeshData(cs.mesh_data_from_local(vl, fl, data["old"].mesh.getFileName()))
        for (kid, _v, kf, state), kv in zip(data["kids"], kids):
            vl, fl = cs.to_local(data["matrix"], kv, kf)
            cs.set_state(kid, self._childState(vl, fl, state.params))

    @staticmethod
    def _childState(v_local, f, params):
        c = (v_local.min(axis=0) + v_local.max(axis=0)) / 2
        local = numpy.identity(4)
        local[:3, 3] = c
        return cs.NodeState(cs.mesh_data_from_local(v_local - c, f), local, params)

    def _plateMove(self, before_min, after_min):
        """Keep the bottom on the plate if it was on the plate."""
        if abs(before_min) < 0.02 and abs(after_min) > 1e-4:
            return (0.0, -float(after_min), 0.0)
        return (0.0, 0.0, 0.0)

    def _commitResize(self, data, result):
        node, (v, kids) = data["node"], result
        move = self._plateMove(data["lo"][1], v[:, 1].min()) if node.getParent().getMeshData() is None \
            else (0.0, 0.0, 0.0)
        vl, fl = cs.to_local(data["matrix"], v, data["f"])
        # recentred() reads the name from the node's mesh, so give it the original back first
        node.setMeshData(data["old"].mesh)
        mesh, local, _c = cs.recentred(node, vl, fl, move)
        params = data["old"].params
        if params is not None:
            params = {}                      # the sketch no longer describes this shape
        was = data["old"].part or cs.Part(None, (), "")
        size = [round(float(k), 3) for k in numpy.ptp(v, axis=0)[[0, 2, 1]]]
        inv = numpy.linalg.inv(cs.matrix_of(node.getParent()) @ local)

        def follow(entry):
            """A fused sketch goes with the walls it made."""
            if "frame" not in entry:
                return entry
            try:
                e = cadnotes.moved_entry(entry, data["matrix"])
                loop = geom.Frame(*(numpy.array(k) for k in e["frame"])).to3d(self._outline(e).pts)
                e = cadnotes.resized_entry(e, loop, lambda p: data["move"](p) + numpy.array(move))
                return cadnotes.moved_entry(e, inv)
            except (KeyError, TypeError, ValueError, geom.GeomError, numpy.linalg.LinAlgError):
                return {k: x for k, x in entry.items() if k != "frame"}
        was = was._replace(log=tuple(follow(e) for e in was.log))
        part = cs.Part(cadnotes.reshaped(was.cad, *cs.local_mesh(data["old"].mesh), *cs.local_mesh(mesh)),
                       was.log + ({"do": "resize", "followed": True, "size": size, "text": "Resized to %s x %s x %s mm" % tuple(map(_fmt, size))},),
                       was.source)
        ops = [cs.SetMeshOperation(node, data["old"], cs.NodeState(mesh, local, params, part))]
        parent_matrix = cs.matrix_of(node.getParent())
        new_world = parent_matrix @ local
        for (kid, kv0, kf, state), kv in zip(data["kids"], kids):
            vl, fl = cs.to_local(new_world, kv + numpy.array(move), kf)
            p = state.params
            if p is not None and not numpy.allclose(numpy.ptp(kv, axis=0), numpy.ptp(kv0, axis=0), atol=1e-3):
                p = {}
            ops.append(cs.SetMeshOperation(kid, state, self._childState(vl, fl, p)))
        self._push(ops)
        self._error = ""

    def setSize(self, axis_name, value):
        node = self._selected()
        if node is None or node.getMeshData() is None:
            return
        index = [a for a, _i, _d in AXES].index(axis_name)
        _n, axis, sign = AXES[index]
        data = self._resizeData(node)
        if abs((data["hi"] - data["lo"])[axis] - value) < 0.005:
            return
        anchor = self._opts["anchor"][axis_name]     # 0 low side (left/front/bottom), 1 centre, 2 high side
        side = 1 if (anchor == 0) == (sign > 0) else -1
        if anchor == 1:
            side = 1
        self.operationStarted.emit(self)
        try:
            self._commitResize(data, self._resize(data, axis, value, side, centre=anchor == 1))
        finally:
            self.operationStopped.emit(self)

    # ================================================================ sketch
    def _plateFrame(self):
        return geom.Frame((0, 0, 0), (1, 0, 0), (0, 0, -1), (0, 1, 0))

    def _alongside(self, part):
        """Things on or in a part, other than the face itself, that a sketch can be lined up with.

        [(closed outline in the scene, normal, kind)]: fused sketches, and volumes that aren't fused yet."""
        notes = cs.part_of(part)
        show = str(self._app.getPreferences().getValue(GHOST_PREF)) == "True"
        kids = cs.live_volumes(part)
        m = cs.matrix_of(part)
        key = (id(part), notes, show, m.tobytes(), tuple((id(k), id(k.getMeshData()), cs.matrix_of(k).tobytes()) for k in kids))
        if self._lined is not None and self._lined[0] == key:
            return self._lined[1]
        out = []
        for k in kids:
            got = self._volumeFrame(k)
            if got is not None:
                out.append((got[0].to3d(self._outline(got[1]).pts), got[0].n, k))
        for e in cadnotes.ghosts_of(notes.log)[:60] if notes is not None and show else ():
            try:
                fr = geom.Frame(*(numpy.array(k, float) for k in cadnotes.moved_frame(e["frame"], m)))
                size = numpy.linalg.norm(fr.x)
                if abs(size - 1) < 1e-3 and abs(numpy.linalg.norm(fr.y) - 1) < 1e-3:        # not scaled by another tool
                    out.append((fr.to3d(self._outline(e).pts), fr.n, None))
            except (KeyError, TypeError, ValueError, geom.GeomError):
                continue
        self._lined = (key, out)
        return out

    def _newSketch(self, frame, part, region=None, skip=None):
        if region is not None:
            features = geom.features_of(region, frame)
        else:
            features = geom.Features(middle="middle of the plate" if part is None else "middle of the sketch")
        if part is not None:
            for loop, n, kid in self._alongside(part):
                if abs(n @ frame.n) > 0.9999 and (kid is None or kid is not skip):
                    features.add_outline(frame.to2d(loop), "centre of the volume" if kid is not None else "centre of the fused sketch")
            topo = self._topo(part)
            if len(topo.F) <= HOVER_MAX:                # a hole from the other side, a post further up
                for axis, r in self._rounds(topo, frame.n):
                    features.add_centre(frame.to2d(axis)[0], r, "centre of a round part")
        return {"frame": frame, "part": part, "region": region, "features": features, "ref": None,
                "w": 0.0, "h": 0.0, "x": 0.0, "y": 0.0, "points": [], "base": None, "valid": False,
                "editing": None, "on": None, "op": "cut" if part is not None else "join"}

    @staticmethod
    def _rounds(topo, n):
        known = topo.__dict__.setdefault("rounds", [])
        for m, got in known:
            if abs(m @ n) > 0.99999:
                return got
        got = geom.round_parts(topo, n)
        known.append((n, got))
        return got

    # ---------------------------------------------------------------- snapping
    def _snapOn(self):
        return self._opts["snap"] and not self._free()

    def _grid(self, f, axis, value):
        """To the nearest whole mm from the left/bottom of the face (0.1 mm with Shift)."""
        s = self._step()
        return f.lo[axis] + round((value - f.lo[axis]) / s) * s

    def _uv(self, sk, point):
        """A mouse point on the drawing plane, snapped. Leaves what it snapped to in self._mark."""
        uv, f, u = sk["frame"].to2d(point)[0], sk["features"], self._handle.unitSize()
        self._mark = None
        if self._snapOn():
            spots = [(numpy.linalg.norm(uv - c) - 0.5 * u, "centre", c, name) for c, _r, name in f.centres]
            for a, b, _o in f.edges:
                spots.append((numpy.linalg.norm(uv - a), "corner", a, "corner"))
                spots.append((numpy.linalg.norm(uv - (a + b) / 2), "middle", (a + b) / 2, "middle of the edge"))
            spots += [(numpy.linalg.norm(uv - p), "corner", p, "sketch point") for p in sk["points"][1:]]
            best = min(spots, key=lambda s: s[0])
            if best[0] < 3.0 * u:
                self._mark = {"kind": best[1], "uv": best[2], "text": best[3], "lines": []}
                return best[2].copy()
        out = numpy.array([self._grid(f, 0, uv[0]), self._grid(f, 1, uv[1])])
        if not self._snapOn():
            return out
        lines, text = [], []
        for axis in (0, 1):
            g = [(abs(uv[axis] - c), c, o, "edge") for c, o in f.guides(axis)]
            g += [(abs(uv[axis] - c[axis]), c[axis], c[1 - axis], "in line with the " + name) for c, _r, name in f.centres]
            if g:
                d, c, other, name = min(g, key=lambda t: t[0])
                if d < 1.6 * u:
                    out[axis] = c
                    lines.append((axis, c, other))
                    text.append(name)
        if not lines:
            near = f.nearest_edge(uv)
            if near is not None and near[0] < 1.6 * u:      # a sloping edge
                out, text = near[3], ["edge"]
        if text:
            self._mark = {"kind": "edge", "uv": out, "text": text[0], "lines":
                          [[self._across(axis, c, o), self._across(axis, c, out[1 - axis])] for axis, c, o in lines]}
        return out

    @staticmethod
    def _across(axis, c, other):
        return numpy.array((c, other)) if axis == 0 else numpy.array((other, c))

    def _faceAt(self, x, y):
        """(frame, region, point) of the flat face under the mouse; None off the part; GeomError if it isn't flat."""
        topo = self._topo(self._selected())
        hit = self._hit(topo, x, y)
        region = geom.region_at(topo, hit[0]) if hit is not None else None
        if region is not None and region.kind == "plane":
            return geom.frame_for(region, up_hint=(0, 0, -1) if abs(region.normal @ UP) > 0.7 else UP), region, hit[1]
        # over a hole: carry on with the face the hole is in, so its centre can be used
        around = []
        for known in (self._sk, self._hover):
            if known is not None and known["region"] is not None and known["region"].topo is topo:
                around.append((known["frame"], known["region"]))
        if region is not None and region.kind == "cylinder" and region.concave:
            opp = topo.opp[(region.tris[:, None] * 3 + numpy.arange(3)).reshape(-1)]
            for tri in numpy.unique(opp[opp >= 0] // 3):
                if abs(topo.N[tri] @ region.axis) > 0.999 and not any(tri in r.tris for _f, r in around):
                    r = geom.region_at(topo, tri)
                    if r.kind == "plane":
                        around.append((geom.frame_for(r, up_hint=(0, 0, -1) if abs(r.normal @ UP) > 0.7 else UP), r))
        ray = self._ray(x, y)[1]
        for frame, r in around:
            p = self._planeHit(x, y, frame)
            if p is not None and ray @ frame.n < 0 and geom.features_of(r, frame).in_opening(frame.to2d(p)[0]):
                return frame, r, p
        if region is not None:
            raise geom.GeomError("Sketch needs a flat face. Use Push/Pull for holes and posts.")
        return None

    def _overPart(self):
        node = self._selected()
        return not self._new_body and node is not None and node.getMeshData() is not None

    def _onVolume(self):
        """The live volume whose face is being drawn on, if it is not the part itself."""
        node = self._selected()
        return node if node is not self._part() else None

    def _moveHover(self, x, y):
        """No button down: show what a click would snap to."""
        sk = self._sk
        old, self._mark = self._mark, None
        try:
            if self._pick_ref and sk is not None:
                p = self._planeHit(x, y, sk["frame"])
                got = self._refAt(sk, p) if p is not None else None
                if got is not None:
                    self._mark = {"kind": "centre" if got["kind"] == "centre" else "edge", "text": got["name"],
                                  "uv": got["p"] if got["kind"] == "centre" else (got["a"] + got["b"]) / 2,
                                  "lines": [] if got["kind"] == "centre" else [[got["a"], got["b"]]]}
            elif sk is not None and (sk["valid"] or sk["editing"] is not None):
                pass
            elif sk is not None and sk["points"]:
                p = self._planeHit(x, y, sk["frame"])
                if p is not None:
                    self._uv(sk, p)
            elif self._overPart() and len(self._topo(self._selected()).F) <= HOVER_MAX:
                got = self._faceAt(x, y)
                if got is None:
                    self._hover = None
                else:
                    frame, region, p = got
                    h = self._hover
                    if h is None or h["region"].topo is not region.topo or h["region"].tris[0] != region.tris[0]:
                        self._hover = h = self._newSketch(frame, self._part(), region)
                    self._uv(h, p)
        except geom.GeomError:
            self._hover = None
        self._tool_hint = self._mark["text"] if self._mark else ""
        same = (old is None) == (self._mark is None) and (old is None or numpy.allclose(old["uv"], self._mark["uv"]))
        if not same:
            self._changed()

    def _inShape(self, sk, x, y):
        p = self._planeHit(x, y, sk["frame"])
        if p is None or self._ray(x, y)[1] @ sk["frame"].n >= 0:
            return None
        uv = sk["frame"].to2d(p)[0]
        return uv if geom.inside2d(self._polygon(sk).pts, uv) else None

    def _sketchPress(self, x, y):
        sk = self._sk
        self._mark = None
        if self._pick_ref and sk is not None:
            p = self._planeHit(x, y, sk["frame"])
            got = self._refAt(sk, p) if p is not None else None
            if got is None:
                raise geom.GeomError("No edge or hole there. Click closer to one.")
            sk["ref"], self._pick_ref = got, False
            self._changed()
            return True
        if sk is not None and sk["valid"]:          # finished: it can be moved and sized, nothing new starts
            grip = self._gripAt(sk, x, y)
            uv = self._inShape(sk, x, y)
            if grip is not None:
                self._drag = {"type": "size", "grip": grip, "box": (sk["x"], sk["y"], sk["w"], sk["h"]), "moved": False,
                              "from": sk["frame"].to2d(self._planeHit(x, y, sk["frame"]))[0]}
            elif uv is not None:
                self._drag = {"type": "move", "from": uv, "at": numpy.array((sk["x"], sk["y"])), "moved": False}
            elif sk["editing"] is None:
                self._note = "Apply this sketch or press Esc before you draw the next one."
                self._changed()
            else:
                return self._picked(x, y) is not None or self._hit(self._topo(sk["editing"]), x, y) is not None
            return True
        if sk is not None and sk["editing"] is not None:
            return self._picked(x, y) is not None
        if sk is not None and self._opts["shape"] == "poly" and sk["points"] and not sk["valid"]:
            p = self._planeHit(x, y, sk["frame"])
            if p is not None:
                self._polyPoint(p)
            return True
        return self._startSketch(x, y)

    def _drawOnVolume(self, x, y):
        """Leave the sketch of a finished volume and start a new one on the face that was clicked."""
        if self._faceAt(x, y) is None:
            return
        self._sk = None
        self._opts.update({"through": False, "toCentre": None})
        self._startSketch(x, y, draw=False)

    def _startSketch(self, x, y, draw=True):
        """A new sketch on the face under the mouse, or on the build plate. draw: the button is still down."""
        sk = self._sk
        frame = region = part = None
        node = self._selected()
        if not self._new_body and node is not None and node.getMeshData() is not None:
            got = self._faceAt(x, y)
            if got is not None:
                frame, region, point = got
                part = self._part()
        if frame is None:
            if sk is not None:                      # carry on in the same drawing plane
                point = self._planeHit(x, y, sk["frame"])
                if point is None:
                    return False
                frame, part, region = sk["frame"], sk["part"], sk["region"]
            elif self._new_body or not Selection.hasSelection():
                frame, part = self._plateFrame(), None
                point = self._planeHit(x, y, frame)
                if point is None:
                    return False
            else:
                return False
        same = sk is not None and sk["part"] is part and numpy.allclose(sk["frame"].n, frame.n) \
            and abs(float((sk["frame"].o - frame.o) @ frame.n)) < 1e-3
        new = self._newSketch(frame, part, region)
        new["on"] = (self._onVolume() if region is not None else sk["on"] if sk is not None else None)
        if same:
            new["op"] = sk["op"]
            if numpy.allclose(sk["frame"].o, frame.o) and numpy.allclose(sk["frame"].x, frame.x):
                new["ref"] = sk["ref"]
        self._sk, self._hover = new, None
        self._error = ""
        if not same and str(self._app.getPreferences().getValue(TURN_PREF)) == "True" \
                and not self._handle.faceOn(frame.n):
            self._turnTo(new, point)                # this click only chose the face; draw on it next
            self._changed()
            return True
        if not draw:
            self._changed()
            return True
        if self._opts["shape"] == "poly":
            self._polyPoint(point)
        else:
            self._drag = {"type": "draw", "a": self._uv(new, point)}
        self._changed()
        return True

    def _gripAt(self, sk, x, y):
        """Which side or corner of a finished shape is under the mouse: (-1/0/1, -1/0/1), "round", or None."""
        p = self._planeHit(x, y, sk["frame"])
        if p is None or self._ray(x, y)[1] @ sk["frame"].n >= 0:
            return None
        d = sk["frame"].to2d(p)[0] - (sk["x"], sk["y"])
        half = numpy.array((sk["w"], sk["h"])) / 2
        reach = 2.5 * self._handle.unitSize()
        inner = numpy.minimum(reach, half * 0.4)            # a small shape keeps a middle to move it by
        if self._opts["shape"] in ("circle", "hex"):
            off = float(numpy.linalg.norm(d)) - half[0]
            return "round" if -inner[0] <= off <= reach else None
        off = numpy.abs(d) - half
        if (off > reach).any() or (off < -inner).all():
            return None
        return tuple(int(numpy.sign(d[i])) if off[i] >= -inner[i] else 0 for i in (0, 1))

    def _moveSize(self, x, y):
        """Drag a side or corner: the opposite one stays where it is. Circles and hexagons keep their middle."""
        sk, d = self._sk, self._drag
        p = self._planeHit(x, y, sk["frame"])
        if p is None:
            return
        uv = sk["frame"].to2d(p)[0]
        if not d["moved"] and numpy.linalg.norm(uv - d["from"]) < 1.5 * self._handle.unitSize():
            return
        d["moved"] = True
        cx, cy, w, h = d["box"]
        if d["grip"] == "round":
            c = numpy.array((cx, cy))
            far = float(numpy.linalg.norm(uv - c))
            size = max(self._snap(2 * far), self._step())
            self._mark = None
            if self._snapOn() and self._opts["shape"] == "circle":
                size = self._snapRadius(sk, c, far, size)
            sk["w"] = sk["h"] = size
        else:
            at = self._uv(sk, p)
            for i, (c, size, key, side) in enumerate(((cx, w, "x", "w"), (cy, h, "y", "h"))):
                way = d["grip"][i]
                if way:
                    fixed = c - way * size / 2
                    new = max(way * (at[i] - fixed), 0.2)
                    sk[side], sk[key] = new, fixed + way * new / 2
        self._tool_hint = "%s x %s mm" % (_fmt(sk["w"]), _fmt(sk["h"])) if d["grip"] != "round" else "\u00d8 %s mm" % _fmt(sk["w"])
        if self._mark:
            self._tool_hint += ", " + self._mark["text"]

    def _moveDraw(self, x, y):
        sk, a = self._sk, self._drag["a"]
        p = self._planeHit(x, y, sk["frame"])
        if p is None:
            return
        if self._opts["shape"] in ("circle", "hex"):
            d = float(numpy.linalg.norm(sk["frame"].to2d(p)[0] - a))
            size = self._snap(2 * d)
            self._mark = None
            if self._snapOn() and self._opts["shape"] == "circle":
                size = self._snapRadius(sk, a, d, size)
            sk["x"], sk["y"], sk["w"], sk["h"] = a[0], a[1], size, size
        else:
            c = self._uv(sk, p)
            sk["x"], sk["y"] = (a + c) / 2
            sk["w"], sk["h"] = numpy.abs(c - a)
        sk["valid"] = min(sk["w"], sk["h"]) >= 0.2
        self._tool_hint = "%s x %s mm" % (_fmt(sk["w"]), _fmt(sk["h"])) if self._opts["shape"] in ("rect", "slot") \
            else "\u00d8 %s mm" % _fmt(sk["w"])
        if self._mark:
            self._tool_hint += ", " + self._mark["text"]

    def _snapRadius(self, sk, a, d, size):
        """A circle being drawn: touch an edge, or match a hole it shares its centre with."""
        f, u, best = sk["features"], self._handle.unitSize(), None
        for p, q, _o in f.edges:
            t = float((a - p) @ (q - p) / ((q - p) @ (q - p)))
            foot = p + t * (q - p)
            r = float(numpy.linalg.norm(foot - a))
            if 0 <= t <= 1 and r > 0.1 and (best is None or abs(r - d) < abs(best[0] - d)):
                best = (r, foot, "touches the edge", "edge")
        for c, r, name in f.centres:
            if r and numpy.linalg.norm(c - a) < 0.02 and (best is None or abs(r - d) < abs(best[0] - d)):
                best = (r, a, "same size as the hole", "centre")
        if best is None or abs(best[0] - d) > 1.6 * u:
            return size
        self._mark = {"kind": best[3], "uv": best[1], "text": best[2], "lines": []}
        return 2 * best[0]

    def _moveShape(self, x, y):
        sk, d = self._sk, self._drag
        p = self._planeHit(x, y, sk["frame"])
        if p is None:
            return
        uv = sk["frame"].to2d(p)[0]
        u = self._handle.unitSize()
        if not d["moved"] and numpy.linalg.norm(uv - d["from"]) < 1.5 * u:
            return
        d["moved"] = True
        at = d["at"] + uv - d["from"]
        f = sk["features"]
        pts = self._polygon(sk).pts - (sk["x"], sk["y"])
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        new = numpy.array([self._grid(f, i, at[i] + lo[i]) - lo[i] for i in (0, 1)])
        self._mark = None
        if self._snapOn():
            c, _r, name = min(f.centres, key=lambda c: numpy.linalg.norm(c[0] - at))
            if numpy.linalg.norm(c - at) < 3.0 * u:
                new = c.copy()
                self._mark = {"kind": "centre", "uv": c, "text": name, "lines": []}
            else:
                lines, text = [], []
                for i in (0, 1):
                    g = [(abs(at[i] + e - c), c - e, c, o, "edge") for c, o in f.guides(i) for e in (lo[i], hi[i])]
                    g += [(abs(at[i] - c[i]), c[i], c[i], c[1 - i], "in line with the " + n) for c, _r, n in f.centres]
                    if g:
                        best = min(g, key=lambda t: t[0])
                        if best[0] < 1.6 * u:
                            new[i] = best[1]
                            lines.append((i, best[2], best[3]))
                            text.append(best[4])
                if lines:
                    self._mark = {"kind": "edge", "uv": self._across(lines[0][0], lines[0][1], new[1 - lines[0][0]]),
                                  "text": text[0], "lines": [[self._across(i, c, o), self._across(i, c, new[1 - i])]
                                                             for i, c, o in lines]}
        sk["x"], sk["y"] = new
        self._tool_hint = self._mark["text"] if self._mark else "moving"

    # ---------------------------------------------------------------- distances from edges
    def _toCentre(self):
        """Circles and hexagons are measured to their middle, other shapes to their side, unless told otherwise."""
        t = self._opts["toCentre"]
        return self._opts["shape"] in ("circle", "hex") if t is None else t

    def _span(self, sk, direction):
        """(near, far) of the shape along a 2D direction; both are its middle when measuring to the middle."""
        d = numpy.asarray(direction, float)
        if self._toCentre():
            c = float(numpy.array((sk["x"], sk["y"])) @ d)
            return c, c
        along = self._polygon(sk).pts @ d
        return float(along.min()), float(along.max())

    def _dims(self, sk):
        """{"Lo"/"Hi" + "X"/"Y": (distance, edge position)}, or None without a face to measure on."""
        if not sk["valid"] or not sk["features"].has_face:
            return None
        out = {}
        for i, (low, high) in enumerate(sk["features"].sides((sk["x"], sk["y"]))):
            try:
                a, b = self._span(sk, numpy.eye(2)[i])
            except geom.GeomError:
                return None
            out["Lo" + "XY"[i]] = (a - low, low)
            out["Hi" + "XY"[i]] = (high - b, high)
        return out

    def _refAt(self, sk, point):
        """The edge or centre to measure from, near a clicked point."""
        uv, f, u = sk["frame"].to2d(point)[0], sk["features"], self._handle.unitSize()
        best = None
        for c, r, name in f.centres:
            d = float(numpy.linalg.norm(uv - c))
            if r:
                d = 0.5 * d if d < r else d - r             # anywhere in the hole, or on its rim
            if d < 4.0 * u and (best is None or d < best[0]) or (r and numpy.linalg.norm(uv - c) < r):
                best = (d, {"kind": "centre", "p": c, "name": name})
        e = f.nearest_edge(uv)
        if e is not None and e[0] < 4.0 * u and (best is None or e[0] < best[0]):
            a, b = e[1], e[2]
            n = numpy.array((a[1] - b[1], b[0] - a[0])) / numpy.linalg.norm(b - a)
            if (numpy.array((sk["x"], sk["y"])) - a) @ n < 0:
                n = -n
            best = (e[0], {"kind": "edge", "a": a, "b": b, "n": n, "name": "edge"})
        return best[1] if best else None

    def _refValues(self, sk):
        r = sk["ref"]
        if r is None or not sk["valid"]:
            return {}
        if r["kind"] == "edge":
            return {"refD": self._span(sk, r["n"])[0] - float(r["a"] @ r["n"])}
        return {"refX": sk["x"] - r["p"][0], "refY": sk["y"] - r["p"][1]}

    def _setDim(self, name, value):
        """Typed distance: the shape moves, its size stays."""
        sk = self._sk
        dims = self._dims(sk)
        if name in ("dimLoX", "dimHiX", "dimLoY", "dimHiY") and dims is not None:
            shift = value - dims[name[3:]][0]
            sk["xy"["XY".index(name[-1])]] += shift if name[3:5] == "Lo" else -shift
        elif name in self._refValues(sk):
            shift = value - self._refValues(sk)[name]
            if name == "refD":
                sk["x"] += shift * sk["ref"]["n"][0]
                sk["y"] += shift * sk["ref"]["n"][1]
            else:
                sk[name[-1].lower()] += shift

    def _dimLines(self, sk):
        """Dimension lines and their numbers, in 2D: [(from, to, value, edge line or None)]."""
        dims, c = self._dims(sk), numpy.array((sk["x"], sk["y"]))
        out = []
        for i in (0, 1) if dims and sk["ref"] is None else ():
            low, high = dims["Lo" + "XY"[i]], dims["Hi" + "XY"[i]]
            d, edge = low if abs(low[0]) <= abs(high[0]) + 1e-6 else high
            end = edge + d if (d, edge) == low else edge - d
            out.append((self._across(i, edge, c[1 - i]), self._across(i, end, c[1 - i]), d))
        r = sk["ref"]
        if r is not None and r["kind"] == "edge":
            d = self._refValues(sk)["refD"]
            foot = c - r["n"] * ((c - r["a"]) @ r["n"])
            out.append((foot, foot + r["n"] * d, d))
        elif r is not None:
            corner = numpy.array((c[0], r["p"][1]))
            out += [(r["p"], corner, c[0] - r["p"][0]), (corner, c, c[1] - r["p"][1])]
        return [(a, b, d) for a, b, d in out if abs(d) > 0.005]

    def _endDraw(self, drag):
        if self._sk is not None and not self._sk["valid"]:
            self._sk["w"] = self._sk["h"] = 0.0

    def _polyPoint(self, point):
        sk = self._sk
        uv = self._uv(sk, point)
        pts = sk["points"]
        reach = max(1.0, 5.0 * self._handle.unitSize())
        if len(pts) >= 3 and numpy.linalg.norm(uv - pts[0]) < reach:
            self._closePoly()
            return
        if not pts or numpy.linalg.norm(uv - pts[-1]) > 0.05:
            pts.append(uv)
        self._changed()

    def _closePoly(self):
        sk = self._sk
        pts = numpy.array(sk["points"])
        if len(pts) < 3:
            return
        try:
            geom.polygon(pts)
        except geom.GeomError as exc:
            sk["points"].pop()
            self._fail(exc.args[0])
            return
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        centre = (lo + hi) / 2
        sk["x"], sk["y"] = centre
        sk["w"], sk["h"] = hi - lo
        sk["base"] = [(pts - centre).tolist(), (hi - lo).tolist()]
        sk["valid"] = True
        self._changed()

    def _polygon(self, sk):
        return self._outline(dict({k: sk[k] for k in ("w", "h", "x", "y", "base")}, shape=self._opts["shape"], r=self._opts["r"]))

    @staticmethod
    def _outline(p):
        """The Polygon of a sketch from its numbers."""
        shape, w, h = p["shape"], float(p["w"]), float(p["h"])
        if shape == "rect":
            poly = geom.rect(w, h, float(p.get("r") or 0.0))
        elif shape == "slot":
            poly = geom.rect(w, h, min(w, h) / 2)
        elif shape == "circle":
            poly = geom.circle(w)
        elif shape == "hex":
            poly = geom.ngon(6, w)
        else:
            if p.get("base") is None:
                raise geom.GeomError("Close the outline first.")
            pts, size = numpy.array(p["base"][0]), numpy.array(p["base"][1])
            poly = geom.polygon(pts * (numpy.array((w, h)) / numpy.maximum(size, 1e-6)))
        return poly.moved(float(p["x"]), float(p["y"]))

    def _sketchEdit(self, sk):
        topo = self._topo(sk["part"]) if sk["part"] is not None else None
        through = self._opts["through"] and sk["op"] == "cut" and topo is not None
        return topo, geom.sketch(topo, sk["frame"], self._polygon(sk), self._opts["depth"], sk["op"], through=through)

    def _params(self, sk):
        fr = sk["frame"]
        return {"frame": [list(map(float, v)) for v in (fr.o, fr.x, fr.y, fr.n)],
                "shape": self._opts["shape"], "r": float(self._opts["r"]), "depth": float(self._opts["depth"]),
                "through": bool(self._opts["through"]), "op": sk["op"], "base": sk["base"],
                "w": float(sk["w"]), "h": float(sk["h"]), "x": float(sk["x"]), "y": float(sk["y"])}

    @staticmethod
    def _volumeFrame(node):
        """(frame, params) where a volume's sketch lies now; None if it has none or was scaled since."""
        p = node.callDecoration("getCaddyParams")
        if not p or "matrix" not in p:
            return None
        delta = cs.matrix_of(node) @ numpy.linalg.inv(numpy.array(p["matrix"]))
        turn = delta[:3, :3]
        if not numpy.allclose(turn.T @ turn, numpy.identity(3), atol=1e-4):
            return None
        o, x, y, n = (numpy.array(v) for v in p["frame"])
        return geom.Frame(turn @ o + delta[:3, 3], turn @ x, turn @ y, turn @ n), p

    def _loadVolume(self):
        """A selected Cura Caddy volume can be edited again (if it was only moved or turned since)."""
        node = self._selected()
        p = node.callDecoration("getCaddyParams") if node is not None else None
        if not p or "matrix" not in p:
            return
        got = self._volumeFrame(node)
        if got is None:
            self._note = "This volume was scaled since it was drawn, so its sketch numbers are gone."
            return
        frame = got[0]
        parent = node.getParent()
        part = parent if parent is not None and parent.getMeshData() is not None else None
        region = geom.region_on(self._topo(part), frame, (p["x"], p["y"])) if part is not None else None
        sk = self._newSketch(frame, part, region, skip=node)
        sk.update({k: p[k] for k in ("w", "h", "x", "y", "base")})
        sk.update({"op": p["op"], "valid": True, "editing": node})
        self._opts.update({k: p[k] for k in ("shape", "r", "depth", "through")})
        self._sk = sk

    def _volumeState(self, sk, topo, edit):
        node = sk["editing"]
        parent = node.getParent()
        pm = cs.matrix_of(parent) if parent.getMeshData() is not None else numpy.identity(4)
        v, f = cs.to_local(pm, *edit.tool)
        state = self._childState(v, f, None)
        params = self._params(sk)
        params["matrix"] = (pm @ state.transform).tolist()
        state.params = params
        return state

    def _updateVolume(self):
        sk = self._sk
        try:
            topo, edit = self._sketchEdit(sk)
        except geom.GeomError as exc:
            self._fail(exc.args[0])
            return
        node = sk["editing"]
        self._push([cs.SetMeshOperation(node, cs.NodeState.of(node), self._volumeState(sk, topo, edit))])
        self._error = ""
        self._changed()

    def _addVolume(self, name, edit, part, params):
        v, f = edit.tool
        cut = edit.op == "cut" and part is not None
        node = cs.new_volume(name, v, f, part, cut, params)
        if params:
            pm = cs.matrix_of(part) if part is not None else numpy.identity(4)
            params["matrix"] = (pm @ numpy.array(node.getLocalTransformation().getData())).tolist()
        parent = part if part is not None else self._controller.getScene().getRoot()
        self._push([AddSceneNodeOperation(node, parent)])
        self._controller.getScene().sceneChanged.emit(node)
        return node

    def apply(self):
        """The Apply button, or Enter."""
        try:
            if self._mode == "sketch":
                self._applySketch()
            elif self._mode == "pushpull":
                self._applyPushPull()
            elif self._mode == "edge":
                self._applyEdge()
            elif self._mode == "plane":
                self._applyPlane()
        except geom.GeomError as exc:
            self._fail(exc.args[0])

    def _enter(self):
        sk = self._sk
        if self._mode == "sketch" and sk is not None and self._opts["shape"] == "poly" and not sk["valid"]:
            self._closePoly()
        else:
            self.apply()

    def wantsKeys(self):
        return self._active and self._mode == "sketch" and self._sk is not None and self._sk["valid"] and self._drag is None

    def key(self, key):
        """Tab and E while a sketch is finished; True if it was for us."""
        if not self.wantsKeys():
            return False
        if key == Qt.Key.Key_E:
            self.extrude()
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self._panel.focusField("next" if key == Qt.Key.Key_Tab else "previous")
        else:
            return False
        return True

    def extrude(self):
        """E: tip the view so the depth can be seen, and type it. Enter applies."""
        if self._sk is None or not self._sk["valid"]:
            return
        if self._handle.faceOn(self._sk["frame"].n):
            self.command("view=3d")
        self._opts["through"] = False
        self._changed()
        self._panel.focusField("depth")

    def cancel(self):
        if self._drag is not None:
            self._abortDrag()
        self._hover = self._mark = None
        if self._pick_ref:                       # Esc only leaves the picking
            self._pick_ref = False
            self._changed()
            return
        if self._mode == "plane" or self._sk is None and self._pp is None and self._edge is None and not self._new_body:
            self._closePlane()
        self._turnBack()
        self._sk = self._pp = self._edge = None
        self._new_body = False
        self._error = self._note = ""
        self._changed()

    def _closePlane(self):
        """The whole part again, and out of Plane mode."""
        self._opts["section"] = False
        self._plane = None
        self._clearSection()
        if self._mode == "plane":
            self._mode = "resize"

    def windowClosed(self):
        """The way to close the cut view is in the window, so it can't stay open without it."""
        if self._opts["section"] or self._plane is not None:
            self._closePlane()
            self._changed()

    def _applySketch(self):
        sk = self._sk
        if sk is None or not sk["valid"]:
            return
        topo, edit = self._sketchEdit(sk)
        fuse = self._opts["fuse"] and sk["part"] is not None
        if sk["editing"] is not None:
            if fuse:
                self._fuse(sk["part"], [sk["editing"]])
            return
        name = "Caddy %s" % ("body" if sk["part"] is None else ("cut" if sk["op"] == "cut" else "add"))
        part, params = sk["part"], self._params(sk)
        names = geom.side_names(sk["frame"])
        dims = dict(zip(names, (round(float(v[0]), 3) for v in (self._dims(sk) or {}).values())))

        def live(note=""):
            self._addVolume(name, edit, part, params)
            self._turnBack()
            self._sk, self._new_body = None, False
            self._note = note or ("Added a new body." if part is None else
                                  "Live volume added. Select it to edit it." +
                                  (" (Fuse gives a stronger joint.)" if edit.op == "join" else ""))
            self._changed()

        if not fuse:
            live()
            return

        on = sk["on"]                               # drawn on a live volume: that one is fused with it
        edits, what, extra = [edit], [], []
        if on is not None:
            edits, what, extra = self._volumeEdits([on]) + [edit], [self._fuseEntry(on)], [RemoveSceneNodeOperation(on)]

        def done(result):
            if on is not None:
                self._select(part)
            self._commit(part, result[0], result[1], topo, extra, what + [dict(params, do="sketch", text=edit.label, dims=dims)])
            self._turnBack()
            self._sk = None
            self._note = "%s, fused." % edit.label
            self._changed()
        self._run(len(topo.F), lambda: geom.boolean(topo, edits), done,
                  lambda: live("%s, so this is a live volume instead." % self._whyLive()))

    @staticmethod
    def _noted(node, v, f, back, what, cad=None, turn=None):
        """The part's notes after an edit. v, f: the new mesh in the scene; back: from there to its new coordinates."""
        was = cs.part_of(node) or cs.Part(None, (), "")
        m = cs.matrix_of(node)
        try:
            if cad is None and was.cad is not None:
                cad = cadnotes.carried(cadnotes.moved(was.cad, m), *cs.world_mesh(node), v, f)
            cad = cadnotes.moved(cad, back)
        except Exception:                   # the notes are an extra: the edit itself still goes ahead
            Logger.logException("w", "Cura Caddy: lost track of the CAD faces")
            cad = None

        before = [cadnotes.moved_entry(e, m) for e in was.log]
        if turn is not None:                # cut in two: only what lies in this half, where the half went
            before = [cadnotes.moved_entry(e, turn[0]) if "frame" not in e or turn[1](e) else
                      {k: x for k, x in e.items() if k != "frame"} for e in before]
        log = [cadnotes.moved_entry(e, back) for e in before + list(what)]
        return cs.Part(cad, tuple(log[-200:]), was.source)

    def _commit(self, node, v, f, topo, extra=(), what=(), cad=None, turn=None):
        """Give a part a new mesh (world coordinates), as one undo step."""
        data, m = topo.source
        if node.getMeshData() is not data or cs.matrix_of(node).tobytes() != m:        # undone, moved or replaced while a big job ran
            raise geom.GeomError("The model changed while that was being worked out, so nothing was changed.")
        old = cs.NodeState.of(node)
        on_root = node.getParent().getMeshData() is None
        move = self._plateMove(topo.V[:, 1].min(), v[:, 1].min()) if on_root else (0.0, 0.0, 0.0)
        vl, fl = cs.to_local(cs.matrix_of(node), v, f)
        mesh, local, c = cs.recentred(node, vl, fl, move)
        params = None if old.params is None else {}
        off = numpy.identity(4)
        off[:3, 3] = -c
        part = self._noted(node, v, f, off @ numpy.linalg.inv(cs.matrix_of(node)), what, cad, turn)
        ops = list(extra) + [cs.SetMeshOperation(node, old, cs.NodeState(mesh, local, params, part))]
        removed = [o._node for o in extra if isinstance(o, RemoveSceneNodeOperation)]
        shift = numpy.identity(4)
        shift[:3, 3] = -c
        for kid in node.getChildren():
            if kid.getMeshData() is not None and kid not in removed:
                state = cs.NodeState.of(kid)
                ops.append(cs.SetMeshOperation(kid, state,
                                               cs.NodeState(state.mesh, shift @ state.transform, state.params, state.part)))
        self._push(ops)

    def _run(self, triangles, compute, done, not_solid=None):
        """compute() now, or in a background job for big meshes."""
        def finish(result, exc):
            self._busy = False
            if type(exc).__name__ == "ManifoldError":     # inconsistent winding: treat as not solid
                exc = geom.NotSolid("This model has gaps or overlapping surfaces, so it can't be fused.")
            try:
                if exc is None:
                    done(result)
                elif isinstance(exc, geom.NotSolid) and not_solid is not None:
                    not_solid()
                    self._message(self._note or str(exc.args[0]))
                elif isinstance(exc, geom.GeomError):
                    self._fail(exc.args[0])
                else:
                    Logger.log("e", "Cura Caddy: %s", repr(exc))
                    self._fail("Something went wrong; nothing was changed. See cura.log.")
            except geom.GeomError as error:
                Logger.log("w", "Cura Caddy: not done: %s", error.args[0])
                self._fail(error.args[0])

        if vendor_loader.problem() is not None:
            finish(None, geom.NotSolid(vendor_loader.problem()))
            return
        self._error = ""
        if triangles <= HEAVY:
            try:
                result = compute()
            except Exception as exc:
                finish(None, exc)
                return
            finish(result, None)
            return
        self._busy = True
        self._changed()
        job = _Work(compute)
        message = Message("Working on a big model...", title="Cura Caddy", lifetime=0, dismissable=False, progress=-1)
        message.show()

        def arrived(j):
            message.hide()
            if self._active:
                finish(j.getResult(), j.exception)
            self._busy = False
        job.finished.connect(arrived)
        self._job, self._job_callback = job, arrived
        job.start()

    def _select(self, node):
        """Without treating it as a click of the user's."""
        own, self._own = self._own, True
        try:
            Selection.clear()
            Selection.add(node)
        finally:
            self._own = own

    def _fuseEntry(self, volume):
        got = self._volumeFrame(volume)
        entry = {"do": "fuse", "op": "cut" if cs.is_cut(volume) else "join", "text": volume.getName()}
        if got is not None:
            fr, p = got
            entry.update({k: p[k] for k in p if k != "matrix"})
            entry["frame"] = [list(map(float, k)) for k in (fr.o, fr.x, fr.y, fr.n)]
        return entry

    def _fuse(self, part, volumes):
        topo = self._topo(part)
        edits, what = [], []
        for v in volumes:
            what.append(self._fuseEntry(v))
            solid = geom.Topo(*cs.world_mesh(v))      # welded: the boolean needs shared vertices
            edits.append(geom.Edit("cut" if cs.is_cut(v) else "join", (solid.V, solid.F), v.getName()))

        def done(result):
            if Selection.getSelectedObject(0) in volumes:
                self._select(part)
            self._commit(part, result[0], result[1], topo, [RemoveSceneNodeOperation(v) for v in volumes], what)
            self._sk = None
            self._note = "Fused %d volume%s." % (len(volumes), "" if len(volumes) == 1 else "s")
            self._changed()
        self._run(len(topo.F), lambda: geom.boolean(topo, edits), done)

    def fuseAll(self):
        part = self._part()
        if part is None:
            return
        volumes = cs.live_volumes(part)
        if volumes:
            try:
                self._fuse(part, volumes)
            except geom.GeomError as exc:
                self._fail(exc.args[0])

    def _startDepth(self, x, y):
        base, direction = self._depthArrow(self._sk)
        t0 = self._lineParam(x, y, base, direction)
        if t0 is not None:
            self._drag = {"type": "depth", "point": base, "dir": direction, "t0": t0, "start": self._opts["depth"]}
            self._opts["through"] = False

    def _moveDepth(self, x, y):
        d = self._drag
        t = self._lineParam(x, y, d["point"], d["dir"])
        if t is not None:
            self._opts["depth"] = max(self._snap(d["start"] + t - d["t0"]), 0.1)
            self._tool_hint = "depth %s mm" % _fmt(self._opts["depth"])

    def _depth(self, sk):
        if self._opts["through"] and sk["op"] == "cut" and sk["part"] is not None:
            topo = self._topo(sk["part"])
            return -float(((topo.V - sk["frame"].o) @ sk["frame"].n).min())
        return float(self._opts["depth"])

    def _depthArrow(self, sk):
        sign = -1.0 if sk["op"] == "cut" else 1.0
        base = sk["frame"].to3d((sk["x"], sk["y"]), sign * self._depth(sk))[0]
        return base, sk["frame"].n * sign

    # ================================================================ push/pull and edge
    def _pick(self, x, y):
        node = self._selected()
        if node is None or node.getMeshData() is None or self._picked(x, y) is not None:
            return
        topo = self._topo(node)
        self._error = self._note = ""
        if self._mode == "plane" and self._inPreview():
            return
        hit = self._hit(topo, x, y)
        if hit is None:
            return
        if self._mode == "plane":
            self._planeFromFace(geom.region_at(topo, hit[0]))
            return
        if self._mode == "pushpull":
            self._pp = None
            region = geom.region_at(topo, hit[0])
            if region.kind == "other":
                self._fail("That face is curved. Push/Pull works on flat faces, holes and round posts.")
                return
            if region.kind == "cylinder" and not region.full:
                self._fail("That is a rounded edge, not a full hole or post, so it has no diameter to change.")
                return
            if region.kind == "cylinder":
                view = self._ray(x, y)[1]
                direction = numpy.cross(region.axis, view)
                if numpy.linalg.norm(direction) < 1e-3:
                    direction = numpy.cross(region.axis, (1.0, 0.3, 0.2))
                direction /= numpy.linalg.norm(direction)
                base = region.origin + direction * region.radius
            else:
                frame = geom.frame_for(region)
                base, direction = frame.o, region.normal
            self._pp = {"node": node, "topo": topo, "region": region, "base": base, "dir": direction, "dist": 0.0}
        else:
            self._edge = {"node": node, "topo": topo, "point": hit[1], "tri": hit[0], "chain": None}
            self._findChain()
        self._changed()

    # ================================================================ plane: section view and cut
    def _hit(self, topo, x, y):
        """What the mouse is on, ignoring whatever the section view has taken away."""
        ray = self._ray(x, y)
        if self._shown is None:
            return topo.raycast(*ray)
        hit = topo.raycast_behind(*ray, self._planeNow())
        if hit == "cap":
            raise geom.GeomError("That is the cut face of the section view, not a real face of the part.")
        return hit

    def _inPreview(self):
        stage = self._controller.getActiveStage()
        return stage is not None and stage.getPluginId() == "PreviewStage"

    def _towardsCamera(self, normal):
        """Take away the side nearest you, so the cut can be seen."""
        eye, look = self._ray(0, 0)[0], self._plane["base"]
        self._plane["flip"] = float(normal @ (eye - look)) < 0

    def _setPos(self, value):
        spare = 40.0 if self._inPreview() else 0.0      # brim and support reach past the part
        self._plane["pos"] = min(max(value, -spare), self._plane["span"] + spare)

    def _startPlane(self, axis=None):
        """A plane through the middle of the part, square to X, Y or Z."""
        part = self._part()
        if part is None:
            self._plane = None
            return
        axis = axis or ("y" if self._inPreview() else "z")      # Preview has its layer slider for Z
        lo, hi = self._bounds(part)
        _n, i, sign = AXES["xyz".index(axis)]
        normal = numpy.zeros(3)
        normal[i] = sign
        base = (lo + hi) / 2
        base[i] = lo[i] if sign > 0 else hi[i]
        span = float(hi[i] - lo[i])
        self._plane = {"node": part, "axis": axis, "base": base, "normal": normal, "sign": 1.0, "pos": round(span / 2, 1),
                       "span": span, "a": 0.0, "b": 0.0, "flip": False}
        self._towardsCamera(normal)

    def _planeFromFace(self, region):
        if region.kind != "plane":
            self._fail("Click a flat face to line the plane up with it.")
            return
        depth = float(((region.origin - region.topo.V) @ region.normal).max())
        self._plane = {"node": self._part(), "axis": "face", "base": geom.frame_for(region).o, "normal": region.normal,
                       "sign": -1.0, "pos": min(1.0, round(depth / 2, 2)), "span": depth, "a": 0.0, "b": 0.0, "flip": False}
        self._changed()

    def _planeNow(self):
        p = self._plane
        point = p["base"] + p["normal"] * p["sign"] * p["pos"]
        n = geom.tilted(p["normal"], p["a"], p["b"]) if p["a"] or p["b"] else p["normal"]
        return geom.Plane(point, -n if p["flip"] else n)

    def _solidNow(self, part):
        """(topo, Manifold) of the part with its live volumes worked in; Manifold is None if it can't be."""
        volumes = cs.live_volumes(part)
        topo = self._topo(part)
        key = (part, topo, [(v.getMeshData(), cs.matrix_of(v).tobytes()) for v in volumes])
        old = self._solid
        if old is not None and old[0][0] is part and old[0][1] is topo and len(old[0][2]) == len(key[2]) \
                and all(a[0] is b[0] and a[1] == b[1] for a, b in zip(old[0][2], key[2])):
            return old[1], old[2]
        try:
            man = geom.fused(topo, self._volumeEdits(volumes))
        except geom.GeomError:
            man = None
        self._solid = (key, topo, man)
        return topo, man

    @staticmethod
    def _volumeEdits(volumes):
        return [geom.Edit("cut" if cs.is_cut(v) else "join", cs.world_mesh(v), v.getName()) for v in volumes]

    def _startPlaneDrag(self, x, y):
        p = self._plane
        direction = p["normal"] * p["sign"]
        point = p["base"] + direction * p["pos"]
        t0 = self._lineParam(x, y, point, direction)
        if t0 is not None:
            self._drag = {"type": "plane", "point": point, "dir": direction, "t0": t0, "start": p["pos"]}

    def _movePlane(self, x, y):
        d = self._drag
        t = self._lineParam(x, y, d["point"], d["dir"])
        if t is not None:
            self._setPos(self._snap(d["start"] + t - d["t0"]))
            self._tool_hint = "%s mm" % _fmt(self._plane["pos"])

    def _clearSection(self):
        self._shown = None
        self._section.clear()
        self._layers.clear()

    def _updateSection(self):
        """Bring the cut-open copy in line with the part, its volumes and the plane."""
        p = self._plane
        stage = self._controller.getActiveStage()
        if p is not None and self._opts["section"] and self._inPreview():
            if self._shown is not None or self._section.part is not None:
                self._shown = None
                self._section.clear()
            root = self._controller.getScene().getRoot()
            dragging = self._drag is not None and self._drag["type"] == "plane"
            if not (dragging and self._layers.isShowing() and self._layers.lines(root) > LINES):
                self._layers.show(root, self._planeNow())
            return
        self._layers.clear()
        resizing = self._drag is not None and self._drag["type"] == "resize"
        if p is None or not self._opts["section"] or resizing or p["node"].getParent() is None \
                or (stage is not None and stage.getPluginId() != "PrepareStage"):
            if self._shown is not None or self._section.part is not None:
                self._clearSection()
            return
        if self._shown is not None and self._drag is not None and self._drag["type"] == "plane" \
                and len(self._shown[0].F) > LIVE:
            return                              # big part: catch up when the mouse is let go
        topo, man = self._solidNow(p["node"])
        plane = self._planeNow()
        new = (topo, man, plane.off, tuple(plane.n))
        if self._shown is not None and all(a is b for a, b in zip(new[:2], self._shown[:2])) and new[2:] == self._shown[2:]:
            return
        v, f, cap = geom.section(man, plane) if man is not None else geom.section_open(topo, plane)
        if man is None and cs.live_volumes(p["node"]):
            self._note = "The model is not watertight, so the view shows it without its live volumes."
        self._section.show(self._controller.getScene().getRoot(), p["node"], v, f, cap)
        self._shown = new

    def _onStage(self):
        QTimer.singleShot(0, self._changed)

    def _onWrite(self, *args):
        """Saving takes a picture of the plate: the whole part has to be in it."""
        if self._inPreview():
            return                              # there the part itself is not hidden
        self._opts["section"] = False
        self._changed()

    def _onChildren(self, *args):
        self._section.rescue(self._controller.getScene().getRoot().getChildren())
        if self._active and self._opts["section"] and self._inPreview():
            QTimer.singleShot(0, self._changed)         # a new slice has arrived

    def _applyPlane(self):
        p = self._plane
        if p is None or self._inPreview():
            return
        node, plane, both = p["node"], self._planeNow(), self._opts["keep"] == "both"
        volumes = cs.live_volumes(node)
        topo, man = self._solidNow(node)
        if man is None:
            if both:
                raise geom.GeomError("%s, so it can't be split in two. Choose 'Shown side' to cut the rest away."
                                     % self._whyLive())
            lo, hi = topo.V @ plane.n - plane.off, None
            if lo.max() < 1e-3 or lo.min() > -1e-3:
                raise geom.GeomError("The plane misses the part. Move it until it crosses the model.")
            self._addVolume("Caddy cut", geom.beyond_plane(topo, plane), node, {})
            self._opts["section"] = False
            self._note = "%s, so this is a live cutting volume instead." % self._whyLive()
            self._changed()
            return

        def done(result):
            self._placeHalves(node, topo, plane, result, both, volumes)
        self._run(len(topo.F), lambda: geom.plane_cut(man, plane), done)

    def _placeHalves(self, node, topo, plane, halves, both, volumes):
        (v, f), (v2, f2) = halves
        was = cs.part_of(node) or cs.Part(None, (), "")
        what = {"do": "cut", "text": "Cut with a plane"}
        flat, flat2 = v, v2                 # where the halves were before they are laid down and moved apart
        world = cadnotes.moved(was.cad, cs.matrix_of(node))
        whole = cs.world_mesh(node)

        def faces(points, tris, now):
            """The CAD faces of a half, where that half ends up."""
            if world is None:
                return None
            return cadnotes.moved(cadnotes.carried(world, *whole, points, tris), went(points, now)[0])

        def went(points, now):
            """(how a half was laid down and moved, whether a sketch in the scene belongs to that half)"""
            fit = numpy.linalg.lstsq(numpy.c_[points, numpy.ones(len(points))], now, rcond=None)[0].T
            side = plane.side(points.mean(axis=0)) > 0

            def mine(e):
                loop = geom.Frame(*(numpy.array(k) for k in e["frame"])).to3d(self._outline(e).pts)
                return (plane.side(loop.mean(axis=0)) > 0) == side
            return numpy.r_[fit, [[0, 0, 0, 1]]], mine
        if self._opts["lay"]:
            v, v2 = geom.lay_flat(v, plane.n), geom.lay_flat(v2, -plane.n)
        centre = (topo.V.min(axis=0) + topo.V.max(axis=0)) / 2

        def settle(points):                 # on the plate, over the spot the part stood on
            c = (points.min(axis=0) + points.max(axis=0)) / 2
            return points + (centre[0] - c[0] if self._opts["lay"] else 0.0, -points[:, 1].min(),
                             centre[2] - c[2] if self._opts["lay"] else 0.0)
        v = settle(v)
        extra = [RemoveSceneNodeOperation(k) for k in volumes]
        if both:
            v2 = settle(v2)
            v2 = v2 + (self._besideShift(v, v2), 0.0, 0.0)
            twin = copy.deepcopy(node)
            for child in list(twin.getChildren()):
                twin.removeChild(child)
            twin.setVisible(True)
            twin.callDecoration("setBuildPlateNumber", node.callDecoration("getBuildPlateNumber"))
            twin.setName(node.getName() + " (other half)")
            twin.setTransformation(Matrix())
            state = self._childState(v2, f2, None if node.callDecoration("getCaddyParams") is None else {})
            back = numpy.linalg.inv(state.transform)
            state.part = self._noted(node, v2, f2, back, [what], faces(flat2, f2, v2), went(flat2, v2))
            cs.set_state(twin, state)
            extra.append(AddSceneNodeOperation(twin, self._controller.getScene().getRoot()))
        self._opts["section"] = False
        self._clearSection()
        self._commit(node, v, f, topo, extra, [what], faces(flat, f, v), went(flat, v))
        self._own = True
        try:                                # adding the second half must not move the selection
            Selection.clear()
            Selection.add(node)
        finally:
            self._own = False
        self._startPlane()
        self._note = "Cut in two; both halves are on the plate." if both else "Cut. The other side is gone."
        self._changed()

    def _besideShift(self, v, v2):
        """Move the second half clear of the first: right if there is room, else left."""
        width = v2[:, 0].max() - v2[:, 0].min()
        right, left = v[:, 0].max() + 5.0, v[:, 0].min() - 5.0
        stack = self._app.getGlobalContainerStack()
        half = float(stack.getProperty("machine_width", "value")) / 2 if stack else 1e9
        if right + width > half and left - width >= -half:
            return left - v2[:, 0].max()
        return right - v2[:, 0].min()

    def _findChain(self):
        e = self._edge
        if e is None:
            return
        try:
            e["chain"] = geom.chain_at(e["topo"], e["point"], self._opts["whole"], tri=e["tri"])
            self._error = ""
        except geom.GeomError as exc:
            e["chain"] = None
            self._error = exc.args[0]

    def _startPushPull(self, x, y):
        pp = self._pp
        t0 = self._lineParam(x, y, pp["base"], pp["dir"])
        if t0 is not None:
            self._drag = {"type": "pushpull", "t0": t0, "start": pp["dist"]}

    def _movePushPull(self, x, y):
        pp, d = self._pp, self._drag
        t = self._lineParam(x, y, pp["base"], pp["dir"])
        if t is None:
            return
        dist = d["start"] + t - d["t0"]
        if pp["region"].kind == "cylinder":
            diameter = max(self._snap(2 * (pp["region"].radius + dist)), 0.2)
            pp["dist"] = diameter / 2 - pp["region"].radius
            self._tool_hint = "\u00d8 %s mm" % _fmt(diameter)
        else:
            pp["dist"] = self._snap(dist)
            self._tool_hint = "%s mm" % _fmt(pp["dist"])

    @staticmethod
    def _whyLive():
        return "Fusing is off on this computer" if vendor_loader.problem() else "The model is not watertight"

    def _editMesh(self, node, topo, edit, after, what):
        """Fuse an edit into a part; a part that is not watertight gets a live volume instead."""
        def done(result):
            self._commit(node, result[0], result[1], topo, what=[dict(what, text=edit.label)])
            after()
            self._note = "%s." % edit.label
            self._changed()

        def live():
            self._addVolume("Caddy %s" % ("cut" if edit.op == "cut" else "add"), edit, node, {})
            after()
            self._note = "%s, so this is a live %s volume instead." % \
                         (self._whyLive(), "cutting" if edit.op == "cut" else "added")
            self._changed()
        self._run(len(topo.F), lambda: edit.apply(topo), done, live)

    def _applyPushPull(self):
        pp = self._pp
        if pp is None:
            return
        region = pp["region"]
        if region.kind == "cylinder":
            edit = geom.resize_cylinder(pp["topo"], region, 2 * (region.radius + pp["dist"]))
        else:
            edit = geom.push_pull(pp["topo"], region, pp["dist"])

        def after():
            self._pp = None
        self._editMesh(pp["node"], pp["topo"], edit, after,
                       {"do": "hole" if region.kind == "cylinder" else "pushpull", "by": round(float(pp["dist"]), 4)})

    def _applyEdge(self):
        e = self._edge
        if e is None or e["chain"] is None:
            return
        edit = geom.blend(e["topo"], e["chain"], self._opts["size"], self._opts["kind"])

        def after():
            self._edge = None
        self._editMesh(e["node"], e["topo"], edit, after, {"do": self._opts["kind"], "size": float(self._opts["size"])})

    # ================================================================ drawing
    def _draw(self):
        if not self._active:
            return
        try:
            self._updateSection()
            self._drawUnsafe()
        except geom.GeomError:
            self._handle.clearAll()
        except Exception:
            Logger.logException("w", "Cura Caddy: could not draw the overlay")
            self._handle.clearAll()

    def _clip(self, uv):
        """Triangle corners filling an outline; remembered, because it doesn't change while a shape is dragged."""
        if self._opts["shape"] != "poly":            # these all bulge outwards: a fan will do
            i = numpy.arange(1, len(uv) - 1)
            return numpy.stack([numpy.zeros_like(i), i, i + 1], axis=1).reshape(-1)
        key = numpy.round(uv - uv[0], 4).tobytes()
        if key not in self._clips:
            self._clips = {key: numpy.array(geom.earclip(uv)).reshape(-1)}
        return self._clips[key]

    def _drawGhosts(self, sk, lines):
        """Fused sketches, faintly: in the plane being drawn on, or where they were drawn when there is none yet."""
        h = self._handle
        node = sk["part"] if sk is not None else self._part()
        if node is None:
            return
        for loop, n, kid in self._alongside(node):
            if kid is not None:
                continue
            if sk is None:
                lines.append((loop + n * 0.08, h.GHOST, True, 0.6))
            elif abs(n @ sk["frame"].n) > 0.9999:
                fr = sk["frame"]
                lines.append((fr.to3d(fr.to2d(loop), 0.08), h.GHOST, True, 0.6))

    def _drawSnaps(self, sk, marks, lines):
        """Small crosses on every centre, and the thing the mouse has snapped to."""
        h, fr = self._handle, sk["frame"]
        if self._opts["snap"] and (not sk["valid"] or self._drag is not None or self._pick_ref):
            for c, _r, _name in sk["features"].centres[:60]:
                marks.append(("dot", fr.to3d(c, 0.12)[0], fr.x, fr.y, h.PINK, 1.6))
        m = self._mark
        if m is not None:
            marks.append((m["kind"], fr.to3d(m["uv"], 0.15)[0], fr.x, fr.y, h.PINK, 2.4))
            lines += [(fr.to3d(l, 0.12), h.PINK, False, 0.6) for l in m["lines"] if numpy.linalg.norm(l[0] - l[1]) > 1e-3]

    def _drawUnsafe(self):
        h, w = self._handle, CaddyHandle.ExtraWidgets
        arrows, lines, canvas, centre = [], [], None, None
        marks, labels, fills, facing = [], [], [], None
        node = self._selected()
        if node is not None and node.getMeshData() is not None:
            lo, hi = self._bounds(node)
            centre = (lo + hi) / 2
        if self._mode == "resize" and centre is not None:
            for axis in range(3):
                for side in (-1, 1):
                    base = centre.copy()
                    base[axis] = hi[axis] if side > 0 else lo[axis]
                    direction = numpy.zeros(3)
                    direction[axis] = side
                    widget = w.XMin + axis * 2 + (side > 0)
                    arrows.append((widget, base, direction, h.axisColour(axis)))
            corners = numpy.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                                   for z in (lo[2], hi[2])])
            for a, b in ((0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)):
                lines.append(((corners[a], corners[b]), h.GREY, False, 0.45))
        elif self._mode == "sketch":
            sk = self._sk
            if sk is None and self._new_body:
                canvas = self._plateFrame().to3d([(-500, -500), (500, -500), (500, 500), (-500, 500)])
                centre = numpy.zeros(3)
            self._drawGhosts(sk or self._hover, lines)
            if sk is None and self._hover is not None:
                self._drawSnaps(self._hover, marks, lines)
                lines += [(l + self._hover["frame"].n * 0.06, h.BLUE, True, 0.5) for l in self._hover["region"].loops]
            if sk is not None:
                self._drawSnaps(sk, marks, lines)
                fr = sk["frame"]
                centre = fr.o if centre is None else centre
                lift = 0.06
                flat = h.faceOn(fr.n)
                drawing = flat or (self._drag is not None and self._drag["type"] in ("draw", "move", "size"))
                facing = fr.n
                if sk["region"] is not None:
                    topo = sk["region"].topo
                    fills.append((topo.V[topo.F[sk["region"].tris]] + fr.n * lift, h.PAPER))
                    lines += [(l + fr.n * lift, h.BLUE, True, 0.7) for l in sk["region"].loops]
                if sk["editing"] is None:
                    canvas = fr.to3d([(-500, -500), (500, -500), (500, 500), (-500, 500)])
                elif sk["valid"]:                   # just round the shape: Cura deselects on a click beside the part
                    m = 5.0 * h.unitSize()
                    (a, b), (c, d) = self._polygon(sk).pts.min(axis=0) - m, self._polygon(sk).pts.max(axis=0) + m
                    canvas = fr.to3d([(a, b), (c, b), (c, d), (a, d)])
                colour = h.CUT if sk["op"] == "cut" else h.JOIN
                if sk["valid"]:
                    uv = self._polygon(sk).pts
                    depth = self._depth(sk) * (-1 if sk["op"] == "cut" else 1)
                    top = fr.to3d(uv, lift)
                    fills.append((top[self._clip(uv)], colour[:3] + (0.3,)))
                    lines.append((top, colour, True, 1.4))
                    if self._opts["shape"] not in ("circle", "hex"):       # corners to size it by
                        low, high, a = uv.min(axis=0), uv.max(axis=0), 1.3 * h.unitSize()
                        for c in ((low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])):
                            box = [(c[0] + i * a, c[1] + j * a) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                            lines.append((fr.to3d(box, 2 * lift), colour, True, 0.8))
                    if not drawing:                 # the depth, only where it can be made out
                        tip = fr.to3d(uv, depth)
                        lines.append((tip, colour, True, 0.6))
                        for i in range(0, len(uv), max(1, len(uv) // 6)):
                            lines.append(((top[i], tip[i]), colour, False, 0.4))
                        base, direction = self._depthArrow(sk)
                        arrows.append((w.Arrow, base, direction, colour))
                    dims = self._dimLines(sk)
                    for a, b, d in dims:
                        p, q = fr.to3d((a, b), 2 * lift)
                        along = (q - p) / numpy.linalg.norm(q - p)
                        lines.append(((p, q), h.PINK, False, 0.7))
                        tick = numpy.cross(fr.n, along) * 1.6 * h.unitSize()
                        lines += [((e - tick, e + tick), h.PINK, False, 0.7) for e in (p, q)]
                        labels.append((p, _fmt(abs(d)), -along, h.PINK))
                    if drawing:                     # its own size, on the sides without a distance
                        low, high = uv.min(axis=0), uv.max(axis=0)
                        mid = (low + high) / 2
                        for i in (0, 1) if self._opts["shape"] not in ("circle", "hex") else (1,):
                            taken = [a[i] for a, b, _d in dims if abs(a[1 - i] - b[1 - i]) < 1e-6]
                            up = not taken or taken[0] < mid[i]
                            at = mid.copy()
                            at[i] = high[i] if up else low[i]
                            axis = fr.x if i == 0 else fr.y
                            size = sk["w"] if i == 1 else sk["h"]
                            labels.append((fr.to3d(at, 2 * lift)[0], _fmt(size), axis if up else -axis, colour))
                elif sk["points"]:
                    pts = fr.to3d(numpy.array(sk["points"]), lift)
                    lines.append((pts, colour, False, 1.0))
                    for p in pts:
                        lines.append(((p - fr.x * 0.6, p + fr.x * 0.6), colour, False, 2.0))
        elif self._mode == "pushpull" and self._pp is not None:
            pp = self._pp
            region, dist = pp["region"], pp["dist"]
            colour = h.GREEN if dist > 0 else (h.ORANGE if dist < 0 else h.BLUE)
            lines += [(l, h.BLUE, True, 1.0) for l in region.loops]
            for loop in region.loops:
                if dist:
                    if region.kind == "cylinder":
                        rel = loop - region.origin
                        radial = rel - numpy.outer(rel @ region.axis, region.axis)
                        radial /= numpy.maximum(numpy.linalg.norm(radial, axis=1), 1e-9)[:, None]
                        moved = loop + radial * dist
                    else:
                        moved = loop + region.normal * dist
                    lines.append((moved, colour, True, 1.0))
                    for i in range(0, len(loop), max(1, len(loop) // 6)):
                        lines.append(((loop[i], moved[i]), colour, False, 0.5))
            arrows.append((w.Arrow, pp["base"] + pp["dir"] * dist, pp["dir"], colour))
        elif self._mode == "plane" and self._plane is not None and centre is not None:
            p, plane = self._plane, self._planeNow()
            x, y, _n = geom._basis(plane.n)
            corners = numpy.array([[a, b, c] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])])
            u, v = (corners - plane.point) @ x, (corners - plane.point) @ y
            m = 4.0 * h.unitSize()
            ring = [plane.point + x * a + y * b for a, b in ((u.min() - m, v.min() - m), (u.max() + m, v.min() - m),
                                                            (u.max() + m, v.max() + m), (u.min() - m, v.max() + m))]
            lines.append((ring, h.ORANGE, True, 1.0))
            arrows.append((w.Arrow, plane.point, p["normal"] * p["sign"], h.ORANGE))
        elif self._mode == "edge" and self._edge is not None and self._edge["chain"] is not None:
            chain = self._edge["chain"]
            lines.append((chain.points, h.ORANGE, chain.closed, 1.6))
        h.show(arrows, lines, canvas, centre, marks, labels, fills, facing)

    # ================================================================ panel commands
    def command(self, text):
        """Called from the panel with "name=value"."""
        name, _, value = str(text).partition("=")
        o = self._opts
        try:
            number = float(value.replace(",", "."))
        except ValueError:
            number = None
        flag = value == "true"
        self._error = self._note = ""
        try:
            if name == "turn":
                self._app.getPreferences().setValue(TURN_PREF, flag)
            elif name == "stepDetail" and value in ("normal", "fine"):
                self._app.getPreferences().setValue("cura_caddy/step_quality", value)
            elif name == "notes":
                self._app.getPreferences().setValue(NOTES_PREF, flag)
            elif name == "ghosts":
                self._app.getPreferences().setValue(GHOST_PREF, flag)
                self._lined = self._hover = self._mark = None
            elif name == "revive":
                self.revive()
                return
            elif name == "export3mf":
                self.export3mf()
            elif name == "enter":
                self._enter()
                return
            elif name == "extrude":
                self.extrude()
                return
            elif name == "view" and self._sk is not None:
                if value == "flat":
                    self._turnTo(self._sk)
                elif self._view is not None:
                    self._turnBack()
                else:                               # it was drawn looking straight on: step to one side
                    fr, (_pos, origin, zoom) = self._sk["frame"], self._look()
                    way = fr.n * 1.0 + fr.x * 0.7 - fr.y * 0.7
                    far = numpy.linalg.norm(_pos - origin)
                    self._startTurn((origin + way / numpy.linalg.norm(way) * far, origin, zoom))
            elif name == "mode":
                self._turnBack()
                self._mode = value
                self._hover = self._mark = None
                self._pick_ref = False
                self._sk = self._pp = self._edge = None
                self._new_body = False
                if value == "sketch":
                    self._loadVolume()
                elif value == "plane":
                    if self._plane is None or self._plane["node"] is not self._part():
                        self._startPlane()
                    o["section"] = self._plane is not None
            elif name in ("stretch", "proportional", "through", "fuse", "section", "lay"):
                o[name] = flag
                if name == "stretch" and flag:
                    node = self._selected()
                    if node is not None and node.getMeshData() is not None:
                        v, f = cs.world_mesh(node)
                        bad = [a for a, i, _d in AXES if geom.stretch_gap(v, f, i) is None]
                        if bad:
                            self._note = "No plain section to stretch along %s: use Scale for that." % \
                                         ", ".join(bad).upper()
                if name in ("through", "fuse") and self._sk and self._sk["editing"] is not None and name == "through":
                    self._updateVolume()
            elif name in ("anchorX", "anchorY", "anchorZ") and number is not None:
                o["anchor"][name[-1].lower()] = int(number)
            elif name in ("sizeX", "sizeY", "sizeZ") and number is not None:
                self.setSize(name[-1].lower(), number)
            elif name == "shape":
                o["shape"], o["toCentre"] = value, None
                if self._sk is not None:
                    if value == "poly" or self._sk["base"] is None and not self._sk["valid"]:
                        self._sk.update({"points": [], "base": None, "valid": False})
                    elif value in ("circle", "hex"):
                        self._sk["h"] = self._sk["w"]
                    if self._sk["editing"] is not None and self._sk["valid"]:
                        self._updateVolume()
            elif name == "kind":
                o["kind"] = value
            elif name == "whole":
                o["whole"] = flag
                self._findChain()
            elif name == "size" and number is not None:
                o["size"] = max(number, 0.05)
            elif name in ("w", "h", "x", "y", "r", "depth") and number is not None and self._sk is not None:
                sk = self._sk
                if name == "r":
                    o["r"] = max(number, 0.0)
                elif name == "depth":
                    o["depth"] = max(number, 0.1)
                    o["through"] = False
                else:
                    sk[name] = max(number, 0.2) if name in ("w", "h") else number
                    if name == "w" and o["shape"] in ("circle", "hex"):
                        sk["h"] = sk["w"]
                    if name in ("w", "h") and o["shape"] != "poly":
                        sk["valid"] = min(sk["w"], sk["h"]) >= 0.2
                if sk["editing"] is not None:
                    self._updateVolume()
            elif name == "snap":
                o["snap"] = flag
            elif name == "toCentre":
                o["toCentre"] = flag
            elif name == "pickRef" and self._sk is not None and self._sk["valid"]:
                self._pick_ref = not self._pick_ref
            elif name == "clearRef" and self._sk is not None:
                self._sk["ref"] = None
            elif name == "middle" and self._sk is not None and self._sk["valid"]:
                self._sk["x"], self._sk["y"] = self._sk["features"].centres[0][0]
                if self._sk["editing"] is not None:
                    self._updateVolume()
            elif name[:3] in ("dim", "ref") and number is not None and self._sk is not None and self._sk["valid"]:
                self._setDim(name, number)
                if self._sk["editing"] is not None:
                    self._updateVolume()
            elif name == "op" and self._sk is not None:
                self._sk["op"] = value
                if self._sk["editing"] is not None:
                    self._message("To change cut and add, delete the volume and draw it again.")
                    self._sk["op"] = "cut" if cs.is_cut(self._sk["editing"]) else "join"
            elif name == "dist" and number is not None and self._pp:
                self._pp["dist"] = number
            elif name == "diameter" and number is not None and self._pp and self._pp["region"].kind == "cylinder":
                self._pp["dist"] = max(number, 0.2) / 2 - self._pp["region"].radius
            elif name == "axis" and value in ("x", "y", "z"):
                self._startPlane(value)
            elif name == "keep":
                o["keep"] = value
            elif name == "pos" and number is not None and self._plane:
                self._setPos(number)
            elif name in ("tiltA", "tiltB") and number is not None and self._plane:
                self._plane[name[-1].lower()] = min(max(number, -80.0), 80.0)
            elif name == "flip" and self._plane:
                self._plane["flip"] = not self._plane["flip"]
            elif name == "newBody":
                self._new_body, self._sk = True, None
            elif name == "apply":
                self.apply()
                return
            elif name == "cancel":
                self.cancel()
                return
            elif name == "fuseAll":
                self.fuseAll()
                return
        except geom.GeomError as exc:
            self._error = exc.args[0]
        if self._edge is not None and self._edge["chain"] is None and not self._error:
            self._findChain()              # keep saying why there is no edge to apply to
        self._changed()


class _Work(Job):
    def __init__(self, compute) -> None:
        super().__init__()
        self._compute = compute
        self.exception = None

    def run(self) -> None:
        try:
            self.setResult(self._compute())
        except Exception as exc:
            self.exception = exc
