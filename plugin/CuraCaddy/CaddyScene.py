# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Scene side of Cura Caddy: mesh <-> world coordinates, undoable operations, live volumes."""
import collections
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

from . import cadnotes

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


# What we know about a part: its CAD faces (cadnotes.Cad or None, in the coordinates of its mesh), what was
# done to it (a tuple of plain dicts), and the file it came from. Never changed in place.
# live: the part and its volumes as they were before an export made the cuts real, straight from the file.
Part = collections.namedtuple("Part", "cad log source live")
Part.__new__.__defaults__ = (None,)


class CaddyPartDecorator(SceneNodeDecorator):
    """The CAD notes of a part: see cadnotes.py."""

    def __init__(self, part=None) -> None:
        super().__init__()
        self._part = part

    def getCaddyPart(self):
        return self._part

    def setCaddyPart(self, part) -> None:
        self._part = part

    def __deepcopy__(self, memo):
        return CaddyPartDecorator(self._part)


def part_of(node):
    return node.callDecoration("getCaddyPart")


def set_part(node, part) -> None:
    if node.hasDecoration("setCaddyPart"):
        node.callDecoration("setCaddyPart", part)
    elif part is not None:
        node.addDecorator(CaddyPartDecorator(part))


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

    def __init__(self, mesh, transform, params=None, part=None) -> None:
        self.part = part
        self.mesh = mesh
        self.transform = numpy.array(transform, dtype=numpy.float64)
        self.params = params

    @classmethod
    def of(cls, node):
        return cls(node.getMeshData(), node.getLocalTransformation().getData(),
                   copy.deepcopy(node.callDecoration("getCaddyParams")), part_of(node))


def set_state(node, state) -> None:
    node.setMeshData(state.mesh)
    node.setTransformation(Matrix(numpy.array(state.transform, dtype=numpy.float64)))
    if node.callDecoration("getCaddyParams") is not None or state.params is not None:
        node.callDecoration("setCaddyParams", copy.deepcopy(state.params))
    set_part(node, state.part)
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

    A reopened project has lost the decorator, but keeps the name we gave the volume. Up to 0.6.0 a volume
    drawn on another volume hung under that one, so look under those too.
    """
    out = []
    for c in part.getChildren():
        if c.getMeshData() is not None and (
                c.callDecoration("getCaddyParams") is not None or (c.getName().startswith("Caddy cut") and is_cut(c))
                or c.getName().startswith("Caddy add")):
            out += [c] + live_volumes(c)
    return out


# ---------------------------------------------------------------- notes in 3MF files
def _shifted(m, by):
    s = numpy.identity(4)
    s[:3, 3] = by
    return m @ s


def _text(node, key):
    """Cura hands metadata back as text or as its own wrapper round it, with or without its prefix."""
    for k in (key, "cura:" + key):
        got = node.metadata.get(k)
        if got is not None:
            return str(getattr(got, "value", got))
    return None


def _drop(node, key):
    for k in (key, "cura:" + key):
        node.metadata.pop(k, None)


def _entry_ok(e):
    if not isinstance(e, dict):
        return False
    try:
        if "frame" in e:
            numbers = numpy.concatenate([numpy.array(e["frame"], float).reshape(12),
                                         [float(e.get(k, 0)) for k in ("w", "h", "x", "y", "r", "depth")]])
            return bool(numpy.isfinite(numbers).all())
        return True
    except (TypeError, ValueError):
        return False


def adopt(node) -> None:
    """Pick up the notes a 3MF file brought with it. They are only believed if the mesh is still the same one."""
    volume, part = _text(node, cadnotes.VOLUME_KEY), _text(node, cadnotes.PART_KEY)
    if volume is None and part is None:
        return
    node.metadata = dict(node.metadata)             # copies of a model share this otherwise
    _drop(node, cadnotes.VOLUME_KEY)
    _drop(node, cadnotes.PART_KEY)
    v, f = local_mesh(node.getMeshData())
    d = cadnotes.loads(volume) if volume else None
    if d and node.callDecoration("getCaddyParams") is None:
        params = {}
        try:
            by = cadnotes.same_mesh(d["mesh"], v, f)
            sk = d.get("sketch")
            if by is not None and sk:
                m = _shifted(matrix_of(node), by)
                o, x, y, n = (numpy.array(k, float).reshape(3) for k in sk["frame"])
                turn = m[:3, :3]
                if numpy.allclose(turn.T @ turn, numpy.identity(3), atol=1e-3):
                    params = {"shape": str(sk["shape"]), "op": "join" if sk["op"] == "join" else "cut",
                              "through": bool(sk["through"]), "base": sk.get("base")}
                    params.update({k: float(sk[k]) for k in ("r", "depth", "w", "h", "x", "y")})
                    if params["shape"] not in ("rect", "circle", "hex", "slot", "poly") \
                            or (params["shape"] == "poly" and params["base"] is None) \
                            or not numpy.isfinite([params[k] for k in ("r", "depth", "w", "h", "x", "y")]).all():
                        raise ValueError("shape")
                    if params["base"] is not None:
                        pts, size = (numpy.array(b, float) for b in params["base"])
                        params["base"] = [pts.reshape(-1, 2).tolist(), size.reshape(2).tolist()]
                    params["frame"] = [(turn @ o + m[:3, 3]).tolist()] + [(turn @ k).tolist() for k in (x, y, n)]
                    params["matrix"] = matrix_of(node).tolist()
        except (KeyError, TypeError, ValueError):
            params = {}
        node.addDecorator(CaddyDecorator(params))
    d = cadnotes.loads(part) if part else None
    if d and part_of(node) is None:
        by = cadnotes.same_mesh(d.get("mesh"), v, f)
        if by is not None:
            cad = cadnotes.unpack_cad(d["hardpoints"], len(f)) if isinstance(d.get("hardpoints"), dict) else None
            log = d.get("edits") if isinstance(d.get("edits"), list) else []
            set_part(node, Part(cadnotes.moved(cad, _shifted(numpy.identity(4), by)),
                                tuple(cadnotes.moved_entry(e, _shifted(numpy.identity(4), by)) for e in log if _entry_ok(e)),
                                str(d.get("source", "")),
                                dict(d["live"], off=(numpy.array(d["live"].get("off", (0, 0, 0)), float) + by).tolist())
                                if isinstance(d.get("live"), dict) else None))


def write_notes(node, version, keep=True) -> None:
    """Put the notes where Cura's 3MF writer picks them up."""
    adopt(node)
    params, part = node.callDecoration("getCaddyParams"), part_of(node)
    old = [k for k in node.metadata if k.split(":")[-1] in (cadnotes.VOLUME_KEY, cadnotes.PART_KEY)]
    if not old and params is None and part is None:
        return
    node.metadata = {k: v for k, v in node.metadata.items() if k not in old}
    if not keep:
        return
    v, f = local_mesh(node.getMeshData())
    head = {"format": cadnotes.FORMAT, "version": cadnotes.VERSION, "by": "Cura Caddy " + version,
            "mesh": cadnotes.shape_of(v, f)}
    if params is not None:
        d = dict(head)
        if "matrix" in params:
            back = numpy.linalg.inv(numpy.array(params["matrix"]))      # to the volume's own coordinates
            o, x, y, n = (numpy.array(k) for k in params["frame"])
            sk = {k: params[k] for k in ("shape", "r", "depth", "through", "op", "base", "w", "h", "x", "y")}
            sk["frame"] = [(back[:3, :3] @ o + back[:3, 3]).tolist()] + [(back[:3, :3] @ k).tolist() for k in (x, y, n)]
            now = matrix_of(node) @ back
            if numpy.allclose(now[:3, :3].T @ now[:3, :3], numpy.identity(3), atol=1e-4):    # not scaled since
                d["sketch"] = sk
        node.metadata["cura:" + cadnotes.VOLUME_KEY] = cadnotes.dumps(d)
    if part is not None:
        d = dict(head, source=part.source, edits=list(part.log))
        cad = part.cad if part.cad is not None and len(part.cad.ids) == len(f) else None
        if cad is None and len(f) <= 20000:
            cad = cadnotes.found(v, f)
        if cad is not None and cad.faces:
            d["hardpoints"] = cadnotes.pack_cad(cad, v, f)
        if part.live is not None:
            d["live"] = part.live
        node.metadata["cura:" + cadnotes.PART_KEY] = cadnotes.dumps(d)
