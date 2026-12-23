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

_ROD_F = numpy.array([t for i in range(4) for j in ((i + 1) % 4,) for t in ((i, j, j + 4), (i, j + 4, i + 4))])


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
        self.rods([a], [b], radius, rgba)

    def rods(self, a, b, radius, rgba):
        """Many square rods in one go: from a[i] to b[i]. One at a time this took 0.07 s per 1000."""
        a, b = numpy.asarray(a, float).reshape(-1, 3), numpy.asarray(b, float).reshape(-1, 3)
        d = b - a
        long = numpy.linalg.norm(d, axis=1)
        keep = long > 1e-6
        a, b, d = a[keep], b[keep], d[keep] / long[keep][:, None]
        n = len(a)
        if not n:
            return
        u = numpy.cross(d, numpy.eye(3)[numpy.argmin(numpy.abs(d), axis=1)])
        u *= radius / numpy.linalg.norm(u, axis=1)[:, None]
        w = numpy.cross(d, u)
        a, b = a - d * radius, b + d * radius
        v = numpy.stack([a + u, a + w, a - u, a - w, b + u, b + w, b - u, b - w], axis=1).reshape(-1, 3)
        self.add(v, (_ROD_F + 8 * numpy.arange(n)[:, None, None]).reshape(-1, 3), rgba)

    def triangles(self, v, rgba):
        v = numpy.asarray(v, float).reshape(-1, 3)
        self.add(v, numpy.arange(len(v)).reshape(-1, 3), rgba)

    def mesh(self):
        if not self.v:       # the renderer wants something: one point-sized triangle
            self.add(numpy.zeros((3, 3)), numpy.array([[0, 1, 2]]), numpy.array([0, 0, 0, 0.0]))
        return MeshData(vertices=numpy.concatenate(self.v).astype(numpy.float32),
                        indices=numpy.concatenate(self.f).astype(numpy.int32),
                        colors=numpy.concatenate(self.c).astype(numpy.float32))


# seven-segment style figures, drawn as rods: strokes in a 0..0.6 by 0..1 box
_SEG = {"a": ((0, 1), (.6, 1)), "b": ((.6, 1), (.6, .5)), "c": ((.6, .5), (.6, 0)), "d": ((0, 0), (.6, 0)),
        "e": ((0, 0), (0, .5)), "f": ((0, .5), (0, 1)), "g": ((0, .5), (.6, .5))}
_FIGURES = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc",
            "7": "abc", "8": "abcdefg", "9": "abcdfg", "-": "g"}
_MARKS = {"edge": (((-1, -1), (1, 1)), ((-1, 1), (1, -1))),
          "corner": (((-1, -1), (1, -1)), ((1, -1), (1, 1)), ((1, 1), (-1, 1)), ((-1, 1), (-1, -1))),
          "middle": (((-1, -.8), (1, -.8)), ((1, -.8), (0, 1)), ((0, 1), (-1, -.8))),
          "centre": tuple((((numpy.cos(a), numpy.sin(a))), (numpy.cos(a + numpy.pi / 6), numpy.sin(a + numpy.pi / 6)))
                          for a in numpy.arange(12) * numpy.pi / 6) + (((-1.6, 0), (1.6, 0)), ((0, -1.6), (0, 1.6))),
          "dot": (((-1, 0), (1, 0)), ((0, -1), (0, 1)))}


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
    PINK = (0.78, 0.05, 0.5, 1.0)
    CUT = (0.86, 0.24, 0.0, 1.0)
    JOIN = (0.05, 0.5, 0.15, 1.0)
    GHOST = (0.42, 0.28, 0.78, 1.0)
    PAPER = (1.0, 1.0, 1.0, 0.8)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_scale = False
        self._arrows = []      # (widget, base point, direction, rgba)
        self._lines = []       # (points (k,3), rgba, closed, thickness)
        self._marks = []       # (kind, point, x, y, rgba, size): snap points, always the same size on screen
        self._labels = []      # (point, text, away, rgba): sits just past point, going away: a number
        self._fills = []       # (triangle corners, rgba): see-through areas
        self._plane = None     # normal of the sketch being drawn
        self._was_flat = False
        self.onTurned = None   # called when the view starts or stops facing that sketch
        self._canvas = None    # 4 corners: catches clicks while a sketch is being drawn
        self._centre = numpy.zeros(3)
        self._dirty = True
        self._unit_size = 0.0
        self._facing = None    # the camera's right when the numbers were last drawn

    def buildMesh(self):
        self._dirty = True

    def _onSelectionCenterChanged(self):
        pass                   # everything here is in world coordinates

    def axisColour(self, axis):
        c = (self._x_axis_color, self._y_axis_color, self._z_axis_color)[axis]
        return (c.r, c.g, c.b, 1.0) if c is not None else self.BLUE

    def show(self, arrows=(), lines=(), canvas=None, centre=None, marks=(), labels=(), fills=(), plane=None):
        self._fills, self._plane = list(fills), plane
        self._was_flat = plane is not None and self.faceOn(plane)
        self._marks, self._labels = list(marks), list(labels)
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

    def faceOn(self, normal):
        """Is the camera looking (almost) straight at something facing this way?"""
        m = numpy.asarray(self._scene.getActiveCamera().getWorldTransformation(copy=False).getData(), dtype=float)
        return float(_unit(m[:3, 2]) @ normal) > 0.99

    def arrowTip(self, base, direction, unit=None):
        unit = self.unitSize() if unit is None else unit
        return numpy.asarray(base, float) + _unit(numpy.asarray(direction, float)) * 11.0 * unit

    def _figures(self, solid, s, point, text, away, rgba):
        """A number at the end of a dimension line, always facing the camera."""
        m = numpy.array(self._scene.getActiveCamera().getWorldTransformation(copy=False).getData(), dtype=float)
        x, y, towards = _unit(m[:3, 0]), _unit(m[:3, 1]), _unit(m[:3, 2])
        self._facing = x.copy()
        h = 6.5 * s
        width = (sum(0.35 if c == "." else 0.95 for c in text) - 0.35) * h
        across = numpy.array((away @ x, away @ y))      # the way out, as seen on screen
        size = numpy.linalg.norm(across)
        across = across / size if size > 0.05 else numpy.array((0.0, 1.0))
        gap = 0.5 * (abs(across[0]) * width + abs(across[1]) * h) + 2.0 * s
        p = point + (x * across[0] + y * across[1]) * gap - x * width / 2 - y * h / 2 + towards * 3.0 * s
        starts, ends = [], []
        for c in text:
            if c == ".":
                solid.rod(p, p + y * 0.02 * h, 0.09 * h, rgba)
                p = p + x * 0.35 * h
                continue
            for k in _FIGURES.get(c, ""):
                a, b = _SEG[k]
                starts.append(p + x * a[0] * h + y * a[1] * h)
                ends.append(p + x * b[0] * h + y * b[1] * h)
            p = p + x * 0.95 * h
        solid.rods(starts, ends, 0.07 * h, rgba)

    def render(self, renderer) -> bool:
        if not self._enabled:
            return True
        unit = self.unitSize()
        if self._plane is not None and self.onTurned is not None and self.faceOn(self._plane) != self._was_flat:
            self._was_flat = not self._was_flat
            self.onTurned()
        turned = False
        if self._labels and self._facing is not None:
            m = self._scene.getActiveCamera().getWorldTransformation(copy=False).getData()
            turned = float(numpy.asarray(m)[:3, 0] @ self._facing) < 0.9995
        if turned or self._dirty or abs(unit - self._unit_size) > 0.04 * max(self._unit_size, 1e-6):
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
        for v, colour in self._fills:              # first, so every line is on top of them
            solid.triangles(v, numpy.array(colour))
        for points, colour, closed, thick in self._lines:
            p = numpy.asarray(points, float)
            q = numpy.roll(p, -1, axis=0) if closed else p[1:]
            solid.rods(p[:len(q)], q, 0.28 * s * thick, numpy.array(colour))
        for kind, point, x, y, colour, size in self._marks:
            m = numpy.array(_MARKS[kind], float) * size * s
            ends = point + m[:, :, :1] * x + m[:, :, 1:] * y
            solid.rods(ends[:, 0], ends[:, 1], 0.3 * s, numpy.array(colour))
        for point, text, away, colour in self._labels:
            self._figures(solid, s, point, text, away, numpy.array(colour))
        for widget, base, direction, colour in self._arrows:
            base = numpy.asarray(base, float)
            tip = self.arrowTip(base, direction, s)
            solid.rod(base, tip, 0.45 * s, numpy.array(colour))
            solid.cube(tip, 4.6 * s, numpy.array(colour))
            if colours:
                pick.cube(tip, 7.0 * s, rgba(widget))
        self._solid_mesh = solid.mesh()
        self._selection_mesh = pick.mesh()
