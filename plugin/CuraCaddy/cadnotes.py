# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""CAD notes: which CAD face every triangle of a mesh belongs to, and the hardpoints (CAD corners).

They travel inside a 3MF file as one line of text per object; see CAD_NOTES.md for the format.
No Cura imports here. A Cad is never changed after it is made, so undo and copies can share it.

A face is a dict: {"t": type, "o": point, "a": axis or normal, "r": radius, "r2": tube radius,
"h": cone half-angle in radians, "from": "step" | "edit" | "found"}.
Types: plane, cylinder, cone (r at o, growing along a), sphere, torus, free.
"""
import base64
import json
import math
import time
import zlib

import numpy as np

try:
    from . import geom
except ImportError:
    import geom

FORMAT, VERSION = "caddy-notes", 1
PART_KEY, VOLUME_KEY = "caddy_part", "caddy_volume"
MAX_TRIS = 200000           # above this only the drawing notes are kept, not the faces
MAX_FACES = 3000


class Cad:
    def __init__(self, ids, faces):
        self.ids = np.asarray(ids, np.int32)        # face of each triangle, -1 = not known
        self.faces = list(faces)


# ---------------------------------------------------------------- surfaces
def _unit(v):
    v = np.asarray(v, float)
    return v / max(np.linalg.norm(v), 1e-15)


def off_surface(face, p):
    """(distance to the surface, unit normal there) for points p (n x 3)."""
    t = face["t"]
    if t == "free":
        return np.full(len(p), np.inf), np.zeros((len(p), 3))
    q = np.asarray(p, float) - face["o"]
    if t == "plane":
        a = np.asarray(face["a"], float)
        return np.abs(q @ a), np.broadcast_to(a, q.shape)
    if t == "sphere":
        d = np.linalg.norm(q, axis=1)
        return np.abs(d - face["r"]), q / np.maximum(d, 1e-12)[:, None]
    a = np.asarray(face["a"], float)
    z = q @ a
    out = q - z[:, None] * a
    rho = np.linalg.norm(out, axis=1)
    out = out / np.maximum(rho, 1e-12)[:, None]
    if t == "cylinder":
        return np.abs(rho - face["r"]), out
    if t == "cone":
        c, s = math.cos(face["h"]), math.sin(face["h"])
        return np.abs((rho - face["r"]) * c - z * s), out * c - s * a
    dr = rho - face["r"]                    # torus
    d = np.hypot(dr, z)
    n = out * dr[:, None] + z[:, None] * a
    return np.abs(d - face["r2"]), n / np.maximum(d, 1e-12)[:, None]


def moved_face(face, m):
    """The face after a 4 x 4 transform; "free" when it no longer is that kind of surface."""
    m = np.asarray(m, float)
    A, t = m[:3, :3], face["t"]
    if t == "free":
        return dict(face)
    out = dict(face, o=A @ np.asarray(face["o"], float) + m[:3, 3])
    if t == "plane":
        out["a"] = _unit(np.linalg.inv(A).T @ np.asarray(face["a"], float))
        return out
    free = {"t": "free", "from": face.get("from", "step")}
    if t == "sphere":
        s = np.linalg.svd(A, compute_uv=False)
        if s[0] - s[2] > 1e-5 * s[0]:
            return free
        out["r"] = face["r"] * float(s[0])
        return out
    a = _unit(face["a"])
    x, y, _a = geom._basis(a)
    ax, ay, az = A @ x, A @ y, A @ a
    sx, sy, sz = (float(np.linalg.norm(v)) for v in (ax, ay, az))
    square = max(abs(ax @ ay) / (sx * sy), abs(ax @ az) / (sx * sz), abs(ay @ az) / (sy * sz))
    if abs(sx - sy) > 1e-5 * sx or square > 1e-5 or (t == "torus" and abs(sx - sz) > 1e-5 * sx):
        return free
    out["a"] = az / sz
    out["r"] = face["r"] * sx
    if t == "torus":
        out["r2"] = face["r2"] * sx
    if t == "cone":
        out["h"] = math.atan(math.tan(face["h"]) * sx / sz)
    return out


def moved(cad, m):
    return None if cad is None else Cad(cad.ids, [moved_face(f, m) for f in cad.faces])


# ---------------------------------------------------------------- making and carrying over
def from_brep(entries, indices):
    """From cascadio's TM_brep_faces: exact surfaces, in metres. Returns a Cad in mm."""
    by_index = {int((e or {}).get("face_index", i)): e for i, e in enumerate(entries)}
    entries = [by_index.get(i) for i in range(int(np.max(indices, initial=-1)) + 1)]
    names = {"plane", "cylinder", "cone", "sphere", "torus"}
    faces = []
    for e in entries:
        e = e or {}
        t = e.get("type")
        if t not in names:
            faces.append({"t": "free", "from": "step"})
            continue
        f = {"t": t, "from": "step",
             "o": np.array(e.get("origin", e.get("apex", e.get("center"))), float) * 1000.0}
        if t != "sphere":
            f["a"] = _unit(e.get("normal", e.get("axis")))
        if t in ("cylinder", "sphere"):
            f["r"] = float(e["radius"]) * 1000.0
        elif t == "cone":
            f["r"], f["h"] = 0.0, abs(float(e["semi_angle"]))       # o is the tip
        elif t == "torus":
            f["r"], f["r2"] = float(e["major_radius"]) * 1000.0, float(e["minor_radius"]) * 1000.0
        faces.append(f)
    return Cad(indices, faces)


def checked(cad, V, F):
    """Trust nothing: a face whose own triangles are not on its surface becomes "free"."""
    faces = list(cad.faces)
    for i, tris in _groups(cad.ids, len(faces)):
        f = faces[i]
        if f["t"] == "free":
            continue
        P = V[np.unique(F[tris])]
        if f["t"] == "cone" and off_surface(f, P)[0].max() > 0.02:
            f = faces[i] = dict(f, a=-f["a"])                      # some cones are given tip down
        if off_surface(f, P)[0].max() > 0.02:
            faces[i] = {"t": "free", "from": f["from"]}
    return Cad(cad.ids, faces)


def _groups(ids, n):
    order = np.argsort(ids, kind="stable")
    s = ids[order]
    for i in range(n):
        a, b = np.searchsorted(s, i), np.searchsorted(s, i + 1)
        if b > a:
            yield i, order[a:b]


def _match(face, T, C, N, todo, sag):
    """Score (small is good) of each triangle in todo as part of the face; inf = no."""
    d = off_surface(face, T[todo].reshape(-1, 3))[0].reshape(-1, 3).max(1)
    dc, n = off_surface(face, C[todo])
    turn = np.abs(np.einsum("ij,ij->i", n, N[todo]))
    ok = (d < 0.003 + sag) & (dc < 0.003 + sag) & (turn > (0.99999 if face["t"] == "plane" else 0.9))
    return np.where(ok, d + (1 - turn), np.inf)


def _tri(V, F):
    T = V[F]
    cr = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(cr, axis=1)
    return T, T.mean(1), cr / np.maximum(ln, 1e-15)[:, None], ln / 2


def _keys(T):
    k = np.round(np.sort(np.round(T.reshape(len(T), 3, 3) / 2e-3).astype(np.int64)
                         @ np.array([1, 1 << 20, 1 << 40]), axis=1))
    return k


def carried(cad, V0, F0, V, F):
    """After an edit: give each triangle of the new mesh the face it came from. Same coordinates for both."""
    if cad is None or len(F) > MAX_TRIS:
        return None
    T, C, N, area = _tri(V, F)
    ids = np.full(len(F), -1, np.int32)
    if len(cad.ids) != len(F0):
        return None
    old = {tuple(k): int(i) for k, i in zip(_keys(V0[F0]).tolist(), cad.ids)}   # triangles left alone
    ids[:] = [old.get(tuple(k), -1) for k in _keys(T).tolist()]
    todo = np.flatnonzero(ids < 0)
    if len(todo):
        best, who = np.full(len(todo), np.inf), np.full(len(todo), -1, np.int32)
        C0 = V0[F0].mean(1)
        for i, tris in _groups(cad.ids, len(cad.faces)):
            f = cad.faces[i]
            if f["t"] == "free":
                continue
            sag = 0.0 if f["t"] == "plane" else float(off_surface(f, C0[tris])[0].max()) * 1.6
            s = _match(f, T, C, N, todo, sag)
            up = s < best
            best[up], who[up] = s[up], i
        ids[todo] = who
    return found(V, F, Cad(ids, cad.faces), "edit")


def found(V, F, cad=None, origin="found", budget=2.0):
    """Name the triangles that have no face yet, by looking for flat and round faces. Stops after budget s."""
    if len(F) > MAX_TRIS:
        return cad
    ids = np.full(len(F), -1, np.int32) if cad is None else cad.ids.copy()
    faces = [] if cad is None else list(cad.faces)
    if (ids >= 0).all():
        return _split(Cad(ids, faces), V, F)
    end = time.monotonic() + budget
    T, C, N, area = _tri(V, F)
    try:
        topo = geom.Topo(V, F)
    except geom.GeomError:
        return cad
    where = {}
    for j, c in enumerate(np.round(topo.V[topo.F].mean(1) / 1e-3).astype(np.int64).tolist()):
        where[tuple(c)] = j
    cent = np.round(C / 1e-3).astype(np.int64).tolist()
    order = np.flatnonzero(ids < 0)
    order = order[np.argsort(-area[order])]
    dead = np.zeros(len(F), bool)
    for t in order:
        if ids[t] >= 0 or dead[t]:
            continue
        if time.monotonic() > end or len(faces) >= MAX_FACES:
            break
        dead[t] = True
        j = where.get(tuple(cent[t]))
        if j is None:
            continue
        r = geom.region_at(topo, j)
        if r.kind == "plane":
            f = {"t": "plane", "o": topo.V[topo.F[j, 0]], "a": topo.N[j], "from": origin}
        elif r.kind == "cylinder" and r.radius is not None:
            f = {"t": "cylinder", "o": r.origin, "a": r.axis, "r": r.radius, "from": origin}
        else:
            continue
        sag = 0.0 if f["t"] == "plane" else float(off_surface(f, topo.V[topo.F[r.tris]].mean(1))[0].max()) * 1.6
        todo = np.flatnonzero(ids < 0)
        ok = todo[np.isfinite(_match(f, T, C, N, todo, sag))]
        if len(ok):
            ids[ok] = len(faces)
            faces.append(f)
    return _split(Cad(ids, faces), V, F)


def _neighbours(V, F):
    """Pairs of triangles that share an edge."""
    _u, w = np.unique(np.round(V / 1e-4).astype(np.int64), axis=0, return_inverse=True)
    G = w.reshape(-1)[F]
    he = np.stack([G, np.roll(G, -1, axis=1)], 2).reshape(-1, 2)
    code = he.min(1) * (int(G.max()) + 1) + he.max(1)
    order = np.argsort(code, kind="stable")
    c = code[order]
    s = np.flatnonzero(c[1:] == c[:-1])
    return order[s] // 3, order[s + 1] // 3, G


def _split(cad, V, F):
    """One face per connected patch: two holes in one surface are still one face, two pads are two."""
    a, b, _G = _neighbours(V, F)
    same = cad.ids[a] == cad.ids[b]
    lab = geom._labels(len(F), a[same], b[same])
    ids, faces, seen = np.full(len(F), -1, np.int32), [], {}
    for t in np.flatnonzero(cad.ids >= 0):
        k = int(lab[t])
        if k not in seen:
            seen[k] = len(faces)
            faces.append(cad.faces[cad.ids[t]])
        ids[t] = seen[k]
    return Cad(ids, faces)


def reshaped(cad, V0, F0, V, F):
    """After a resize: same triangles in the same order, moved. Keeps every face that still is what it was."""
    if cad is None or len(cad.ids) != len(F) or len(F0) != len(F):
        return None
    lo0, lo1 = V0.min(0), V.min(0)
    s = np.ptp(V, axis=0) / np.maximum(np.ptp(V0, axis=0), 1e-9)
    whole = np.diag(np.r_[s, 1.0])
    whole[:3, 3] = lo1 - lo0 * s
    faces = list(cad.faces)
    for i, tris in _groups(cad.ids, len(faces)):
        f = faces[i]
        if f["t"] == "free":
            continue
        P0, P = V0[F0[tris]].reshape(-1, 3), V[F[tris]].reshape(-1, 3)
        step = np.identity(4)
        step[:3, 3] = P.mean(0) - P0.mean(0)
        base = float(off_surface(f, P0)[0].max()) + 2e-3
        for m in (step, whole):
            g = moved_face(f, m)
            if off_surface(g, P)[0].max() <= base * max(1.0, float(s.max())):
                break
        else:
            g = {"t": "free", "from": f["from"]}
            if f["t"] == "plane":               # a slope that changed its angle is still flat
                c = P.mean(0)
                a = np.linalg.svd(P - c, full_matrices=False)[2][2]
                if np.abs((P - c) @ a).max() < 2e-3:
                    g = dict(f, o=c, a=a)
        faces[i] = g
    return Cad(cad.ids, faces)


def corners(cad, V, F):
    """Hardpoints: the places where three or more CAD faces meet."""
    if cad is None or not len(cad.faces):
        return np.zeros((0, 3))
    _a, _b, G = _neighbours(V, F)
    pairs = np.unique(np.stack([G.reshape(-1), np.repeat(cad.ids, 3)], 1), axis=0)
    pairs = pairs[pairs[:, 1] >= 0]
    v, n = np.unique(pairs[:, 0], return_counts=True)
    first = np.full(int(G.max()) + 1, -1, np.int64)
    first[G.reshape(-1)[::-1]] = F.reshape(-1)[::-1]
    return V[first[v[n >= 3]]]


# ---------------------------------------------------------------- text form
def _r(v, n=6):
    return [round(float(x), n) for x in v]


def shape_of(V, F):
    return {"triangles": int(len(F)), "lo": _r(V.min(0), 4), "hi": _r(V.max(0), 4)}


def same_mesh(shape, V, F):
    """Where the mesh now sits relative to the notes (a shift), or None when it is not that mesh any more."""
    try:
        lo, hi = np.array(shape["lo"], float), np.array(shape["hi"], float)
        if int(shape["triangles"]) != len(F) or lo.shape != (3,) or hi.shape != (3,):
            return None
        tol = 0.005 + 1e-4 * float((hi - lo).max())
        if np.abs((V.max(0) - V.min(0)) - (hi - lo)).max() > tol:
            return None
        return (V.min(0) + V.max(0) - lo - hi) / 2
    except (KeyError, TypeError, ValueError):
        return None


def pack_cad(cad, V, F):
    faces = []
    for f in cad.faces:
        g = {"t": f["t"], "from": f.get("from", "found")}
        for k, n in (("o", 6), ("a", 9)):
            if k in f:
                g[k] = _r(f[k], n)
        for k in ("r", "r2", "h"):
            if k in f:
                g[k] = round(float(f[k]), 7)
        faces.append(g)
    return {"faces": faces, "corners": [_r(c, 5) for c in corners(cad, V, F)],
            "triangles": base64.b64encode(zlib.compress(cad.ids.astype("<i4").tobytes(), 9)).decode("ascii")}


def unpack_cad(d, n):
    """The Cad in a file, or None if anything about it is wrong. n = triangles in the mesh."""
    try:
        z = zlib.decompressobj()
        raw = z.decompress(base64.b64decode(d["triangles"], validate=True), 4 * n + 1)
        if len(raw) != 4 * n:
            return None
        ids = np.frombuffer(raw, "<i4").astype(np.int32)
        faces = []
        for f in d["faces"]:
            g = {"t": str(f["t"]), "from": str(f.get("from", "found"))}
            need = {"plane": "oa", "cylinder": "oar", "cone": "oarh", "sphere": "or", "torus": "oar"}.get(g["t"])
            if need is None:
                g["t"] = "free"
            else:
                for k in need:
                    g[k] = np.array(f[k], float).reshape(3) if k in "oa" else float(f[k])
                if g["t"] == "torus":
                    g["r2"] = float(f["r2"])
                if not all(np.isfinite(g[k]).all() for k in g if k not in ("t", "from")):
                    return None
            faces.append(g)
        if n and (ids.max() >= len(faces) or ids.min() < -1):
            return None
        return Cad(ids, faces)
    except Exception:                       # the file came from anywhere: never let it stop the model opening
        return None


def pack_mesh(V, F):
    return {"v": base64.b64encode(zlib.compress(np.asarray(V, "<f4").tobytes(), 9)).decode("ascii"),
            "f": base64.b64encode(zlib.compress(np.asarray(F, "<i4").tobytes(), 9)).decode("ascii")}


def unpack_mesh(d):
    """(V, F) or ValueError."""
    def raw(text):
        z = zlib.decompressobj()
        b = z.decompress(base64.b64decode(text, validate=True), 40000000)
        if z.unconsumed_tail or not b or len(b) % 12:
            raise ValueError("mesh")
        return b
    V, F = np.frombuffer(raw(d["v"]), "<f4").reshape(-1, 3).astype(float), np.frombuffer(raw(d["f"]), "<i4").reshape(-1, 3)
    if not np.isfinite(V).all() or F.min() < 0 or F.max() >= len(V):
        raise ValueError("mesh")
    return V, F.astype(np.int64)


def moved_frame(frame, m):
    """A sketch frame [origin, x, y, normal] after a 4 x 4 transform that doesn't stretch."""
    o, x, y, n = (np.asarray(k, float) for k in frame)
    return [(m[:3, :3] @ o + m[:3, 3]).tolist()] + [(m[:3, :3] @ k).tolist() for k in (x, y, n)]


def moved_entry(entry, m):
    return dict(entry, frame=moved_frame(entry["frame"], m)) if "frame" in entry else entry


def ghosts_of(log):
    """The sketches in a list of edits that can still be shown where they were drawn, newest first."""
    out = []
    for e in reversed(log):
        if e.get("do") == "resize" and not e.get("followed"):       # 0.5.0 didn't move them along
            break
        if "frame" in e and "shape" in e:
            out.append(e)
    return out


def resized_entry(entry, outline, move):
    """A sketch after its part was resized. outline: its corners; move: what the resize did to points."""
    if "frame" not in entry:
        return entry
    lost = {k: v for k, v in entry.items() if k != "frame"}
    o, x, y, n = (np.asarray(k, float) for k in entry["frame"])
    P = np.asarray(outline, float)
    c = (P.min(0) + P.max(0)) / 2
    A = np.linalg.lstsq(np.c_[P - c, np.ones(len(P))], move(P), rcond=None)[0]      # in its own plane this is exact
    vx, vy, at = x @ A[:3], y @ A[:3], A[3]
    sx, sy = float(np.linalg.norm(vx)), float(np.linalg.norm(vy))
    if min(sx, sy) < 1e-6 or abs(vx @ vy) > 1e-3 * sx * sy:
        return lost
    if abs(sx - sy) > 1e-3 * sx and (entry["shape"] not in ("rect", "poly") or entry["shape"] == "rect" and entry.get("r")):
        return lost                                 # no longer round
    mid = np.array([(c - o) @ x, (c - o) @ y])
    first = np.array([float(entry["x"]), float(entry["y"])]) - mid          # shapes aren't always centred on x, y
    vx, vy = vx / sx, vy / sy
    return dict(entry, frame=[at.tolist(), vx.tolist(), vy.tolist(), np.cross(vx, vy).tolist()], w=entry["w"] * sx,
                h=entry["h"] * sy, r=entry.get("r", 0.0) * sx, x=float(first[0] * sx), y=float(first[1] * sy))


def dumps(d):
    return json.dumps(d, separators=(",", ":"), ensure_ascii=True, default=float)


def loads(text):
    try:
        d = json.loads(text)
        if isinstance(d, dict) and d.get("format") == FORMAT and int(d.get("version", 0)) == VERSION:
            return d
    except (ValueError, TypeError):
        pass
    return None
