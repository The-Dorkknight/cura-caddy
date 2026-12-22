# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Everything Cura Caddy draws on top of the scene: drag arrows, highlights and previews.

It is a ToolHandle, so it is never sliced, never part of a bounding box, and goes away with the tool.
"""
from enum import IntEnum

import numpy

from UM.Math.Vector import Vector
from UM.Mesh.MeshData import MeshData
from UM.Scene.ToolHandle import ToolHandle


def _unit(v):
    n = numpy.linalg.norm(v)
    return v / n if n > 1e-12 else v


_CUBE_V = numpy.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=float) * 0.5
_CUBE_F = numpy.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                       [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


class _Soup:
    def __init__(self) -> None:
        self.v, self.f, self.c, self.n = [], [], [], 0

    def add(self, v, f, rgba):
        self.v.append(v)
        self.f.append(f + self.n)
        self.c.append(numpy.tile(rgba, (len(v), 1)))
        self.n += len(v)

    def cube(self, centre, size, rgba):
        self.add(_CUBE_V * size + centre, _CUBE_F, rgba)

    def rod(self, a, b, radius, rgba):
        d = b - a
        if numpy.linalg.norm(d) < 1e-6:
            return
        d = _unit(d)
        u = _unit(numpy.cross(d, numpy.eye(3)[int(numpy.argmin(numpy.abs(d)))])) * radius
        w = numpy.cross(d, u)
        a, b = a - d * radius, b + d * radius
        v = numpy.array([a + u, a + w, a - u, a - w, b + u, b + w, b - u, b - w])
        f = []
        for i in range(4):
            j = (i + 1) % 4
            f += [[i, j, j + 4], [i, j + 4, i + 4]]
        self.add(v, numpy.array(f), rgba)

    def mesh(self):
        if not self.v:       # the renderer wants something: one point-sized triangle
            self.add(numpy.zeros((3, 3)), numpy.array([[0, 1, 2]]), numpy.array([0, 0, 0, 0.0]))
        return MeshData(vertices=numpy.concatenate(self.v).astype(numpy.float32),
                        indices=numpy.concatenate(self.f).astype(numpy.int32),
                        colors=numpy.concatenate(self.c).astype(numpy.float32))


class CaddyHandle(ToolHandle):
    class ExtraWidgets(IntEnum):
        XMin = 6
        XMax = 7
        YMin = 8
        YMax = 9
        ZMin = 10
        ZMax = 11
        Arrow = 12
        Canvas = 13

    BLUE = (0.05, 0.55, 0.95, 1.0)
    ORANGE = (0.98, 0.55, 0.05, 1.0)
    GREEN = (0.15, 0.68, 0.25, 1.0)
    GREY = (0.45, 0.45, 0.45, 1.0)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_scale = False
        self._arrows = []      # (widget, base point, direction, rgba)
        self._lines = []       # (points (k,3), rgba, closed, thickness)
        self._canvas = None    # 4 corners: catches clicks while a sketch is being drawn
        self._centre = numpy.zeros(3)
        self._dirty = True
        self._unit_size = 0.0

    def buildMesh(self):
        self._dirty = True

    def _onSelectionCenterChanged(self):
        pass                   # everything here is in world coordinates

    def axisColour(self, axis):
        c = (self._x_axis_color, self._y_axis_color, self._z_axis_color)[axis]
        return (c.r, c.g, c.b, 1.0) if c is not None else self.BLUE

    def show(self, arrows=(), lines=(), canvas=None, centre=None):
        self._arrows, self._lines, self._canvas = list(arrows), list(lines), canvas
        if centre is not None:
            self._centre = numpy.asarray(centre, dtype=float)
        self._dirty = True
        self._scene.sceneChanged.emit(self)

    def clearAll(self):
        self.show()

    def unitSize(self):
        camera = self._scene.getActiveCamera()
        if camera is None:
            return 1.0
        if camera.isPerspective():
            p = camera.getWorldPosition()
            return float(numpy.linalg.norm(numpy.array([p.x, p.y, p.z]) - self._centre)) / 400.0
        width = camera.getViewportWidth()
        return (width + 2 * camera.getZoomFactor() * width) / width * 1.25

    def arrowTip(self, base, direction, unit=None):
        unit = self.unitSize() if unit is None else unit
        return numpy.asarray(base, float) + _unit(numpy.asarray(direction, float)) * 11.0 * unit

    def render(self, renderer) -> bool:
        if not self._enabled:
            return True
        unit = self.unitSize()
        if self._dirty or abs(unit - self._unit_size) > 0.04 * max(self._unit_size, 1e-6):
            self._build(unit)
        return super().render(renderer)

    def _build(self, s):
        self._unit_size, self._dirty = s, False
        solid, pick = _Soup(), _Soup()
        colours = self._extra_widgets_color_map

        def rgba(widget):
            c = colours[widget]
            return numpy.array([c.r, c.g, c.b, c.a], dtype=float)

        if self._canvas is not None and colours:
            pick.add(numpy.asarray(self._canvas, float), numpy.array([[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]]),
                     rgba(self.ExtraWidgets.Canvas))
        for points, colour, closed, thick in self._lines:
            p = numpy.asarray(points, float)
            q = numpy.roll(p, -1, axis=0) if closed else p[1:]
            for a, b in zip(p[:len(q)], q):
                solid.rod(a, b, 0.28 * s * thick, numpy.array(colour))
        for widget, base, direction, colour in self._arrows:
            base = numpy.asarray(base, float)
            tip = self.arrowTip(base, direction, s)
            solid.rod(base, tip, 0.45 * s, numpy.array(colour))
            solid.cube(tip, 4.6 * s, numpy.array(colour))
            if colours:
                pick.cube(tip, 7.0 * s, rgba(widget))
        self._solid_mesh = solid.mesh()
        self._selection_mesh = pick.mesh()
