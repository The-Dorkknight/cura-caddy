# Cura Caddy - Copyright (c) 2026 Matthew Armstrong (The-Dorkknight)
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Geometry for Cura Caddy. No Cura imports, so it can be tested on its own.

Everything is in millimetres, V is float64 (n, 3), F is int64 (m, 3), any axis may be "up".
An edit is always one small "tool" solid that is cut from, or joined to, the part. That tool can
be fused now (Manifold boolean) or handed to CuraEngine as a live volume, so both routes share
the same code.
"""
import json
import math
import struct

import numpy as np

EPS = 0.02          # overshoot into thin air, so a cut never shares a face with the part
SINK = 0.05         # how far a joined volume sinks into the part
SMOOTH_DEG = 31.0   # facets of a round thing meet at less than this (a 12-sided circle is 30)
SHARP_DEG = 28.0    # an edge is an edge from here up
MIN_LEN = 0.2

_manifold = None


class GeomError(Exception):
    """args[0] is plain English for the user."""


class NotSolid(GeomError):
    pass


def set_manifold(module):
    """The plug-in passes its bundled manifold3d in; tests can rely on the import."""
    global _manifold
    _manifold = module


def _m3d():
    global _manifold
    if _manifold is None:
        try:
            import manifold3d
        except ImportError as e:
            raise NotSolid("The solid-geometry library is not available on this computer.") from e
        _manifold = manifold3d
    return _manifold


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def signed_volume(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


# ------------------------------------------------------------------ mesh with neighbours

def _weld(V, F, tol):
    """Join equal corners. Returns V, F and whether every edge has exactly two triangles."""
    key = np.round(V / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    V, F = V[first], inv.reshape(-1)[F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    e = np.sort(np.stack([F, np.roll(F, -1, 1)], 2).reshape(-1, 2), 1)
    c = np.sort(e[:, 0] * (len(V) + 1) + e[:, 1])
    ok = len(c) > 0 and len(c) % 2 == 0 and bool((c[::2] == c[1::2]).all() and (c[2::2] != c[1:-1:2]).all())
    return V, F, ok


def _labels(n, a, b):
    """Connected groups among n things joined in pairs (a, b). Plain numpy: Cura's bundled
    libraries come and go between versions."""
    lab = np.arange(n)
    while True:
        la, lb = lab[a], lab[b]
        m = la != lb
        if not m.any():
            return lab
        lab[np.maximum(la[m], lb[m])] = np.minimum(la[m], lb[m])    # hook on to a lower group
        while True:                                                 # then point straight at its head
            up = lab[lab]
            if (up == lab).all():
                break
            lab = up


class Topo:
    def __init__(self, V, F):
        V = np.asarray(V, float).reshape(-1, 3)
        F = np.arange(len(V)).reshape(-1, 3) if F is None else np.asarray(F, np.int64).reshape(-1, 3)
        if len(F) == 0:
            raise GeomError("This model has no surface to work on.")
        best = None
        for tol in (1e-4, 1e-6):        # close corners can be welded into a pinch: then weld less
            w = _weld(V, F, tol)
            if best is None or w[2]:
                best = w
            if w[2]:
                break
        V, F, _ok = best
        if len(F) == 0:
            raise GeomError("This model has no surface to work on.")
        if signed_volume(V - V.mean(0), F) < 0:     # mirrored in Cura
            F = F[:, ::-1]
        self.V, self.F = V, F
        cr = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        ln = np.linalg.norm(cr, axis=1)
        self.area = ln / 2
        self.N = cr / np.maximum(ln, 1e-15)[:, None]
        # half-edges: tri i, corner k runs F[i,k] -> F[i,k+1]
        he = np.stack([F, np.roll(F, -1, axis=1)], axis=2).reshape(-1, 2)
        self.he = he
        lo, hi = he.min(1), he.max(1)
        code = lo * (len(V) + 1) + hi
        order = np.argsort(code, kind="stable")
        c = code[order]
        starts = np.flatnonzero(np.r_[True, c[1:] != c[:-1]])
        counts = np.diff(np.r_[starts, len(c)])
        ok = counts == 2
        s = starts[ok]
        self.closed = bool(ok.all())
        self.pair = np.stack([order[s], order[s + 1]], 1)       # the two half-edges of an edge
        self.opp = np.full(len(he), -1, np.int64)
        self.opp[self.pair[:, 0]] = self.pair[:, 1]
        self.opp[self.pair[:, 1]] = self.pair[:, 0]
        ta, tb = self.pair[:, 0] // 3, self.pair[:, 1] // 3
        self.edge_tris = np.stack([ta, tb], 1)
        cosang = np.clip(np.einsum("ij,ij->i", self.N[ta], self.N[tb]), -1, 1)
        self.edge_deg = np.degrees(np.arccos(cosang))
        self._man = None
        self._sharp = None

    @property
    def bounds(self):
        return self.V.min(0), self.V.max(0)

    def manifold(self):
        if self._man is None:
            m = _m3d()
            if self.closed:
                man = _solid(m, self.V, self.F)
                if man is not None and man.status() == m.Error.NoError and not man.is_empty():
                    self._man = man
            if self._man is None:
                self._man = False
        if self._man is False:
            raise NotSolid("This model has gaps or overlapping surfaces, so it can't be fused.")
        return self._man

    def raycast_behind(self, origin, direction, plane):
        """raycast() on the part as the section view shows it. "cap" when the cut itself is hit."""
        o, d = np.asarray(origin, float), _unit(direction)
        if plane.side(o) > 0:
            down = float(d @ plane.n)
            if down > -1e-9:
                return None
            o = o + d * (plane.side(o) / -down + 1e-6)
        hit = self.raycast(o, d)
        if hit is None or plane.side(hit[1]) > 1e-6:
            return None
        return "cap" if self.N[hit[0]] @ d > 0 else hit

    def raycast(self, origin, direction):
        o, d = np.asarray(origin, float), _unit(direction)
        a = self.V[self.F[:, 0]]
        e1, e2 = self.V[self.F[:, 1]] - a, self.V[self.F[:, 2]] - a
        p = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, p)
        with np.errstate(divide="ignore", invalid="ignore"):
            inv = 1.0 / det
            t0 = o - a
            u = np.einsum("ij,ij->i", t0, p) * inv
            q = np.cross(t0, e1)
            v = q @ d * inv
            t = np.einsum("ij,ij->i", e2, q) * inv
            hit = (np.abs(det) > 1e-14) & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-9)
        if not hit.any():
            return None
        t = np.where(hit, t, np.inf)
        i = int(np.argmin(t))
        return i, o + d * t[i]

    def inside(self, p):
        """Winding number by solid angle: fine on meshes with small gaps too."""
        T = self.V[self.F] - np.asarray(p, float)
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        la, lb, lc = (np.linalg.norm(x, axis=1) for x in (a, b, c))
        num = np.einsum("ij,ij->i", a, np.cross(b, c))
        den = la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la \
            + np.einsum("ij,ij->i", c, a) * lb
        return float(np.arctan2(num, den).sum() / (2 * math.pi)) > 0.5

    def component(self, start, tri_mask, edge_mask=None):
        """Triangles joined to `start` through allowed triangles (and edges)."""
        ids = np.flatnonzero(tri_mask)
        back = np.full(len(self.F), -1, np.int64)
        back[ids] = np.arange(len(ids))
        e = self.edge_tris
        keep = tri_mask[e[:, 0]] & tri_mask[e[:, 1]]
        if edge_mask is not None:
            keep &= edge_mask
        lab = _labels(len(ids), back[e[keep, 0]], back[e[keep, 1]])
        return ids[lab == lab[back[start]]]


# ------------------------------------------------------------------ faces

class Region:
    def __init__(self, topo, tris, kind):
        self.topo, self.tris, self.kind = topo, np.asarray(tris), kind
        self.area = float(topo.area[self.tris].sum())
        self.normal = _unit((topo.N[self.tris] * topo.area[self.tris][:, None]).sum(0))
        self.axis = self.radius = None
        self.concave = False
        self.full = True
        self.origin = topo.V[np.unique(topo.F[self.tris])].mean(0)
        self._loops = None

    @property
    def verts(self):
        return self.topo.V[np.unique(self.topo.F[self.tris])]

    def boundary(self):
        """Directed boundary edges (vertex index pairs), part on the left."""
        t = self.topo
        inr = np.zeros(len(t.F), bool)
        inr[self.tris] = True
        he = (self.tris[:, None] * 3 + np.arange(3)).reshape(-1)
        o = t.opp[he]
        out = (o < 0) | ~inr[np.where(o < 0, 0, o) // 3]
        return t.he[he[out]]

    @property
    def loops(self):
        if self._loops is None:
            self._loops = [self.topo.V[l] for l in _link(self.boundary())]
        return self._loops

    @property
    def label(self):
        if self.kind == "plane":
            f = frame_for(self)
            uv = f.to2d(self.verts)
            w, h = np.ptp(uv, axis=0)
            return "Flat face %s x %s mm" % (_n(w), _n(h))
        if self.kind == "cylinder":
            if not self.full:
                return "Rounded edge R%s mm" % _n(self.radius)
            return "%s \u00d8%s mm" % ("Hole" if self.concave else "Round post", _n(self.radius * 2))
        return "Curved face"


def _n(x):
    return ("%.2f" % x).rstrip("0").rstrip(".")


def _link(edges):
    nxt = {}
    for a, b in edges.tolist():
        nxt.setdefault(a, []).append(b)
    loops = []
    while nxt:
        a0 = next(iter(nxt))
        loop, a = [a0], a0
        while a in nxt:
            b = nxt[a].pop()
            if not nxt[a]:
                del nxt[a]
            if b == a0:
                break
            loop.append(b)
            a = b
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def region_at(topo, tri):
    tri = int(tri)
    n, p = topo.N[tri], topo.V[topo.F[tri, 0]]
    flat = topo.N @ n > math.cos(math.radians(0.6))
    d = np.abs((topo.V - p) @ n)
    flat &= (d[topo.F] < 0.01).all(1)
    flat[tri] = True
    tris = topo.component(tri, flat)
    cyl = _cylinder(topo, tri, tris)
    if cyl is not None:
        return cyl
    r = Region(topo, tris, "plane")
    smooth = topo.edge_deg < SMOOTH_DEG
    if len(tris) < len(topo.F):        # one facet of an organic surface: every side carries on smoothly
        inr = np.zeros(len(topo.F), bool)
        inr[tris] = True
        x = inr[topo.edge_tris[:, 0]] ^ inr[topo.edge_tris[:, 1]]
        if x.any() and smooth[x].all() and r.area < 0.02 * topo.area.sum():
            r.kind = "other"
    return r


def _circle3(a, b, c):
    m = 2 * np.array([b - a, c - a])
    rhs = np.array([b @ b - a @ a, c @ c - a @ a])
    if abs(np.linalg.det(m)) < 1e-9:
        return None
    ctr = np.linalg.solve(m, rhs)
    return ctr, float(np.linalg.norm(a - ctr))


def _basis(axis):
    axis = _unit(axis)
    h = np.eye(3)[int(np.argmin(np.abs(axis)))]
    x = _unit(np.cross(h, axis))
    return x, np.cross(axis, x), axis


def _cylinder(topo, tri, tris):
    inr = np.zeros(len(topo.F), bool)
    inr[tris] = True
    et, deg = topo.edge_tris, topo.edge_deg
    x = (inr[et[:, 0]] ^ inr[et[:, 1]]) & (deg > 0.6) & (deg < SMOOTH_DEG)
    cand = et[x]
    nb = np.where(inr[cand[:, 0]], cand[:, 1], cand[:, 0])
    n = topo.N[tri]
    tried = []
    for t2 in nb[:24]:
        ax = _unit(np.cross(n, topo.N[t2]))
        if any(abs(ax @ q) > 0.9999 for q in tried):
            continue
        tried.append(ax)
        bx, by, ax = _basis(ax)
        B = np.stack([bx, by], 1)
        P = topo.V[np.unique(topo.F[tris])] @ B
        Q = topo.V[topo.F[t2]] @ B
        along = P @ _unit(P[np.argmax(np.linalg.norm(P - P[0], axis=1))] - P[0]) if len(P) > 1 else None
        a, b = P[np.argmin(along)], P[np.argmax(along)]
        far = Q[np.argmax(np.minimum(np.linalg.norm(Q - a, axis=1), np.linalg.norm(Q - b, axis=1)))]
        c = _circle3(a, b, far)
        if c is None or not 0.05 < c[1] < 2000:
            continue
        ctr, R = c
        tol = max(0.02, 0.004 * R)
        near = np.abs(np.linalg.norm(topo.V @ B - ctr, axis=1) - R) < tol
        mask = near[topo.F].all(1) & (np.abs(topo.N @ ax) < 0.02)
        mask[tri] = True
        got = topo.component(tri, mask, deg < SMOOTH_DEG)
        # how much of the turn is covered?
        uv = topo.V[topo.F[got]] @ B - ctr
        ang = np.arctan2(uv[..., 1], uv[..., 0])
        mid = np.arctan2(uv.mean(1)[:, 1], uv.mean(1)[:, 0])
        rel = (ang - mid[:, None] + math.pi) % (2 * math.pi) - math.pi
        bins = np.zeros(720, bool)
        facets = np.unique(np.round(topo.N[got] / 0.01), axis=0)
        for m0, lo, hi in np.unique(np.round(np.stack([mid, rel.min(1), rel.max(1)], 1), 4), axis=0):
            i0, i1 = int((m0 + lo) / math.pi * 360), int((m0 + hi) / math.pi * 360) + 1
            bins[np.arange(i0, i1 + 1) % 720] = True
        if len(facets) < 4:
            continue
        r = Region(topo, got, "cylinder")
        # refit on all vertices
        W = np.unique(topo.F[got])
        U = topo.V[W] @ B
        A = np.c_[2 * U, np.ones(len(U))]
        s = np.linalg.lstsq(A, (U ** 2).sum(1), rcond=None)[0]
        ctr = s[:2]
        r.radius = float(math.sqrt(max(s[2] + ctr @ ctr, 1e-12)))
        r.axis = ax
        z = topo.V[W] @ ax
        r.z = (float(z.min()), float(z.max()))
        r.origin = B @ ctr + ax * (sum(r.z) / 2)
        cen = topo.V[topo.F[got]].mean(1) @ B - ctr
        r.concave = bool((np.einsum("ij,ij->i", topo.N[got] @ B, cen) * topo.area[got]).sum() < 0)
        r.full = bins.mean() > 0.97
        r.segments = len(facets)
        r.normal = topo.N[tri]
        return r
    return None


class Frame:
    """Flat drawing board on a face. n points out of the part."""

    def __init__(self, o, x, y, n):
        self.o, self.x, self.y, self.n = (np.asarray(v, float) for v in (o, x, y, n))

    def to2d(self, P):
        P = np.atleast_2d(P) - self.o
        return np.stack([P @ self.x, P @ self.y], 1)

    def to3d(self, uv, w=0.0):
        uv = np.atleast_2d(np.asarray(uv, float))
        return self.o + uv[:, :1] * self.x + uv[:, 1:2] * self.y + np.asarray(w, float).reshape(-1, 1) * self.n


def frame_for(region, up_hint=None):
    """x follows the longest straight side; the origin is the middle of the face."""
    n = region.normal
    be = region.boundary()
    V = region.topo.V
    d = V[be[:, 1]] - V[be[:, 0]]
    d -= np.outer(d @ n, n)
    ln = np.linalg.norm(d, axis=1)
    best = None
    if len(ln):
        u = d / np.maximum(ln, 1e-12)[:, None]
        bx, by, _ = _basis(n)
        ang = np.round(np.degrees(np.arctan2(u @ by, u @ bx)) % 90, 1) % 90
        k, inv = np.unique(ang, return_inverse=True)
        tot = np.bincount(inv.reshape(-1), ln)
        if tot.max() > 0.12 * ln.sum():
            best = u[np.flatnonzero(inv.reshape(-1) == np.argmax(tot))[0]]
    if best is None:
        best = _basis(n)[0]
    opts = [best, np.cross(n, best)]
    opts += [-o for o in opts]
    if up_hint is not None:                 # keep the drawing the right way up on walls
        up = np.asarray(up_hint, float)
        up = up - (up @ n) * n
        if np.linalg.norm(up) > 0.1:
            x = max(opts, key=lambda o: np.cross(n, o) @ up)
        else:
            x = max(opts, key=lambda o: o @ np.array([1.0, 0.01, 0.001]))
    else:
        x = max(opts, key=lambda o: o @ np.array([1.0, 0.01, 0.001]))
    f = Frame(region.origin, _unit(x), _unit(np.cross(n, x)), n)
    uv = f.to2d(region.verts)
    f.o = f.to3d((uv.min(0) + uv.max(0)) / 2)[0]
    return f


# ------------------------------------------------------------------ edits

class Edit:
    def __init__(self, op, tool, label):
        V, F = tool
        if signed_volume(V - V.mean(0), F) < 0:
            F = F[:, ::-1]
        self.op, self.tool, self.label = op, (V, F), label

    def apply(self, topo):
        return boolean(topo, [self])


def _solid(m, V, F):
    """A Manifold, or None when the mesh is closed but inside-out in places."""
    try:
        return m.Manifold(m.Mesh64(np.ascontiguousarray(V, dtype=np.float64),
                                   np.ascontiguousarray(F.astype(np.uint64))))
    except (m.ManifoldError, RuntimeError, ValueError):
        return None


def boolean(topo, edits):
    """Fuse edits into the part, in order. Returns (V, F)."""
    return _finish(fused(topo, edits))


def fused(topo, edits):
    """The part with its edits as a Manifold, not yet turned back into triangles for Cura."""
    m = _m3d()
    man = topo.manifold()
    for e in edits:
        w = Topo(*e.tool)                       # welded: volumes read back from Cura have loose corners
        t = _solid(m, w.V, w.F)
        if t is None or t.status() != m.Error.NoError:
            raise GeomError("That shape crosses over itself. Try a smaller size.")
        man = man - t if e.op == "cut" else man + t
    if man.status() != m.Error.NoError:
        raise GeomError("The solid came out broken, so nothing was changed.")
    return man


def _finish(man):
    out = None
    for tol in (1e-4, 1e-3, 4e-3):      # Cura stores 32-bit numbers: check the solid survives that
        q = man.simplify(tol)
        if q.is_empty() or q.volume() < 1e-3:
            raise GeomError("Nothing would be left of the part, so nothing was changed.")
        x = q.to_mesh64()
        V, F = np.array(x.vert_properties[:, :3]), np.array(x.tri_verts, np.int64)
        if out is None:
            out = V, F
        V32 = np.float32(V).astype(float)
        if _weld(V32, F, 1e-4)[2] or _weld(V32, F, 1e-6)[2]:
            return V, F
    return out


def _prism_from_tris(P, F, vec):
    """Prism over a flat triangle patch: works with any outline and any holes."""
    ids, inv = np.unique(F, return_inverse=True)
    f = inv.reshape(-1, 3)
    k = len(ids)
    he = np.stack([f, np.roll(f, -1, 1)], 2).reshape(-1, 2)
    fw = set(map(tuple, he.tolist()))
    b = np.array([e for e in fw if (e[1], e[0]) not in fw])
    V = np.r_[P[ids], P[ids] + vec]
    s1 = np.stack([b[:, 0], b[:, 1], b[:, 1] + k], 1)
    s2 = np.stack([b[:, 0], b[:, 1] + k, b[:, 0] + k], 1)
    return V, np.r_[f[:, ::-1], f + k, s1, s2]


def _clear_of_walls(topo, region):
    """The face's corners nudged 0.002 mm into thin air past every outside wall.

    A cut whose side lies exactly in a wall can leave a skin a few nanometres thick there.
    """
    P, n = topo.V.copy(), region.normal
    inr = np.zeros(len(topo.F), bool)
    inr[region.tris] = True
    he = (region.tris[:, None] * 3 + np.arange(3)).reshape(-1)
    o = topo.opp[he]
    he = he[(o < 0) | ~inr[np.where(o < 0, 0, o) // 3]]
    he = he[topo.opp[he] >= 0]
    if not len(he):
        return P
    B = topo.N[topo.opp[he] // 3]
    air = _convex(topo, he) & (np.abs(B @ n) < 0.02)        # only walls that go straight down
    rows = {}
    for (a, b), w, ok in zip(topo.he[he].tolist(), B, air):
        for v in (a, b):
            rows.setdefault(v, []).append((w, 0.002 if ok else 0.0))
    for v, r in rows.items():
        A = np.array([x[0] - (x[0] @ n) * n for x in r])
        A /= np.maximum(np.linalg.norm(A, axis=1), 1e-9)[:, None]
        d = np.linalg.pinv(A, rcond=0.05) @ np.array([x[1] for x in r])
        k = np.linalg.norm(d)
        P[v] += d * min(1.0, 0.01 / k) if k > 0 else 0.0
    return P


class Plane:
    """A cutting plane: n points at the side that is taken away in the view."""

    def __init__(self, point, normal):
        self.point, self.n = np.asarray(point, float), _unit(normal)
        self.off = float(self.point @ self.n)

    def side(self, p):
        return float(np.asarray(p, float) @ self.n) - self.off


def tilted(normal, a_deg, b_deg):
    """The normal leaned over by two angles, about the plane's own two directions."""
    x, y, n = _basis(normal)
    a, b = math.radians(a_deg), math.radians(b_deg)
    v = n * math.cos(a) + np.cross(x, n) * math.sin(a)
    return _unit(v * math.cos(b) + np.cross(y, v) * math.sin(b) + y * (y @ v) * (1 - math.cos(b)))


def section(man, plane):
    """What is left behind the plane: (V, F, cap), cap marking the triangles in the cut itself."""
    x = man.trim_by_plane(tuple(-plane.n), -plane.off).to_mesh64()
    V, F = np.array(x.vert_properties[:, :3]), np.array(x.tri_verts, np.int64).reshape(-1, 3)
    if not len(F):
        return V, F, np.zeros(0, bool)
    d = np.abs(V @ plane.n - plane.off) < 1e-3
    return V, F, d[F].all(1)


def section_open(topo, plane):
    """The same for a part that isn't watertight: sliced open, but with no cap to fill the cut."""
    d = topo.V @ plane.n - plane.off
    T, D = topo.V[topo.F], d[topo.F]
    low = (D <= 0).sum(1)
    out = [T[low == 3]]
    for count in (1, 2):
        t, e = T[low == count], D[low == count]
        if not len(t):
            continue
        lone = np.argmax((e <= 0) if count == 1 else (e > 0), axis=1)
        i = np.arange(len(t))
        a, b, c = (t[i, (lone + k) % 3] for k in range(3))
        da, db, dc = (e[i, (lone + k) % 3][:, None] for k in range(3))
        ab, ac = a + (b - a) * da / (da - db), a + (c - a) * da / (da - dc)
        out += [np.stack([a, ab, ac], 1)] if count == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    V = np.concatenate(out).reshape(-1, 3)
    return V, np.arange(len(V)).reshape(-1, 3), np.zeros(len(V) // 3, bool)


def clip_lines(V, I, plane):
    """Cut a set of lines (I holds pairs of corners) open at a plane.

    Hidden lines are kept but shrunk to nothing, so every line keeps its place in the list: Cura
    finds its layers by counting. Returns V, I and, for each corner, which old corner it came from.
    """
    V = np.asarray(V, np.float32)
    P = np.asarray(I).reshape(-1, 2).copy()
    d = (V @ plane.n.astype(np.float32) - np.float32(plane.off))[P]
    out = d > 0
    gone = out.all(1)
    P[gone, 1] = P[gone, 0]
    cross = np.flatnonzero(out[:, 0] != out[:, 1])
    src = np.arange(len(V))
    if len(cross):
        k = np.where(out[cross, 0], 0, 1)               # the end that is cut away
        a, b = P[cross, k], P[cross, 1 - k]
        t = d[cross, k] / (d[cross, k] - d[cross, 1 - k])
        P[cross, k] = len(V) + np.arange(len(cross))
        V = np.r_[V, V[a] + (V[b] - V[a]) * t[:, None]].astype(np.float32)
        src = np.r_[src, a]
    return V, P.reshape(np.shape(I)), src


def plane_cut(man, plane):
    """Both halves, each a closed solid: (behind the plane, in front of it)."""
    front, back = man.split_by_plane(tuple(plane.n), plane.off)
    if front.is_empty() or back.is_empty() or min(front.volume(), back.volume()) < 1e-3:
        raise GeomError("The plane misses the part. Move it until it crosses the model.")
    return _finish(back), _finish(front)


def beyond_plane(topo, plane):
    """A block covering everything in front of the plane, for cutting parts that can't be fused."""
    lo, hi = topo.bounds
    r = float(np.linalg.norm(hi - lo)) + 2.0
    x, y, n = _basis(plane.n)
    c = (lo + hi) / 2
    c = c - n * plane.side(c)
    if np.cross(x, y) @ n < 0:
        x, y = y, x
    f = Frame(c, x, y, n)
    return Edit("cut", _prism_from_tris(f.to3d([(-r, -r), (r, -r), (r, r), (-r, r)]),
                                        np.array([[0, 1, 2], [0, 2, 3]]), n * r), "Plane cut")


def lay_flat(V, normal, down=(0.0, -1.0, 0.0)):
    """Turn V so that `normal` points down on to the plate."""
    a, b = _unit(normal), _unit(down)
    c = float(a @ b)
    if c > 1 - 1e-12:
        return V.copy()
    if c < -1 + 1e-9:
        u = _basis(b)[0]
        return V @ (2 * np.outer(u, u) - np.eye(3))
    w = np.cross(a, b)
    K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    return V @ (np.eye(3) + K + K @ K / (1 + c)).T


def _whole_top(topo, region, depth):
    """For a top whose sides slope outwards (a cone, a dome, a chamfered block).

    Pushing only the face's own outline down would leave a sharp rim standing round the pit. Take
    everything above the new level instead, but only while that is nothing more than this top.
    """
    n = region.normal
    be = region.boundary()
    inr = np.zeros(len(topo.F), bool)
    inr[region.tris] = True
    he = (region.tris[:, None] * 3 + np.arange(3)).reshape(-1)
    o = topo.opp[he]
    he = he[(o >= 0) & ~inr[np.where(o < 0, 0, o) // 3]]
    if len(he) != len(be) or not _convex(topo, he).all():
        return None
    if not (topo.N[topo.opp[he] // 3] @ n > 0.02).any():
        return None
    try:
        man = topo.manifold()
    except NotSolid:
        return None
    m = _m3d()
    level = float(region.origin @ n)
    x, y, _ = _basis(n)
    x, y = (x, y) if np.cross(x, y) @ n > 0 else (y, x)
    R = np.stack([x, y, n])
    parts = man.transform(np.c_[R, [0, 0, -(level - depth)]]).trim_by_plane((0, 0, 1), 0.0).decompose()
    seed = R @ topo.V[topo.F[region.tris[int(np.argmax(topo.area[region.tris]))]]].mean(0)
    for part in parts:
        q = part.to_mesh64()
        V, F = np.asarray(q.vert_properties)[:, :3], np.asarray(q.tri_verts).astype(np.int64)
        N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        A = np.linalg.norm(N, axis=1)
        up = N[:, 2] > 0.9998 * A
        top = up & (np.abs(V[F][:, :, 2] - depth) < 0.01).all(1)
        T = V[F[top]][:, :, :2]
        if not len(T):
            continue
        e = [(T[:, (k + 1) % 3] - T[:, k], seed[:2] - T[:, k]) for k in range(3)]
        if not np.all([a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] >= -1e-6 for a, b in e], axis=0).any():
            continue                                    # some other body at the same height
        if V[:, 2].max() > depth + 0.01 or A[up & ~top].sum() / 2 > 0.5:
            return None                                 # a taller neighbour or a ledge is attached
        shadow = part.project().offset(0.002, m.JoinType.Miter).simplify(0.0005)
        solid = shadow.extrude(depth + EPS).to_mesh64()
        P = np.asarray(solid.vert_properties)[:, :3] + [0, 0, level - depth]
        return P @ R, np.asarray(solid.tri_verts).astype(np.int64)
    return None


def push_pull(topo, region, dist):
    dist = float(dist)
    if abs(dist) < 1e-3:
        raise GeomError("Drag the arrow or type a distance first.")
    if region.kind == "cylinder":
        # pulling a hole's wall towards you makes the hole smaller
        s = -1 if region.concave else 1
        return resize_cylinder(topo, region, 2 * (region.radius + s * dist))
    if region.kind != "plane":
        raise GeomError("That face is curved. Push/Pull works on flat faces, holes and round posts.")
    if dist > 0:
        V, F = _prism_from_tris(topo.V, topo.F[region.tris], region.normal * dist)
    elif (cap := _whole_top(topo, region, -dist)) is not None:
        V, F = cap
    else:                                       # start a hair above the face, for the same reason
        up = region.normal * EPS
        V, F = _prism_from_tris(_clear_of_walls(topo, region) + up, topo.F[region.tris],
                                region.normal * dist - up)
    return Edit("join" if dist > 0 else "cut", (V, F),
                "%s %s mm" % ("Pull" if dist > 0 else "Push", _n(abs(dist))))


def _tube(region, r_in, r_out, z0, z1, planes=(None, None)):
    """Ring (or solid cylinder when r_in is 0) round the region's axis."""
    bx, by, ax = _basis(region.axis)
    c = region.origin - ax * (region.origin @ ax)
    n = int(np.clip(max(region.segments, 2 * math.pi * r_out / 0.6), 32, 256))
    a = np.arange(n) * 2 * math.pi / n
    ring = np.cos(a)[:, None] * bx + np.sin(a)[:, None] * by

    def at(r, z, plane):
        P = c + ring * r + ax * z
        if plane is not None:           # slanted mouth: slide along the axis on to it
            q, pn = plane
            P = P + ax * (((q - P) @ pn) / (ax @ pn))[:, None]
        return P
    o0, o1 = at(r_out, z0, planes[0]), at(r_out, z1, planes[1])
    i = np.arange(n)
    j = (i + 1) % n
    quad = lambda p, q, r, s: np.r_[np.stack([p, q, r], 1), np.stack([p, r, s], 1)]
    if r_in <= 0:
        V = np.r_[o0, o1, [c + ax * z0], [c + ax * z1]]
        F = np.r_[quad(i, j, j + n, i + n), np.stack([j, i, np.full(n, 2 * n)], 1),
                  np.stack([i + n, j + n, np.full(n, 2 * n + 1)], 1)]
        return V, F
    V = np.r_[o0, o1, at(r_in, z0, planes[0]), at(r_in, z1, planes[1])]
    F = np.r_[quad(i, j, j + n, i + n), quad(j + 2 * n, i + 2 * n, i + 3 * n, j + 3 * n),
              quad(j, i, i + 2 * n, j + 2 * n), quad(i + n, j + n, j + 3 * n, i + 3 * n)]
    return V, F


def _mouth(region, end):
    """The rim at one end: (flat?, plane or None if square to the axis, spread)."""
    ax = region.axis
    pts = []
    for l in region.loops:
        z = l @ ax
        if abs(z.mean() - region.z[end]) < abs(z.mean() - region.z[1 - end]):
            pts.append(l)
    if not pts:
        return True, None, 0.0
    P = np.concatenate(pts)
    z = P @ ax
    spread = float(np.ptp(z))
    if spread < 0.02:
        return True, None, spread
    c = P.mean(0)
    n = np.linalg.svd(P - c, full_matrices=False)[2][2]
    flat = float(np.abs((P - c) @ n).max()) < 0.03 and abs(n @ ax) > 0.2
    return flat, (c, n), spread


def resize_cylinder(topo, region, new_diameter):
    if region.kind != "cylinder":
        raise GeomError("Pick a hole or a round post to set a diameter.")
    if not region.full:
        raise GeomError("That is a rounded edge, not a full hole or post, so it has no diameter to change.")
    r, R = float(new_diameter) / 2, region.radius
    if r < 0.1:
        raise GeomError("The diameter has to be at least 0.2 mm.")
    if abs(r - R) < 1e-3:
        raise GeomError("It already has that diameter.")
    ax, (z0, z1) = region.axis, region.z
    m0, m1 = _mouth(region, 0), _mouth(region, 1)
    grow = r > R
    what = "Hole" if region.concave else "Post"
    label = "%s \u00d8%s \u2192 \u00d8%s mm" % (what, _n(2 * R), _n(2 * r))
    cut = grow == region.concave
    if not cut:                             # adding plastic: ends must finish exactly at the rims
        if not (m0[0] and m1[0]):
            raise GeomError("The end of this %s is on a curved surface, so it can't be made %s cleanly."
                            % (what.lower(), "smaller" if region.concave else "bigger"))
        lo, hi = (r, R + SINK) if region.concave else (R - min(SINK, R / 4), r)
        return Edit("join", _tube(region, lo, hi, z0, z1, (m0[1], m1[1])), label)
    # removing plastic: overshoot where the end is open, stop dead where it is blind
    c = region.origin - ax * (region.origin @ ax)
    side = _basis(ax)[0] * (0.0 if region.concave else (r + R) / 2)
    ends = []
    for z, sgn, mo in ((z0, -1, m0), (z1, 1, m1)):
        closed = topo.inside(c + side + ax * (z + sgn * 0.05))
        extra = 0.0 if closed else EPS + mo[2] * max(1.0, r / R)
        ends.append(z + sgn * extra)
    if region.concave:
        return Edit("cut", _tube(region, 0, r, *ends), label)
    return Edit("cut", _tube(region, r, R + SINK, *ends), label)


# ------------------------------------------------------------------ edges: chamfer and fillet

class Chain:
    def __init__(self, topo, hes, closed):
        self.topo, self.hes, self.closed = topo, np.asarray(hes), closed
        v = topo.he[self.hes]
        idx = v[:, 0] if closed else np.r_[v[:, 0], v[-1, 1]]
        self.points = topo.V[idx]
        self.length = float(np.linalg.norm(topo.V[v[:, 1]] - topo.V[v[:, 0]], axis=1).sum())
        self.convex = bool(_convex(topo, self.hes[:1])[0])

    @property
    def label(self):
        return "%s edge, %s mm%s" % ("Outside" if self.convex else "Inside", _n(self.length),
                                     " all round" if self.closed else "")


def _convex(topo, hes):
    A, B = hes // 3, topo.opp[hes] // 3
    v = topo.he[hes]
    d = topo.V[v[:, 1]] - topo.V[v[:, 0]]
    return np.einsum("ij,ij->i", np.cross(topo.N[A], topo.N[B]), d) > 0


def _sharp(topo):
    if topo._sharp is None:
        s = topo.pair[(topo.edge_deg >= SHARP_DEG) & (topo.edge_deg < 179)]
        by = {}
        both = s.reshape(-1)
        for h, (a, _) in zip(both.tolist(), topo.he[both].tolist()):
            by.setdefault(a, []).append(h)
        topo._sharp = (s[:, 0], by)
    return topo._sharp


def chain_at(topo, point, whole_loop=False, tri=None):
    """Nearest sharp edge to a point, followed while it runs on smoothly.

    whole_loop goes right round the flat face instead, corners included; `tri` says which face
    was clicked, otherwise the bigger neighbour is used.
    """
    hes, by = _sharp(topo)
    if not len(hes):
        raise GeomError("There are no sharp edges on this model.")
    p = np.asarray(point, float)
    v = topo.he[hes]
    a, d = topo.V[v[:, 0]], topo.V[v[:, 1]] - topo.V[v[:, 0]]
    t = np.clip(np.einsum("ij,ij->i", p - a, d) / np.maximum((d * d).sum(1), 1e-18), 0, 1)
    h = int(hes[np.argmin(((a + d * t[:, None] - p) ** 2).sum(1))])
    if whole_loop:
        faces = [region_at(topo, h // 3), region_at(topo, topo.opp[h] // 3)]
        faces = [f for f in faces if f.kind == "plane"] or None
        if faces is None:
            raise GeomError("That edge does not border a flat face, so there is no loop to follow.")
        pick = [f for f in faces if tri is not None and tri in f.tris]
        face = pick[0] if pick else max(faces, key=lambda f: f.area)
        e = {tuple(x) for x in face.boundary().tolist()}
        key = tuple(topo.he[h]) if tuple(topo.he[h]) in e else tuple(topo.he[topo.opp[h]])
        loop = next((l for l in _link(np.array(sorted(e))) if key[0] in l and key[1] in l), None)
        if loop is None:
            raise GeomError("Could not follow that edge all the way round.")
        look = {tuple(topo.he[x]): x for x in (face.tris[:, None] * 3 + np.arange(3)).reshape(-1).tolist()}
        out = np.array([look[(loop[i], loop[(i + 1) % len(loop)])] for i in range(len(loop))])
        if (topo.opp[out] < 0).any():
            raise GeomError("There is a gap in the model along that edge.")
        cv = _convex(topo, out)
        if cv.any() and not cv.all():
            raise GeomError("Part of that loop is an outside edge and part an inside edge. "
                            "Untick 'whole loop' and do them one at a time.")
        return Chain(topo, out, True)

    cv0 = bool(_convex(topo, np.array([h]))[0])

    def direction(x):
        a, b = topo.he[x]
        return _unit(topo.V[b] - topo.V[a])

    def walk(h0, used):
        out, cur = [], h0
        while True:
            b, dcur, best = topo.he[cur][1], direction(cur), None
            for x in by.get(b, []):
                if min(x, topo.opp[x]) in used and x != h0:
                    continue
                if x == topo.opp[cur]:
                    continue
                c = float(direction(x) @ dcur)
                if c > math.cos(math.radians(35)) and (best is None or c > best[0]) \
                        and bool(_convex(topo, np.array([x]))[0]) == cv0:
                    best = (c, x)
            if best is None:
                return out, False
            if best[1] == h0:
                return out, True
            cur = best[1]
            used.add(min(cur, topo.opp[cur]))
            out.append(cur)
    used = {min(h, topo.opp[h])}
    fwd, closed = walk(h, used)
    if closed:
        return Chain(topo, [h] + fwd, True)
    back, _ = walk(int(topo.opp[h]), used)
    return Chain(topo, [int(topo.opp[x]) for x in back[::-1]] + [h] + fwd, False)


def _merge_straight(topo, hes, closed):
    """Collapse runs of collinear edges between the same two faces."""
    out = []
    for h in hes.tolist():
        A, B = topo.N[h // 3], topo.N[topo.opp[h] // 3]
        a, b = topo.V[topo.he[h][0]], topo.V[topo.he[h][1]]
        if out and A @ out[-1][2] > 0.99999 and B @ out[-1][3] > 0.99999 \
                and _unit(b - a) @ _unit(out[-1][1] - out[-1][0]) > 0.999999:
            out[-1][1] = b
        else:
            out.append([a, b, A, B])
    if closed and len(out) > 2:
        f, l = out[0], out[-1]
        if f[2] @ l[2] > 0.99999 and f[3] @ l[3] > 0.99999 \
                and _unit(f[1] - f[0]) @ _unit(l[1] - l[0]) > 0.999999:
            f[0] = l[0]
            out.pop()
    return out


def blend(topo, chain, size, kind="chamfer"):
    size = float(size)
    if size < 0.05:
        raise GeomError("The size has to be at least 0.05 mm.")
    segs = _merge_straight(topo, chain.hes, chain.closed)
    sg = 1.0 if chain.convex else -1.0
    e = EPS if chain.convex else SINK
    steps = int(np.clip(math.ceil(size * 2), 6, 24)) if kind == "fillet" else 1
    prof, bases, dirs = [], [], []
    for a, b, nA, nB in segs:
        d = _unit(b - a)
        tA, tB = _unit(np.cross(nA, d)), _unit(np.cross(d, nB))
        to = lambda v: np.array([v @ tA, v @ nA])
        a2, na2, b2, nb2 = to(tA), to(nA), to(tB), to(nB)
        cosphi = float(np.clip(a2 @ b2, -1, 1))
        half = math.acos(cosphi) / 2                    # half the angle between the two faces
        if half < math.radians(8) or half > math.radians(82):
            raise GeomError("That edge is too flat or too thin for a %s." % kind)
        if kind == "fillet":
            s = size / math.tan(half)
            ctr = np.linalg.solve(np.stack([na2, nb2]), [-sg * size, -sg * size])
            p0, p1 = a2 * s - ctr, b2 * s - ctr
            w = math.acos(float(np.clip(p0 @ p1 / size ** 2, -1, 1)))
            k = np.arange(steps + 1) / steps
            arc = (np.sin((1 - k) * w)[:, None] * p0 + np.sin(k * w)[:, None] * p1) / math.sin(w) + ctr
        else:
            arc = np.stack([a2 * size, b2 * size])
        o = sg * e
        corner = np.linalg.solve(np.stack([na2, nb2]), [o, o])
        prof.append(np.r_[arc, [arc[-1] + nb2 * o], [corner], [arc[0] + na2 * o]])
        bases.append(np.stack([tA, nA]))
        dirs.append(d)
    n, k = len(segs), len(prof[0])
    P = [s[0] for s in segs] + ([] if chain.closed else [segs[-1][1]])

    def joint(p, i, j):
        A = np.r_[bases[i], bases[j]]
        rhs = np.concatenate([prof[i], prof[j]], 1).T       # 4 x k
        return p + (np.linalg.pinv(A, rcond=0.02) @ rhs).T
    rings = []
    if chain.closed:
        for i in range(n):
            rings.append(joint(P[i], i - 1, i))
    else:
        for i in range(n + 1):
            if 0 < i < n:
                rings.append(joint(P[i], i - 1, i))
                continue
            q = 0 if i == 0 else n - 1
            out = -dirs[0] if i == 0 else dirs[-1]
            bis = _unit(segs[q][2] + segs[q][3]) * -sg * min(size, 0.5) * 0.2
            solid = topo.inside(P[i] + out * 0.05 + bis)
            if chain.convex:
                ext = 0.0 if solid else size
            else:
                ext = SINK if solid else 0.0
            rings.append(P[i] + out * ext + prof[q] @ bases[q])
    R = np.array(rings)
    nxt = np.roll(R, -1, 0) if chain.closed else R[1:]
    run = np.einsum("ijk,ik->ij", nxt - R[:len(nxt)], np.array(dirs))
    if (run < -1e-6).any():
        raise GeomError("%s mm is too big for the curve or corner on that edge. Try a smaller size, "
                        "or round the upright corners before the top." % _n(size))
    V = R.reshape(-1, 3)
    F, m = [], len(R)
    for i in range(len(nxt)):
        j = (i + 1) % m
        for q in range(k):
            r = (q + 1) % k
            F += [[i * k + q, i * k + r, j * k + r], [i * k + q, j * k + r, j * k + q]]
    if not chain.closed:
        cap = earclip(prof[0])
        F += [[c[2], c[1], c[0]] for c in cap]
        F += [[x + (m - 1) * k for x in c] for c in earclip(prof[-1])]
    F = np.array(F, np.int64)
    F = _consistent_caps(F, V, chain.closed, m, k)
    return Edit("cut" if chain.convex else "join", (V, F),
                "%s %s mm" % (kind.capitalize(), _n(size)))


def _consistent_caps(F, V, closed, m, k):
    """Caps come from a 2-D outline that may run either way; match them to the sides."""
    if closed:
        return F
    sides = F[:(m - 1) * k * 2]
    caps = F[(m - 1) * k * 2:]
    he = {tuple(x) for x in np.stack([sides, np.roll(sides, -1, 1)], 2).reshape(-1, 2).tolist()}
    bad = any(tuple(x) in he for x in np.stack([caps, np.roll(caps, -1, 1)], 2).reshape(-1, 2).tolist())
    return np.r_[sides, caps[:, ::-1] if bad else caps]


# ------------------------------------------------------------------ sketch

def earclip(P):
    """Triangles of a simple 2-D outline (small ones: a few hundred points at most)."""
    P = np.asarray(P, float)
    idx = list(range(len(P)))
    area = 0.5 * float((P[:, 0] * np.roll(P[:, 1], -1) - P[:, 1] * np.roll(P[:, 0], -1)).sum())
    if area < 0:
        idx.reverse()
    cross = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    out = []
    while len(idx) > 3:
        best = None
        for i in range(len(idx)):
            a, b, c = idx[i - 1], idx[i], idx[(i + 1) % len(idx)]
            pa, pb, pc = P[a], P[b], P[c]
            cr = cross(pa, pb, pc)
            if cr <= 1e-12:
                continue
            Q = P[[q for q in idx if q not in (a, b, c)]]
            s1 = (pb[0] - pa[0]) * (Q[:, 1] - pa[1]) - (pb[1] - pa[1]) * (Q[:, 0] - pa[0])
            s2 = (pc[0] - pb[0]) * (Q[:, 1] - pb[1]) - (pc[1] - pb[1]) * (Q[:, 0] - pb[0])
            s3 = (pa[0] - pc[0]) * (Q[:, 1] - pc[1]) - (pa[1] - pc[1]) * (Q[:, 0] - pc[0])
            if ((s1 >= -1e-12) & (s2 >= -1e-12) & (s3 >= -1e-12)).any():
                continue
            best = i
            break
        if best is None:        # only slivers left
            best = 0
        out.append([idx[best - 1], idx[best], idx[(best + 1) % len(idx)]])
        idx.pop(best)
    out.append(idx)
    return [t[::-1] for t in out] if area < 0 else out


# ------------------------------------------------------------------ what a sketch can snap to

class Features:
    """Straight edges and centres of a flat face, in the face's own 2D.

    edges: [(a, b, outer)], centres: [(uv, radius or None, name)], lo/hi: extent of the face.
    """

    def __init__(self, loops=(), middle="middle of the face"):
        self.edges, self.centres, self.inner = [], [], []
        loops = [np.asarray(l, float) for l in loops]
        self.lo = self.hi = np.zeros(2)
        self.has_face = bool(loops)
        found = [(np.zeros(2), None, middle)]
        if loops:
            outer = max(range(len(loops)), key=lambda i: Polygon(loops[i]).area)
            self.lo, self.hi = loops[outer].min(0), loops[outer].max(0)
            found = [((self.lo + self.hi) / 2, None, middle)]
            for i, loop in enumerate(loops):
                edges, rounds = _outline_parts(loop)
                self.edges += [(a, b, i == outer) for a, b in edges]
                whole = [r for r in rounds if r[2]]
                if i != outer:
                    self.inner.append(loop)
                    found += [(c, r, "centre of the hole") for c, r, _w in whole] or \
                        [((loop.min(0) + loop.max(0)) / 2, None, "middle of the opening")]
                found += [(c, r, "centre of the rounded corner") for c, r, w in rounds if not w]
                if i == outer:
                    found[0] = (found[0][0], whole[0][1] if whole else None, middle)
        for c in found:
            self.add_centre(*c)

    def add_centre(self, uv, radius, name):
        uv = np.asarray(uv, float)
        here = [c for c in self.centres if np.linalg.norm(uv - c[0]) <= 0.02]
        # a second, different radius round the same centre is kept: a counterbore has two
        if not here or radius and all(c[1] is None or abs(c[1] - radius) > 0.02 for c in here):
            self.centres.append((here[0][0] if here else uv, radius, name))

    def add_outline(self, loop, name):
        """Something that isn't on this face but can be lined up with: another sketch, a round part elsewhere."""
        loop = np.asarray(loop, float)
        edges, rounds = _outline_parts(loop)
        self.edges += [(a, b, False) for a, b in edges]
        whole = [r for r in rounds if r[2]]
        if whole:
            self.add_centre(whole[0][0], whole[0][1], name)
        else:
            self.add_centre((loop.min(0) + loop.max(0)) / 2, None, name)
            for c, r, _w in rounds:
                self.add_centre(c, r, "centre of the rounded corner")

    def in_opening(self, uv):
        return any(inside2d(l, uv) for l in self.inner)

    def guides(self, axis):
        """Edges running straight across this axis: [(coordinate, where along the other axis)]."""
        out = []
        for a, b, _o in self.edges:
            d = b - a
            if abs(d[axis]) < 0.01 * abs(d[1 - axis]):
                out.append(((a[axis] + b[axis]) / 2, (a[1 - axis] + b[1 - axis]) / 2))
        return out

    def sides(self, uv):
        """Where the outside of the face is, left/right/below/above a point: ((left, right), (below, above))."""
        res = []
        for axis in (0, 1):
            low, high = [], []
            for a, b, outer in self.edges:
                d, o = b - a, 1 - axis
                if outer and abs(d[axis]) < 0.01 * abs(d[o]) and \
                        min(a[o], b[o]) - 1e-3 <= uv[o] <= max(a[o], b[o]) + 1e-3:
                    c = (a[axis] + b[axis]) / 2
                    (low if c <= uv[axis] else high).append(c)
            res.append((max(low) if low else self.lo[axis], min(high) if high else self.hi[axis]))
        return tuple(res)

    def nearest_edge(self, uv):
        """(distance, a, b, foot of the perpendicular) or None."""
        best = None
        for a, b, _o in self.edges:
            t = np.clip((uv - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
            foot = a + t * (b - a)
            d = float(np.linalg.norm(uv - foot))
            if best is None or d < best[0]:
                best = (d, a, b, foot)
        return best


def inside2d(loop, p):
    a, b = np.asarray(loop, float), np.roll(np.asarray(loop, float), -1, 0)
    up = (a[:, 1] > p[1]) != (b[:, 1] > p[1])
    a, b = a[up], b[up]
    return bool((p[0] < (b[:, 0] - a[:, 0]) * (p[1] - a[:, 1]) / (b[:, 1] - a[:, 1]) + a[:, 0]).sum() % 2)


def _fit_circle(P):
    A = np.column_stack([2 * P, np.ones(len(P))])
    x = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)[0]
    c, r = x[:2], math.sqrt(max(x[2] + x[:2] @ x[:2], 0.0))
    return c, r, float(np.abs(np.linalg.norm(P - c, axis=1) - r).max())


def _outline_parts(loop):
    """Split a closed outline into straight edges and round parts [(centre, radius, whole circle)]."""
    P = np.asarray(loop, float)
    P = P[np.linalg.norm(P - np.roll(P, 1, 0), axis=1) > 1e-6]
    if len(P) < 3:
        return [], []
    keep, last = [], P[-1]                     # drop points that lie on a straight run
    for i in range(len(P)):
        nxt = P[(i + 1) % len(P)]
        d = nxt - last
        off = abs(d[0] * (P[i] - last)[1] - d[1] * (P[i] - last)[0]) / max(np.linalg.norm(d), 1e-9)
        if off > 0.004 or (P[i] - last) @ (nxt - P[i]) < 0:
            keep.append(i)
            last = P[i]
    P = P[keep]
    n = len(P)
    if n < 3:
        return [], []
    E = np.roll(P, -1, 0) - P                  # edge i runs from point i to i + 1
    ln = np.linalg.norm(E, axis=1)
    prev = np.roll(E, 1, 0)
    turn = np.degrees(np.arctan2(prev[:, 0] * E[:, 1] - prev[:, 1] * E[:, 0], (prev * E).sum(1)))   # at point i
    if n >= 12 and np.abs(turn).max() < 40:
        c, r, err = _fit_circle(P)
        if err < max(0.02, 0.01 * r) and r < 1e4:
            return [], [(c, r, True)]
    round_edge = np.zeros(n, bool)
    rounds = []
    start = int(np.argmax(np.abs(turn) >= 40)) if (np.abs(turn) >= 40).any() else int(np.argmax(ln))
    i = 0
    while i < n:
        a = (start + i) % n
        k = 1                                  # how many edges in a row bend alike
        while i + k < n:
            q, t = (start + i + k) % n, turn[(start + i + 1) % n]
            if not (0.3 < abs(turn[q]) < 40 and turn[q] * t > 0 and abs(turn[q] - t) < 0.3 * abs(t)
                    and abs(ln[q] - ln[a]) < 0.15 * ln[a]):
                break
            k += 1
        if k >= 3:
            ids = [(a + j) % n for j in range(k + 1)]
            c, r, err = _fit_circle(P[ids])
            if err < max(0.02, 0.01 * r):
                round_edge[ids[:-1]] = True
                rounds.append((c, r, False))
                i += k
                continue
        i += 1
    edges = [(P[j], P[(j + 1) % n]) for j in range(n) if not round_edge[j] and ln[j] > 0.2]
    return edges, rounds


def features_of(region, frame):
    return Features([frame.to2d(l) for l in region.loops])


def round_parts(topo, n, most=200):
    """Round holes and posts anywhere in the part that run along n: [(a point on the axis, radius)]."""
    wall = np.flatnonzero(np.abs(topo.N @ n) < 0.02)
    if len(wall) < 8:
        return []
    back = np.full(len(topo.F), -1, np.int64)
    back[wall] = np.arange(len(wall))
    e = back[topo.edge_tris]
    keep = (e >= 0).all(1) & (topo.edge_deg < SMOOTH_DEG)
    lab = _labels(len(wall), e[keep, 0], e[keep, 1])
    order = np.argsort(lab, kind="stable")
    cuts = np.flatnonzero(np.diff(lab[order])) + 1
    x, y, n = _basis(n)
    B = np.stack([x, y], 1)
    out = []
    for g in sorted(np.split(order, cuts), key=len, reverse=True)[:5 * most]:
        if len(g) < 8 or len(out) >= most:
            break
        P = topo.V[np.unique(topo.F[wall[g]])]
        c, r, err = _fit_circle(P @ B)
        if not 0.1 < r < 1e4 or err > max(0.02, 0.01 * r):
            continue
        a = np.sort(np.arctan2(*((P @ B - c).T)))
        if np.diff(np.r_[a, a[0] + 2 * math.pi]).max() < math.radians(60):      # all the way round
            out.append((B @ c + n * float((P @ n).mean()), r))
    return out


def region_on(topo, frame, uv):
    """The flat face lying in a drawing plane, nearest to a point of it; None if there is none."""
    p = frame.to3d(uv)[0]
    flat = np.flatnonzero((topo.N @ frame.n > 0.9999) & (np.abs((topo.V - frame.o) @ frame.n)[topo.F] < 0.02).all(1))
    if not len(flat):
        return None
    T = topo.V[topo.F[flat]]
    order = np.argsort(np.linalg.norm(T.mean(1) - p, axis=1))
    for k in order[:200]:
        t2 = frame.to2d(T[k])
        if inside2d(t2, frame.to2d(p)[0]):
            return region_at(topo, flat[k])
    return region_at(topo, flat[order[0]])


def side_names(frame):
    """What the low and high ends of the sketch's x and y are called, as in the Resize panel."""
    words = (("Left", "Right"), ("Bottom", "Top"), ("Back", "Front"))
    i = int(np.argmax(np.abs(frame.x)))
    y = np.abs(frame.y)
    y[i] = -1
    out = []
    for v, k in ((frame.x, i), (frame.y, int(np.argmax(y)))):
        out += list(words[k] if v[k] > 0 else words[k][::-1])
    return out


class Polygon:
    """A closed outline in face coordinates. pts is (n, 2); the first point is not repeated."""

    def __init__(self, pts):
        p = np.asarray(pts, float).reshape(-1, 2)
        self.pts = p[np.linalg.norm(p - np.roll(p, 1, 0), axis=1) > 1e-9]

    @property
    def area(self):
        x, y = self.pts.T
        return abs(float((x * np.roll(y, -1) - y * np.roll(x, -1)).sum())) / 2

    def moved(self, dx, dy):
        return Polygon(self.pts + (dx, dy))

    def crosses_itself(self):
        P, Q = self.pts, np.roll(self.pts, -1, 0)
        n = len(P)
        if n < 3:
            return True
        i, j = np.triu_indices(n, 1)
        next_to = (j - i == 1) | ((i == 0) & (j == n - 1))
        side = lambda a, b, c: np.sign(np.round((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                                                - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]), 9))
        on = lambda a, b, c: ((c >= np.minimum(a, b) - 1e-9) & (c <= np.maximum(a, b) + 1e-9)).all(1)
        a, b, c, d = P[i], Q[i], P[j], Q[j]
        s1, s2, s3, s4 = side(a, b, c), side(a, b, d), side(c, d, a), side(c, d, b)
        hit = (s1 * s2 < 0) & (s3 * s4 < 0)
        hit |= ((s1 == 0) & on(a, b, c)) | ((s2 == 0) & on(a, b, d)) | ((s3 == 0) & on(c, d, a)) | ((s4 == 0) & on(c, d, b))
        # neighbours always share a corner; they only clash when one folds back along the other
        u, v = Q - P, np.roll(Q - P, -1, 0)
        fold = (np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) < 1e-9) & ((u * v).sum(1) < 0)
        return bool((hit & ~next_to).any() or fold.any())


def _segs(d):
    return int(np.clip(math.pi * d / 0.5, 32, 192))


def rect(w, h, r=0):
    if min(w, h) < MIN_LEN:
        raise GeomError("Make the shape at least 0.2 mm wide.")
    r = min(float(r), min(w, h) / 2 - 1e-3)
    if r <= 0.01:
        return Polygon([(w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2), (-w / 2, -h / 2)])
    k = max(4, _segs(2 * r) // 4)
    pts = []
    for cx, cy, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        a = np.radians(a0 + np.linspace(0, 90, k + 1))
        pts += [(cx * (w / 2 - r) + r * math.cos(x), cy * (h / 2 - r) + r * math.sin(x)) for x in a]
    return Polygon(pts)


def circle(d):
    return ngon(_segs(d), d)


def ngon(n, d):
    """d is across the corners."""
    if d < MIN_LEN:
        raise GeomError("Make the shape at least 0.2 mm wide.")
    a = np.arange(n) * 2 * math.pi / n
    return Polygon(np.stack([np.cos(a), np.sin(a)], 1) * d / 2)


def slot(length, d):
    """length is end to end."""
    return rect(max(length, d + 0.01), d, d)


def polygon(points):
    if len(points) < 3:
        raise GeomError("A free shape needs at least three points.")
    p = Polygon(points)
    if p.crosses_itself() or p.area < 0.01:
        raise GeomError("The outline crosses itself. Undo the last point and try again.")
    return p


def sketch(topo, frame, poly, depth, op="cut", through=False):
    if not through and float(depth) < 0.05:
        raise GeomError("Give it a depth first.")
    pts = poly.pts
    if op == "cut":
        top = SINK
        bot = -float(depth)
        if through:
            if topo is None:
                raise GeomError("There is no part to cut through.")
            bot = float(((topo.V - frame.o) @ frame.n).min()) - 1.0
    else:
        top, bot = float(depth), (-SINK if topo is not None else 0.0)
    tris = np.array(earclip(pts), np.int64)
    base = frame.to3d(pts, bot)
    return Edit(op, _prism_from_tris(base, tris, frame.n * (top - bot)),
                "%s %s" % ("Cut" if op == "cut" else "Add", "through" if through else _n(depth) + " mm"))


# ------------------------------------------------------------------ resize from one side

def stretch_gap(V, F, axis):
    """The longest stretch along `axis` where every wall runs parallel to it, or None."""
    z = V[F][:, :, axis]
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    n = np.cross(e1, e2)
    ln = np.linalg.norm(n, axis=1)
    bad = np.abs(n[:, axis]) > 0.01 * np.maximum(ln, 1e-15)
    lo, hi = z.min(1)[bad], z.max(1)[bad]
    a, b = float(V[:, axis].min()), float(V[:, axis].max())
    o = np.argsort(lo)
    lo, reach = lo[o], np.maximum.accumulate(hi[o]) if len(o) else hi
    if not len(lo):
        return a, b
    g0 = np.r_[a, reach]
    g1 = np.r_[lo, b]
    k = int(np.argmax(g1 - g0))
    if g1[k] - g0[k] < 0.05:
        return None
    return float(g0[k]), float(g1[k])


def stretch_info(V, F, axis):
    g = stretch_gap(np.asarray(V, float), np.asarray(F), axis)
    if g is None:
        return float((V[:, axis].min() + V[:, axis].max()) / 2), False
    return (g[0] + g[1]) / 2, True


def drag_box(V, axis, side, new_len, mode="scale", gap=None):
    """Move one wall of the bounding box; the opposite wall never moves and nothing ever flips.

    mode 'stretch' needs gap = stretch_gap(V, F, axis): only that stretch changes length, so
    holes and ends keep their size.
    """
    V = np.array(V, float)
    z = V[:, axis]
    lo, hi = float(z.min()), float(z.max())
    old = hi - lo
    new = max(float(new_len), MIN_LEN)
    if old < 1e-9:
        return V
    if mode == "stretch":
        if gap is None:
            raise GeomError("There is no plain section to stretch in that direction. Use Scale instead.")
        g0, g1 = gap
        d = max(new - old, -(g1 - g0) + 0.05)
        moved = z + d * np.clip((z - g0) / (g1 - g0), 0, 1)
        V[:, axis] = moved if side > 0 else moved - d
    elif side > 0:
        V[:, axis] = lo + (z - lo) * new / old
    else:
        V[:, axis] = hi - (hi - z) * new / old
    return V


# ------------------------------------------------------------------ files and drawing

_COMP = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}


def read_glb(data, notes=None):
    """Solids in a GLB made by cascadio (metres), as (name, V, F) in mm, placed as in the file.

    notes: the cadnotes module; then each entry also gets a Cad (or None) saying which CAD face each triangle is.
    """
    if data[:4] != b"glTF":
        raise GeomError("The STEP file could not be read.")
    pos, js, blob = 12, None, b""
    while pos + 8 <= len(data):
        n, kind = struct.unpack_from("<II", data, pos)
        part = data[pos + 8:pos + 8 + n]
        if kind == 0x4E4F534A:
            js = json.loads(part)
        elif kind == 0x004E4942:
            blob = part
        pos += 8 + n

    def acc(i):
        a = js["accessors"][i]
        bv = js["bufferViews"][a["bufferView"]]
        w = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        dt = np.dtype(_COMP[a["componentType"]])
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        st = bv.get("byteStride") or w * dt.itemsize
        return np.ndarray((a["count"], w), dt, blob, off, (st, dt.itemsize)).copy()

    def local(nd):
        if "matrix" in nd:
            return np.array(nd["matrix"], float).reshape(4, 4).T
        M = np.eye(4)
        x, y, z, w = nd.get("rotation", [0, 0, 0, 1])
        M[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
        M[:3, :3] = M[:3, :3] * nd.get("scale", [1, 1, 1])
        M[:3, 3] = nd.get("translation", [0, 0, 0])
        return M
    out = []
    todo = [(i, np.eye(4)) for i in js["scenes"][js.get("scene", 0)].get("nodes", [])]
    while todo:
        i, M = todo.pop()
        nd = js["nodes"][i]
        M = M @ local(nd)
        todo += [(c, M) for c in nd.get("children", [])]
        if "mesh" not in nd:
            continue
        mesh = js["meshes"][nd["mesh"]]
        Vs, Fs, k, marks, entries, known = [], [], 0, [], [], notes is not None
        for p in mesh["primitives"]:
            if p.get("mode", 4) != 4:
                continue
            v = acc(p["attributes"]["POSITION"]).astype(float)
            f = acc(p["indices"]).astype(np.int64).reshape(-1, 3) if "indices" in p \
                else np.arange(len(v)).reshape(-1, 3)
            Vs.append(v)
            Fs.append(f + k)
            k += len(v)
            brep = (p.get("extensions") or {}).get("TM_brep_faces")
            if known and brep and "faceIndices" in brep:
                i = acc(brep["faceIndices"]).reshape(-1).astype(np.int64)
                known = len(i) == len(f)
                marks.append(i + len(entries))
                by = {int(e.get("face_index", j)): e for j, e in enumerate(brep["faces"]) if e}
                entries += [dict(by.get(j) or {}, face_index=len(entries) + j) for j in range(int(i.max()) + 1)]
            else:
                known = False
        if Vs:
            V = np.concatenate(Vs) @ M[:3, :3].T + M[:3, 3]
            F = np.concatenate(Fs)
            if np.linalg.det(M[:3, :3]) < 0:
                F = F[:, ::-1]
            item = (nd.get("name") or mesh.get("name") or "Part", V * 1000.0, F)
            if notes is not None:
                cad = None
                if known:
                    mm = M.copy()
                    mm[:3, 3] *= 1000.0
                    try:
                        cad = notes.checked(notes.moved(notes.from_brep(entries, np.concatenate(marks)), mm), item[1], F)
                    except Exception:           # the notes are an extra: the part itself still opens
                        cad = None
                item += (cad,)
            out.append(item)
    if not out:
        raise GeomError("There are no solid bodies in that STEP file.")
    return out[::-1]


def flat_shaded(V, F):
    P = V[F]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-15)[:, None]
    return P.reshape(-1, 3).astype(np.float32), np.repeat(n, 3, 0).astype(np.float32)
