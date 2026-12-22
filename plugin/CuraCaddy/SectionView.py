# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The section view: shows a part sliced open without changing it.

The real part is only switched invisible (it is still selected, saved and sliced as normal) and a
cut-open copy is drawn in its place. The copy is not sliceable or selectable and has no mesh that
the rest of Cura can find.
"""
import numpy

from UM.Math.Color import Color
from UM.Resources import Resources
from UM.Scene.Iterator.DepthFirstIterator import DepthFirstIterator
from UM.Scene.SceneNode import SceneNode
from UM.View.GL.OpenGL import OpenGL

from cura.LayerData import LayerData

from . import CaddyScene as cs
from . import geom


class SectionView(SceneNode):
    def __init__(self) -> None:
        super().__init__(name="Cura Caddy section")
        self.setSelectable(False)
        self.setCalculateBoundingBox(False)
        self._body = self._cap = None
        self._shaders = None
        self._hidden = None

    @property
    def part(self):
        return self._hidden

    def isShowing(self):
        return self._body is not None

    def show(self, root, part, v, f, cap):
        """Draw (v, f) in place of `part`; cap marks the triangles that lie in the cut."""
        if self._hidden is not part:
            self._restore()
            self._hidden = part
        self._body = cs.mesh_data_from_local(v, f[~cap]) if (~cap).any() else None
        self._cap = cs.mesh_data_from_local(v, f[cap]) if cap.any() else None
        if self.getParent() is not root:
            self.setParent(root)
        part.setVisible(False)

    def clear(self):
        self._restore()
        self._body = self._cap = None
        if self.getParent() is not None:
            self.setParent(None)

    def _restore(self):
        if self._hidden is not None:
            self._hidden.setVisible(True)
            self._hidden = None

    def rescue(self, nodes):
        """A copy made while the part was hidden would stay invisible for ever: show it."""
        for node in nodes:
            if node is not self._hidden and node is not self and not node._visible:
                node.setVisible(True)

    def render(self, renderer) -> bool:
        if self._shaders is None:
            self._shaders = []
            for colour in ((0.96, 0.78, 0.27, 1.0), (0.93, 0.36, 0.22, 1.0)):
                shader = OpenGL.getInstance().createShaderProgram(Resources.getPath(Resources.Shaders, "object.shader"))
                shader.setUniformValue("u_diffuseColor", Color(*colour))
                shader.setUniformValue("u_specularColor", Color(0.1, 0.1, 0.1, 1.0))
                self._shaders.append(shader)
        for mesh, shader in zip((self._body, self._cap), self._shaders):
            if mesh is not None:
                renderer.queueNode(self, mesh=mesh, shader=shader)
        return True


class LayerSection:
    """The same for sliced layers in Preview: walls, infill and support cut open at the plane.

    Each sliced object gets a clipped copy of its lines through Cura's own setLayerData, and the
    original back afterwards. The G-code is kept elsewhere by Cura and is never touched.
    """

    def __init__(self) -> None:
        self._swapped = {}          # node -> (original, ours)
        self._key = None

    @staticmethod
    def _nodes(root):
        return [n for n in DepthFirstIterator(root) if n.callDecoration("getLayerData") is not None]

    def isShowing(self):
        return bool(self._swapped)

    def lines(self, root):
        return sum(len(n.callDecoration("getLayerData").getIndices()) // 2 for n in self._nodes(root))

    def show(self, root, plane):
        """Returns True if there was anything to do."""
        nodes, originals = self._nodes(root), []
        for node in nodes:
            now, pair = node.callDecoration("getLayerData"), self._swapped.get(node)
            originals.append(pair[0] if pair is not None and pair[1] is now else now)
        key = (plane.off, tuple(plane.n), originals)
        if self._key is not None and key[:2] == self._key[:2] and len(originals) == len(self._key[2]) \
                and all(a is b for a, b in zip(originals, self._key[2])):
            return False
        swapped = {}
        for node, data in zip(nodes, originals):
            m = cs.matrix_of(node)
            n = plane.n @ m[:3, :3]
            size = float(numpy.linalg.norm(n))
            local = geom.Plane((0, 0, 0), n)
            local.off = (plane.off - float(plane.n @ m[:3, 3])) / size
            v, i, src = geom.clip_lines(data.getVertices(), data.getIndices(), local)
            attributes = {}
            for name in data.attributeNames():
                a = data.getAttribute(name)
                attributes[name] = dict(a, value=a["value"][src])
            colours = None
            if data.hasColors():                # MeshData.getColors() itself fails on real data (5.13)
                colours = numpy.frombuffer(data.getColorsAsByteArray(), numpy.float32).reshape(len(data.getVertices()), -1)[src]
            ours = LayerData(vertices=v, indices=i.astype(numpy.int32),
                             colors=colours,
                             layers=data.getLayers(), element_counts=data.getElementCounts(), attributes=attributes)
            node.callDecoration("setLayerData", ours)
            swapped[node] = (data, ours)
        self._swapped, self._key = swapped, key
        return True

    def clear(self):
        for node, (data, ours) in self._swapped.items():
            if node.callDecoration("getLayerData") is ours:
                node.callDecoration("setLayerData", data)
        changed, self._swapped, self._key = bool(self._swapped), {}, None
        return changed
