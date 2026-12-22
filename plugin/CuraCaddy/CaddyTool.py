# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The Cura Caddy tool: Resize, Sketch, Push/Pull and Edge, all in world millimetres.

Cura's scene is Y-up. The panel speaks like Cura does: X left-right, Y front-back, Z up.
"""
import copy
import html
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
from UM.Scene.Selection import Selection
from UM.Tool import Tool

from cura.CuraApplication import CuraApplication

from . import CaddyScene as cs
from . import geom, vendor_loader
from .CaddyHandle import CaddyHandle
from .SectionView import LayerSection, SectionView

HEAVY = 300000            # triangles: above this, work in a background job
LINES = 500000            # sliced lines: above this, the Preview section follows when you let go
LIVE = 60000              # above this, a dragged wall moves when you let go; the size still shows
AXES = (("x", 0, 1), ("y", 2, -1), ("z", 1, 1))   # panel axis, scene axis, direction
UP = numpy.array([0.0, 1.0, 0.0])


def _fmt(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


def _np(vector):
    return numpy.array([vector.x, vector.y, vector.z], dtype=numpy.float64)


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
        self._opts.update({"section": False, "keep": "both", "lay": False})
        self._last_move = 0.0
        self._pending_move = None
        self._move_timer = QTimer()
        self._move_timer.setSingleShot(True)
        self._move_timer.setInterval(50)
        self._move_timer.timeout.connect(self._flushMove)
        self.setExposedProperties("State", "ToolHint")
        if vendor_loader.problem() is None:
            import manifold3d
            geom.set_manifold(manifold3d)

    # ================================================================ state for the panel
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
        st["hint"] = self._hint(st)
        return st

    def _hint(self, st):
        m = self._mode
        if m == "resize":
            if not st["hasNode"]:
                return "Click a model to select it."
            return "Drag an arrow: only that wall moves. Or type a size."
        if m == "sketch":
            if st["editing"]:
                return "Editing a volume: change the numbers or drag the depth arrow."
            if not st["sketchFace"]:
                if st["newBody"]:
                    return "Draw on the build plate."
                return "Click a flat face to sketch on." if st["hasNode"] else \
                    "Draw on the empty build plate, or click a model."
            if st["shape"] == "poly" and not st["sketch"]:
                return "Click points. Click the first point or press Enter to close."
            if not st["sketch"]:
                return "Drag on the face to draw the shape."
            return "Adjust, then press Apply (or Enter). Esc cancels."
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
        if event.type == Event.MouseReleaseEvent and MouseEvent.LeftButton in event.buttons:
            start, self._press_at = self._press_at, None
            try:
                if self._drag is not None:
                    self._pending_move = (event.x, event.y)
                    self._flushMove()
                    self._finishDrag()
                    return True
                moved = start is not None and abs(start[0] - event.x) + abs(start[1] - event.y) > 0.01
                if not moved and not self._busy and self._mode in ("pushpull", "edge", "plane"):
                    self._pick(event.x, event.y)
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

    def _deactivate(self):
        if not self._active:
            return
        self._active = False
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
        self._sk = self._pp = self._edge = None
        self._new_body = False
        self._tool_hint = ""
        self._cache.clear()
        self._handle.clearAll()
        self._handle.setParent(None)
        self._handle.setEnabled(False)

    def _onSelection(self):
        if not self._active or self._own:
            return
        self._error = self._note = ""
        self._pp = self._edge = None
        part = self._part()
        if self._plane is not None and self._plane["node"] is not part:
            self._clearSection()
            self._plane = self._solid = None
        if self._plane is None and self._mode == "plane" and part is not None:
            self._startPlane()
            self._opts["section"] = True
        if not self._new_body:
            self._sk = None
            if self._mode == "sketch":
                self._loadVolume()
        self._changed()

    def _onStack(self):
        if not self._active or self._own:
            return
        self._pp = self._edge = None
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
        got = self._selection_pass.getIdAtPosition(x, y)
        return int(got) if got is not None and int(got) in self._widgets else None

    def _press(self, x, y):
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

    def _flushMove(self):
        self._move_timer.stop()
        if self._pending_move is None or self._drag is None:
            return
        x, y = self._pending_move
        self._pending_move = None
        self._last_move = time.monotonic()
        try:
            {"resize": self._moveResize, "draw": self._moveDraw, "depth": self._moveDepth,
             "pushpull": self._movePushPull, "plane": self._movePlane}[self._drag["type"]](x, y)
        except geom.GeomError as exc:
            self._error = exc.args[0]
        self._changed()

    def _finishDrag(self):
        drag, self._drag = self._drag, None
        self._tool_hint = ""
        if drag["type"] == "resize":
            try:
                if drag["result"] is not None:
                    self._commitResize(drag, drag["result"])
            finally:
                self.operationStopped.emit(self)
        elif drag["type"] == "draw":
            self._endDraw(drag)
        elif drag["type"] == "depth" and self._sk and self._sk["editing"] is not None:
            self._updateVolume()
        self._changed()

    def _abortDrag(self):
        drag, self._drag = self._drag, None
        if drag["type"] == "resize":
            cs.set_state(drag["node"], drag["old"])
            for kid, _v, _f, state in drag["kids"]:
                cs.set_state(kid, state)
            self.operationStopped.emit(self)
        self._tool_hint = ""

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
        ops = [cs.SetMeshOperation(node, data["old"], cs.NodeState(mesh, local, params))]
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

    def _newSketch(self, frame, part, region=None):
        specials = [numpy.zeros(2)]
        corner = numpy.zeros(2)
        if region is not None:
            uv = frame.to2d(region.verts)
            corner = uv.min(axis=0)
            hi = uv.max(axis=0)
            specials += [numpy.array((a, b)) for a in (corner[0], 0.0, hi[0]) for b in (corner[1], 0.0, hi[1])]
        return {"frame": frame, "part": part, "region": region, "corner": corner, "specials": specials,
                "w": 0.0, "h": 0.0, "x": 0.0, "y": 0.0, "points": [], "base": None, "valid": False,
                "editing": None, "op": "cut" if part is not None else "join"}

    def _uv(self, sk, point):
        uv = sk["frame"].to2d(point)[0]
        s = self._step()
        snapped = sk["corner"] + numpy.round((uv - sk["corner"]) / s) * s
        if not self._free():
            near = min(sk["specials"], key=lambda p: numpy.linalg.norm(p - uv))
            if numpy.linalg.norm(near - uv) < 1.2:
                snapped = near
        return snapped

    def _sketchPress(self, x, y):
        sk = self._sk
        if sk is not None and sk["editing"] is not None:
            return self._picked(x, y) is not None
        if sk is not None and self._opts["shape"] == "poly" and sk["points"] and not sk["valid"]:
            p = self._planeHit(x, y, sk["frame"])
            if p is not None:
                self._polyPoint(p)
            return True
        frame = region = part = None
        node = self._selected()
        if not self._new_body and node is not None and node.getMeshData() is not None:
            topo = self._topo(node)
            hit = self._hit(topo, x, y)
            if hit is not None:
                region = geom.region_at(topo, hit[0])
                if region.kind != "plane":
                    self._fail("Sketch needs a flat face. Use Push/Pull for holes and posts.")
                    return True
                frame = geom.frame_for(region, up_hint=(0, 0, -1) if abs(region.normal @ UP) > 0.7 else UP)
                part, point = node, hit[1]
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
        if same:
            new["op"] = sk["op"]
        self._sk = new
        self._error = ""
        if self._opts["shape"] == "poly":
            self._polyPoint(point)
        else:
            self._drag = {"type": "draw", "a": self._uv(new, point)}
        self._changed()
        return True

    def _moveDraw(self, x, y):
        sk, a = self._sk, self._drag["a"]
        p = self._planeHit(x, y, sk["frame"])
        if p is None:
            return
        c = self._uv(sk, p)
        d = c - a
        if self._opts["shape"] in ("circle", "hex"):
            size = self._snap(2 * float(numpy.linalg.norm(d)))
            sk["x"], sk["y"], sk["w"], sk["h"] = a[0], a[1], size, size
        else:
            sk["x"], sk["y"] = (a + c) / 2
            sk["w"], sk["h"] = numpy.abs(d)
        sk["valid"] = min(sk["w"], sk["h"]) >= 0.2
        self._tool_hint = "%s x %s mm" % (_fmt(sk["w"]), _fmt(sk["h"])) if self._opts["shape"] in ("rect", "slot") \
            else "\u00d8 %s mm" % _fmt(sk["w"])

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
        shape, w, h = self._opts["shape"], float(sk["w"]), float(sk["h"])
        if shape == "rect":
            poly = geom.rect(w, h, self._opts["r"])
        elif shape == "slot":
            poly = geom.rect(w, h, min(w, h) / 2)
        elif shape == "circle":
            poly = geom.circle(w)
        elif shape == "hex":
            poly = geom.ngon(6, w)
        else:
            if sk["base"] is None:
                raise geom.GeomError("Close the outline first.")
            pts, size = numpy.array(sk["base"][0]), numpy.array(sk["base"][1])
            poly = geom.polygon(pts * (numpy.array((w, h)) / numpy.maximum(size, 1e-6)))
        return poly.moved(float(sk["x"]), float(sk["y"]))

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

    def _loadVolume(self):
        """A selected Cura Caddy volume can be edited again (if it was only moved or turned since)."""
        node = self._selected()
        p = node.callDecoration("getCaddyParams") if node is not None else None
        if not p or "matrix" not in p:
            return
        delta = cs.matrix_of(node) @ numpy.linalg.inv(numpy.array(p["matrix"]))
        turn = delta[:3, :3]
        if not numpy.allclose(turn.T @ turn, numpy.identity(3), atol=1e-4):
            self._note = "This volume was scaled since it was drawn, so its sketch numbers are gone."
            return
        o, x, y, n = (numpy.array(v) for v in p["frame"])
        frame = geom.Frame(turn @ o + delta[:3, 3], turn @ x, turn @ y, turn @ n)
        parent = node.getParent()
        part = parent if parent is not None and parent.getMeshData() is not None else None
        sk = self._newSketch(frame, part)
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

    def cancel(self):
        if self._drag is not None:
            self._abortDrag()
        self._sk = self._pp = self._edge = None
        self._new_body = False
        self._error = self._note = ""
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

        def live(note=""):
            self._addVolume(name, edit, part, params)
            self._sk, self._new_body = None, False
            self._note = note or ("Added a new body." if part is None else
                                  "Live volume added. Select it to edit it." +
                                  (" (Fuse gives a stronger joint.)" if edit.op == "join" else ""))
            self._changed()

        if not fuse:
            live()
            return

        def done(result):
            self._commit(part, result[0], result[1], topo)
            self._sk = None
            self._note = "%s, fused." % edit.label
            self._changed()
        self._run(len(topo.F), lambda: edit.apply(topo), done,
                  lambda: live("%s, so this is a live volume instead." % self._whyLive()))

    def _commit(self, node, v, f, topo, extra=()):
        """Give a part a new mesh (world coordinates), as one undo step."""
        if self._topo(node) is not topo:        # undone, moved or replaced while a big job ran
            raise geom.GeomError("The model changed while that was being worked out, so nothing was changed.")
        old = cs.NodeState.of(node)
        on_root = node.getParent().getMeshData() is None
        move = self._plateMove(topo.V[:, 1].min(), v[:, 1].min()) if on_root else (0.0, 0.0, 0.0)
        vl, fl = cs.to_local(cs.matrix_of(node), v, f)
        mesh, local, c = cs.recentred(node, vl, fl, move)
        params = None if old.params is None else {}
        ops = list(extra) + [cs.SetMeshOperation(node, old, cs.NodeState(mesh, local, params))]
        removed = [o._node for o in extra if isinstance(o, RemoveSceneNodeOperation)]
        shift = numpy.identity(4)
        shift[:3, 3] = -c
        for kid in node.getChildren():
            if kid.getMeshData() is not None and kid not in removed:
                state = cs.NodeState.of(kid)
                ops.append(cs.SetMeshOperation(kid, state,
                                               cs.NodeState(state.mesh, shift @ state.transform, state.params)))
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

    def _fuse(self, part, volumes):
        topo = self._topo(part)
        edits = []
        for v in volumes:
            solid = geom.Topo(*cs.world_mesh(v))      # welded: the boolean needs shared vertices
            edits.append(geom.Edit("cut" if cs.is_cut(v) else "join", (solid.V, solid.F), v.getName()))

        def done(result):
            own = self._own
            self._own = True
            try:
                if Selection.getSelectedObject(0) in volumes:
                    Selection.clear()
                    Selection.add(part)
            finally:
                self._own = own
            self._commit(part, result[0], result[1], topo, [RemoveSceneNodeOperation(v) for v in volumes])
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
            cs.set_state(twin, state)
            extra.append(AddSceneNodeOperation(twin, self._controller.getScene().getRoot()))
        self._opts["section"] = False
        self._clearSection()
        self._commit(node, v, f, topo, extra)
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

    def _editMesh(self, node, topo, edit, after):
        """Fuse an edit into a part; a part that is not watertight gets a live volume instead."""
        def done(result):
            self._commit(node, result[0], result[1], topo)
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
        self._editMesh(pp["node"], pp["topo"], edit, after)

    def _applyEdge(self):
        e = self._edge
        if e is None or e["chain"] is None:
            return
        edit = geom.blend(e["topo"], e["chain"], self._opts["size"], self._opts["kind"])

        def after():
            self._edge = None
        self._editMesh(e["node"], e["topo"], edit, after)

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

    def _drawUnsafe(self):
        h, w = self._handle, CaddyHandle.ExtraWidgets
        arrows, lines, canvas, centre = [], [], None, None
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
            if sk is not None:
                fr = sk["frame"]
                centre = fr.o if centre is None else centre
                lift = 0.06
                if sk["region"] is not None:
                    lines += [(l + fr.n * lift, h.BLUE, True, 0.7) for l in sk["region"].loops]
                if sk["editing"] is None:
                    canvas = fr.to3d([(-500, -500), (500, -500), (500, 500), (-500, 500)])
                colour = h.ORANGE if sk["op"] == "cut" else h.GREEN
                if sk["valid"]:
                    uv = self._polygon(sk).pts
                    depth = self._depth(sk) * (-1 if sk["op"] == "cut" else 1)
                    top, tip = fr.to3d(uv, lift), fr.to3d(uv, depth)
                    lines += [(top, colour, True, 1.0), (tip, colour, True, 0.7)]
                    for i in range(0, len(uv), max(1, len(uv) // 6)):
                        lines.append(((top[i], tip[i]), colour, False, 0.5))
                    base, direction = self._depthArrow(sk)
                    arrows.append((w.Arrow, base, direction, colour))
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
        h.show(arrows, lines, canvas, centre)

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
            if name == "mode":
                self._mode = value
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
                o["shape"] = value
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
