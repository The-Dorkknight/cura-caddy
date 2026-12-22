# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Scene side of Cura Caddy: mesh <-> world coordinates, undoable operations, live volumes."""
import copy

import numpy

from UM.Math.Matrix import Matrix
from UM.Math.Vector import Vector
from UM.Mesh.MeshData import MeshData
from UM.Operations.Operation import Operation
from UM.Scene.Iterator.DepthFirstIterator import DepthFirstIterator
from UM.Scene.SceneNodeDecorator import SceneNodeDecorator
from UM.Settings.SettingInstance import SettingInstance

from cura.CuraApplication import CuraApplication
from cura.Scene.BuildPlateDecorator import BuildPlateDecorator
from cura.Scene.CuraSceneNode import CuraSceneNode
from cura.Scene.SliceableObjectDecorator import SliceableObjectDecorator

# A live cut: CuraEngine leaves a real void and puts the parent's own walls round it.
CUT_SETTINGS = (("cutting_mesh", True), ("wall_line_count", 0), ("wall_thickness", 0), ("top_layers", 0),
                ("bottom_layers", 0), ("top_thickness", 0), ("bottom_thickness", 0),
                ("top_bottom_thickness", 0), ("infill_sparse_density", 0), ("infill_line_distance", 0))


class CaddyDecorator(SceneNodeDecorator):
    """Marks a volume made by Cura Caddy and remembers the sketch that made it."""

    def __init__(self, params=None) -> None:
        super().__init__()
        self._params = params

    def getCaddyParams(self):
        return self._params

    def setCaddyParams(self, params) -> None:
        self._params = params

    def __deepcopy__(self, memo):
        return CaddyDecorator(copy.deepcopy(self._params, memo))


def matrix_of(node) -> numpy.ndarray:
    return numpy.array(node.getWorldTransformation(copy=True).getData(), dtype=numpy.float64)


def apply(m, v):
    return v @ m[:3, :3].T + m[:3, 3]


def local_mesh(mesh_data):
    v = numpy.asarray(mesh_data.getVertices(), dtype=numpy.float64)
    f = mesh_data.getIndices()
    if f is None:
        f = numpy.arange(len(v) - len(v) % 3).reshape(-1, 3)
    return v, numpy.asarray(f, dtype=numpy.int64)


def world_mesh(node):
    """(V, F) of a node in scene coordinates, winding outwards even if the node is mirrored."""
    v, f = local_mesh(node.getMeshData())
    m = matrix_of(node)
    if numpy.linalg.det(m[:3, :3]) < 0:
        f = f[:, ::-1]
    return apply(m, v), f


def mesh_data_from_local(v, f, file_name=None):
    """Unshared (flat shaded) MeshData from local coordinates."""
    tri = numpy.asarray(v, dtype=numpy.float32)[numpy.asarray(f, dtype=numpy.int64).reshape(-1)]
    # Cura's own normal calculator takes 8 s for 370,000 triangles; this takes a few hundredths
    p = tri.reshape(-1, 3, 3).astype(numpy.float64)
    n = numpy.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= numpy.maximum(numpy.linalg.norm(n, axis=1), 1e-15)[:, None]
    normals = numpy.repeat(n, 3, axis=0).astype(numpy.float32)
    return MeshData(vertices=tri, normals=normals, file_name=file_name)


def to_local(node_matrix, v_world, f):
    """World mesh to the coordinates of a node with world matrix node_matrix."""
    inv = numpy.linalg.inv(node_matrix)
    if numpy.linalg.det(node_matrix[:3, :3]) < 0:
        f = f[:, ::-1]
    return apply(inv, v_world), f


def recentred(node, v_local, f, move_world=(0.0, 0.0, 0.0)):
    """New MeshData centred on its own origin plus the node transform that keeps it where it is.

    Returns (mesh_data, local_transform_array, shift) - children must be shifted by -shift.
    """
    lo, hi = v_local.min(axis=0), v_local.max(axis=0)
    c = (lo + hi) / 2.0
    name = node.getMeshData().getFileName() if node.getMeshData() else None
    mesh = mesh_data_from_local(v_local - c, f, name)
    local = numpy.array(node.getLocalTransformation().getData(), dtype=numpy.float64)
    shift = numpy.identity(4)
    shift[:3, 3] = c
    local = local @ shift
    parent = node.getParent()
    pm = matrix_of(parent) if parent is not None else numpy.identity(4)
    local[:3, 3] += numpy.linalg.solve(pm[:3, :3], numpy.asarray(move_world, dtype=numpy.float64))
    return mesh, local, c


class NodeState:
    """Mesh and local transform of a node, to restore later."""

    def __init__(self, mesh, transform, params=None) -> None:
        self.mesh = mesh
        self.transform = numpy.array(transform, dtype=numpy.float64)
        self.params = params

    @classmethod
    def of(cls, node):
        return cls(node.getMeshData(), node.getLocalTransformation().getData(),
                   copy.deepcopy(node.callDecoration("getCaddyParams")))


def set_state(node, state) -> None:
    node.setMeshData(state.mesh)
    node.setTransformation(Matrix(numpy.array(state.transform, dtype=numpy.float64)))
    if node.callDecoration("getCaddyParams") is not None or state.params is not None:
        node.callDecoration("setCaddyParams", copy.deepcopy(state.params))
    node.calculateBoundingBoxMesh()
    node.callDecoration("recomputeConvexHull")
    scene = CuraApplication.getInstance().getController().getScene()
    scene.sceneChanged.emit(node)


class SetMeshOperation(Operation):
    """Replace a node's mesh (and local transform). One entry on Cura's undo stack."""

    def __init__(self, node, old: NodeState, new: NodeState) -> None:
        super().__init__()
        self._node = node
        self._old = old
        self._new = new

    def undo(self) -> None:
        set_state(self._node, self._old)

    def redo(self) -> None:
        set_state(self._node, self._new)

    def mergeWith(self, other):
        return False

    def __repr__(self):
        return "CaddySetMesh(%s)" % self._node.getName()


def _set(node, key, value):
    stack = node.callDecoration("getStack")
    settings = stack.getTop()
    definition = stack.getSettingDefinition(key)
    if definition is None:
        return
    instance = SettingInstance(definition, settings)
    instance.setProperty("value", value)
    instance.resetState()
    settings.addInstance(instance)


def new_volume(name, v_world, f, parent, cut, params):
    """Build (not yet add) a volume node. parent None = a new model on the plate."""
    node = CuraSceneNode()
    node.setName(name)
    node.setSelectable(True)
    node.setCalculateBoundingBox(True)
    pm = matrix_of(parent) if parent is not None else numpy.identity(4)
    v, f = to_local(pm, v_world, f)
    c = (v.min(axis=0) + v.max(axis=0)) / 2.0
    node.setMeshData(mesh_data_from_local(v - c, f))
    node.setPosition(Vector(float(c[0]), float(c[1]), float(c[2])))
    plate = CuraApplication.getInstance().getMultiBuildPlateModel().activeBuildPlate
    node.addDecorator(BuildPlateDecorator(plate))
    node.addDecorator(SliceableObjectDecorator())
    if parent is not None and parent.callDecoration("getActiveExtruder"):
        node.callDecoration("setActiveExtruder", parent.callDecoration("getActiveExtruder"))
    node.addDecorator(CaddyDecorator(params))
    if cut:
        for key, value in CUT_SETTINGS:
            _set(node, key, value)
    node.calculateBoundingBoxMesh()
    return node


def printable(node) -> bool:
    """A normal model mesh (not a modifier / support / cutting volume)."""
    if node is None or node.getMeshData() is None or not node.callDecoration("isSliceable"):
        return False
    stack = node.callDecoration("getStack")
    if stack:
        for key in ("cutting_mesh", "infill_mesh", "anti_overhang_mesh", "support_mesh"):
            if stack.userChanges.getProperty(key, "value"):
                return False
    return True


def is_cut(node) -> bool:
    stack = node.callDecoration("getStack") if node is not None else None
    return bool(stack and stack.userChanges.getProperty("cutting_mesh", "value"))


def mesh_nodes():
    """Every sliceable mesh node on the active build plate."""
    app = CuraApplication.getInstance()
    plate = app.getMultiBuildPlateModel().activeBuildPlate
    for node in DepthFirstIterator(app.getController().getScene().getRoot()):
        if node.getMeshData() is not None and node.callDecoration("isSliceable") \
                and node.callDecoration("getBuildPlateNumber") == plate:
            yield node


def live_volumes(part):
    """Cura Caddy volumes hanging under a model.

    A reopened project has lost the decorator, but keeps the name we gave the volume.
    """
    return [c for c in part.getChildren() if c.getMeshData() is not None and (
        c.callDecoration("getCaddyParams") is not None or (c.getName().startswith("Caddy cut") and is_cut(c))
        or c.getName().startswith("Caddy add"))]
