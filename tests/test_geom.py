# Cura Caddy - Copyright (c) 2026 Matthew Armstrong (The-Dorkknight)
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks against sums done by hand: box 40 x 30 x 10 with a 10 mm hole, and friends."""
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugin", "CuraCaddy"))
import geom as g  # noqa: E402

m = pytest.importorskip("manifold3d")


def topo(man, noise=True):
    x = man.to_mesh()                                   # float32 and unwelded, like Cura
    V, F = np.asarray(x.vert_properties, np.float32), np.asarray(x.tri_verts)
    return g.Topo(V[F].reshape(-1, 3), None)


def box():
    return m.Manifold.cube((40, 30, 10))


def cyl(h, r, n=64):
    return m.Manifold.cylinder(h, r, r, n)


def plate():
    return box() - cyl(12, 5).translate((20, 15, -1))


def hit(t, o, d):
    return g.region_at(t, t.raycast(o, d)[0])


def vol(vf):
    return g.signed_volume(*vf)


def solid(vf):
    t = g.Topo(*vf)
    t.manifold()
    return t


DISC = 32 * math.sin(2 * math.pi / 64)       # area of the 64-sided unit circle


@pytest.mark.parametrize("d,want", [(5, 40 * 30 * 15), (-4, 40 * 30 * 6)])
def test_push_pull_box(d, want):
    t = topo(box())
    r = hit(t, (5, 5, 50), (0, 0, -1))
    assert r.kind == "plane" and r.label == "Flat face 40 x 30 mm"
    out = g.push_pull(t, r, d).apply(t)
    assert vol(out) == pytest.approx(want, abs=0.1)
    assert len(out[1]) == 12                 # still a clean box


def test_push_pull_keeps_hole():
    t = topo(plate())
    r = hit(t, (3, 3, 50), (0, 0, -1))
    assert len(r.loops) == 2
    out = g.push_pull(t, r, 10).apply(t)
    assert vol(out) == pytest.approx((1200 - DISC * 25) * 20, abs=0.5)


def test_side_and_tilted():
    t = topo(box().rotate((20, 35, 10)))
    n = m.Manifold.cube((1, 1, 1)).rotate((20, 35, 10))
    v = np.asarray(n.to_mesh().vert_properties)
    for i in range(0, 12):
        r = g.region_at(t, i)
        out = g.push_pull(t, r, 2).apply(t)
        assert vol(out) == pytest.approx(12000 + 2 * r.area, abs=0.2)
        assert len(out[1]) == 12


@pytest.mark.parametrize("d", [14, 6])
def test_hole_diameter(d):
    t = topo(plate())
    r = hit(t, (20, 15, 5), (1, 0.03, 0))
    assert r.kind == "cylinder" and r.concave and r.full and r.radius == pytest.approx(5, abs=1e-3)
    out = g.resize_cylinder(t, r, d).apply(t)
    t2 = solid(out)
    r2 = hit(t2, (20, 15, 5), (1, 0.03, 0))
    assert r2.radius * 2 == pytest.approx(d, abs=1e-2)
    assert vol(out) == pytest.approx(12000 - math.pi * d * d / 4 * 10, rel=2e-3)
    assert np.ptp(out[0], axis=0) == pytest.approx([40, 30, 10], abs=1e-3)


def test_blind_hole_keeps_floor():
    t = topo(box() - cyl(12, 5).translate((20, 15, 4)))
    r = hit(t, (20, 15, 7), (1, 0.03, 0))
    out = g.resize_cylinder(t, r, 16).apply(t)
    assert vol(out) == pytest.approx(12000 - math.pi * 64 * 6, rel=2e-3)


@pytest.mark.parametrize("d", [14, 6])
def test_post_diameter(d):
    t = topo(box() + cyl(20, 5).translate((20, 15, 5)))
    r = hit(t, (80, 15.1, 18), (-1, 0, 0))
    assert r.kind == "cylinder" and not r.concave
    out = g.resize_cylinder(t, r, d).apply(t)
    assert vol(out) == pytest.approx(12000 + math.pi * d * d / 4 * 15, rel=2e-3)


def test_slanted_hole_mouth():
    b = m.Manifold.cube((40, 30, 60)).trim_by_plane((0.3, 0, -1), -20)
    t = topo(b - cyl(100, 4).translate((20, 15, -1)))
    r = hit(t, (20, 15, 5), (1, 0.03, 0))
    assert r.kind == "cylinder"
    before = b.volume()
    out = g.resize_cylinder(t, r, 4).apply(t)
    t2 = solid(out)
    assert before - vol(out) == pytest.approx((before - vol((t.V, t.F))) / 4, rel=0.02)
    assert t2.V.max(0) == pytest.approx(t.V.max(0), abs=1e-3)


def test_edge_straight():
    t = topo(box())
    c = g.chain_at(t, (20, 0, 10))
    assert c.convex and not c.closed and c.length == pytest.approx(40)
    out = g.blend(t, c, 2, "chamfer").apply(t)
    assert vol(out) == pytest.approx(12000 - 2 * 40, abs=0.05)
    out = g.blend(t, c, 2, "fillet").apply(t)
    assert vol(out) == pytest.approx(12000 - 40 * (4 - math.pi), rel=1e-3)
    solid(out)


def test_edge_whole_loop_mitres():
    t = topo(box())
    c = g.chain_at(t, (20, 0, 10), whole_loop=True, tri=t.raycast((5, 5, 50), (0, 0, -1))[0])
    assert c.closed and c.length == pytest.approx(140)
    out = g.blend(t, c, 2, "chamfer").apply(t)
    want = 9600 + 2 / 6 * (1200 + 4 * 38 * 28 + 36 * 26)       # prismoid rule, exact
    assert vol(out) == pytest.approx(want, abs=0.05)
    solid(g.blend(t, c, 3, "fillet").apply(t))


def test_hole_rim_and_inside_edge():
    t = topo(plate())
    c = g.chain_at(t, (25, 15, 10))
    assert c.closed and c.convex
    out = g.blend(t, c, 1, "chamfer").apply(t)
    lost = vol((t.V, t.F)) - vol(out)
    assert lost == pytest.approx(math.pi * (1 / 3) * (36 + 30 + 25) - math.pi * 25, rel=0.01)
    t = topo(box() + cyl(20, 5).translate((20, 15, 5)))
    c = g.chain_at(t, (25, 15, 10))
    assert c.closed and not c.convex
    out = g.blend(t, c, 2, "fillet").apply(t)
    A = 4 - math.pi                          # area of the fillet's section, swept round the post
    gain = vol(out) - vol((t.V, t.F))
    assert 2 * math.pi * 5 * A < gain < 2 * math.pi * 6 * A
    solid(out)


def test_inside_corner_of_l():
    t = topo(box() + m.Manifold.cube((10, 30, 40)))
    c = g.chain_at(t, (10, 15, 10))
    assert not c.convex and not c.closed
    out = g.blend(t, c, 4, "chamfer").apply(t)
    assert vol(out) - vol((t.V, t.F)) == pytest.approx(8 * 30, abs=0.1)
    assert np.ptp(out[0], axis=0) == pytest.approx([40, 30, 40], abs=1e-3)


def test_blend_too_big():
    t = topo(cyl(10, 5))
    with pytest.raises(g.GeomError):
        g.blend(t, g.chain_at(t, (5, 0, 10)), 6)


@pytest.mark.parametrize("poly,area", [
    (g.rect(10, 6), 60), (g.rect(10, 6, 2), 60 - (4 - math.pi) * 4), (g.circle(8), math.pi * 16),
    (g.slot(12, 4), 8 * 4 + math.pi * 4), (g.ngon(6, 8), 41.57),
    (g.polygon([(0, 0), (8, 0), (8, 8), (4, 3), (0, 8)]), 44)])
def test_sketch(poly, area):
    t = topo(box())
    f = g.frame_for(hit(t, (5, 5, 50), (0, 0, -1)))
    assert vol(g.sketch(t, f, poly, 3, "cut").apply(t)) == pytest.approx(12000 - 3 * area, rel=1e-3)
    assert vol(g.sketch(t, f, poly, 3, "cut", through=True).apply(t)) == pytest.approx(12000 - 10 * area, rel=1e-3)
    assert vol(g.sketch(t, f, poly, 3, "join").apply(t)) == pytest.approx(12000 + 3 * area, rel=1e-3)


@pytest.mark.parametrize("mode", ["scale", "stretch"])
@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("new", [60, 25, -50])
def test_drag_one_wall(mode, side, new):
    t = topo(plate())
    gap = g.stretch_gap(t.V, t.F, 0)
    assert gap is not None
    V = g.drag_box(t.V, 0, side, new, mode, gap)
    fixed = t.V[:, 0].min() if side > 0 else t.V[:, 0].max()
    got = V[:, 0].min() if side > 0 else V[:, 0].max()
    assert got == pytest.approx(fixed, abs=1e-5)
    assert np.ptp(V[:, 0]) >= 0.19 and g.signed_volume(V, t.F) > 0
    if mode == "stretch" and new == 60:
        t2 = g.Topo(V, t.F)
        r = next(q for q in (g.region_at(t2, i) for i in range(len(t2.F))) if q.kind == "cylinder")
        assert r.radius == pytest.approx(5, abs=1e-3)        # the hole is still round


def test_open_mesh_says_so():
    t = topo(box())
    o = g.Topo(t.V, t.F[1:])
    r = g.region_at(o, 3)
    e = g.push_pull(o, r, -2)
    with pytest.raises(g.NotSolid):
        e.apply(o)
    assert vol(e.tool) > 0                   # still usable as a live volume


def test_mirrored_input():
    t = topo(plate())
    t2 = g.Topo(t.V * [-1, 1, 1], t.F)
    assert g.signed_volume(t2.V, t2.F) > 0


def test_glb():
    c = pytest.importorskip("cascadio")
    p = os.path.join(os.path.dirname(__file__), "data", "plate.step")
    if not os.path.exists(p):
        pytest.skip("no sample")
    (name, V, F), = g.read_glb(c.to_glb_bytes(open(p, "rb").read(), tol_linear=0.02, tol_angular=0.2))
    t = solid((V, F))
    assert np.ptp(V, axis=0) == pytest.approx([40, 30, 10], abs=1e-3)
    r = hit(t, (20, 15, 5), (1, 0.03, 0))
    assert r.radius == pytest.approx(5, abs=0.01)


def test_uprights_then_top_like_fusion():
    """Round the four upright corners, then the whole top edge in one go."""
    t = topo(m.Manifold.cube((60, 40, 12)))
    for x, y in ((0, 0), (60, 0), (60, 40), (0, 40)):
        t = g.Topo(np.float32(g.blend(t, g.chain_at(t, (x, y, 5)), 4, "fillet").apply(t)[0]),
                   g.blend(t, g.chain_at(t, (x, y, 5)), 4, "fillet").apply(t)[1])
    assert vol((t.V, t.F)) == pytest.approx((2400 - (4 - math.pi) * 16) * 12, rel=1e-3)
    c = g.chain_at(t, (30, 0, 12))
    assert c.closed                          # runs round the rounded corners by itself
    for size, kind in ((2, "fillet"), (3.5, "chamfer")):
        t2 = solid(g.blend(t, c, size, kind).apply(t))
        assert np.ptp(t2.V, axis=0) == pytest.approx([60, 40, 12], abs=1e-3)
    r = hit(t, (0.5, 0.5, 50), (0.0, 0.0, -1)) if t.raycast((0.5, 0.5, 50), (0, 0, -1)) else None
    assert r is None                         # the corner really is gone


def test_organic_facet_is_not_a_face():
    t = topo(m.Manifold.sphere(40, 300))
    r = hit(t, (90, 3, -4), (-1, 0, 0))
    with pytest.raises(g.GeomError):
        g.push_pull(t, r, 1)


def test_flipped_triangle_is_not_solid():
    t = topo(box())
    F = t.F.copy()
    F[3] = F[3][::-1]
    with pytest.raises(g.NotSolid):
        g.Topo(t.V, F).manifold()


def test_unwelded_tool_fuses():
    t, c = topo(box()), cyl(12, 5).translate((20, 15, -1)).to_mesh()
    V = np.asarray(c.vert_properties)[np.asarray(c.tri_verts)].reshape(-1, 3)
    out = g.boolean(t, [g.Edit("cut", (V.astype(float), np.arange(len(V)).reshape(-1, 3)), "x")])
    assert vol(out) == pytest.approx((1200 - DISC * 25) * 10, abs=0.5)


def test_plane_cut_and_section():
    t = topo(plate())
    whole = vol((t.V, t.F))
    man = t.manifold()
    for n, p in (((1, 0, 0), (13, 0, 0)), ((0, 0, 1), (0, 0, 4)), ((1, 2, 3), (20, 15, 5)), ((-1, 0, 0), (20, 0, 0))):
        pl = g.Plane(p, n)
        back, front = g.plane_cut(man, pl)
        assert vol(back) + vol(front) == pytest.approx(whole, abs=0.05)
        assert (back[0] @ pl.n).max() <= pl.off + 1e-3 and (front[0] @ pl.n).min() >= pl.off - 1e-3
        solid(back), solid(front)
        V, F, cap = g.section(man, pl)
        assert vol((V, F)) == pytest.approx(vol(back), abs=0.05) and cap.any()
        V2, F2, _ = g.section_open(t, pl)
        a = lambda V, F: np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1).sum() / 2
        assert a(V2, F2) == pytest.approx(a(V, F[~cap]), rel=1e-3)
        flat = g.lay_flat(back[0], pl.n)
        down = flat[:, 1] < flat[:, 1].min() + 1e-3
        assert down.sum() >= 3 and vol((flat, back[1])) == pytest.approx(vol(back), abs=0.05)
    with pytest.raises(g.GeomError):
        g.plane_cut(man, g.Plane((0, 0, 50), (0, 0, 1)))
    e = g.beyond_plane(t, g.Plane((0, 0, 4), (0, 0, 1)))
    assert vol(e.apply(t)) == pytest.approx(whole * 0.4, abs=0.1)
    assert g.tilted((0, 0, 1), 30, 0) @ np.array([0, 0, 1.0]) == pytest.approx(math.cos(math.radians(30)))
    assert np.linalg.norm(g.tilted((1, 2, 3), 25, -40)) == pytest.approx(1)


def test_clip_lines():
    V = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0], [2, 3, 1]], np.float32)
    I = np.array([0, 1, 1, 2, 2, 3, 3, 0, 0, 4], np.int32)
    V2, I2, src = g.clip_lines(V, I, g.Plane((4, 0, 0), (1, 0, 0)))
    P = V2[I2.reshape(-1, 2)]
    assert I2.shape == I.shape and (V2[I2][:, 0] <= 4 + 1e-6)[[0, 1, 4, 5, 6, 7, 8, 9]].all()
    ln = np.linalg.norm(P[:, 1] - P[:, 0], axis=1)
    assert ln == pytest.approx([4, 0, 4, 10, math.sqrt(14)], abs=1e-5)
    assert len(src) == 7 and src[5:].tolist() == [1, 2]


def test_picking_through_a_section():
    t = topo(plate())
    pl = g.Plane((20, 0, 0), (1, 0, 0))                 # the half with x > 20 is taken away
    hit = t.raycast_behind((90, 15, 5), (-1, 0, 0), pl)
    assert g.region_at(t, hit[0]).kind == "cylinder"    # straight through the cut on to the hole's wall
    assert t.raycast_behind((90, 3, 5), (-1, 0, 0), pl) == "cap"
    assert t.raycast_behind((30, 5, 90), (0, 0, -1), pl) is None
    assert t.raycast_behind((5, 5, 90), (0, 0, -1), pl)[1][2] == pytest.approx(10)


def test_push_leaves_no_skin_on_turned_parts():
    """Found by random testing: about 1 push in 30 left a hair-thin skin at the old height."""
    for s in range(60):
        rng = np.random.default_rng(s)
        t = topo(plate().rotate(tuple(rng.uniform(0, 360, 3))))
        r = max((g.region_at(t, i) for i in range(len(t.F))), key=lambda q: q.area if q.kind == "plane" else 0)
        T = g.Topo(np.float32(g.push_pull(t, r, -2).apply(t)[0]), g.push_pull(t, r, -2).apply(t)[1])
        assert T.closed
        assert (T.V @ r.normal).max() == pytest.approx((t.V @ r.normal).max() - 2, abs=1e-3)


def test_push_sloping_tops_leaves_no_rim():
    cone = m.Manifold.cylinder(20, 15, 8, 64)
    dome = m.Manifold.sphere(20, 64).trim_by_plane((0, 0, -1), -12).trim_by_plane((0, 0, 1), -12)
    for man in (cone, dome, cone.rotate((25, 40, 10)), plate() + cone.translate((20, 15, 9))):
        t = topo(man)
        r = max((g.region_at(t, i) for i in range(len(t.F))), key=lambda q: q.origin @ q.normal if q.kind == "plane" and q.area > 100 else -99)
        n = r.normal
        out = solid(g.push_pull(t, r, -3).apply(t))
        assert (out.V @ n).max() == pytest.approx((t.V @ n).max() - 3, abs=2e-3)


def test_push_past_a_ledge_only_takes_the_face():
    t = topo(m.Manifold.cube((60, 60, 10)) + m.Manifold.cylinder(20, 15, 8, 64).translate((30, 30, 9)))
    r = hit(t, (30, 30, 90), (0, 0, -1))
    out = solid(g.push_pull(t, r, -22).apply(t))
    assert out.raycast((3, 3, 90), (0, 0, -1))[1][2] == pytest.approx(10, abs=1e-3)     # plate top untouched


def test_outline_checks():
    ok = [[(0, 0), (8, 0), (8, 8), (4, 3), (0, 8)], [(0, 0), (5, 0), (10, 0), (10, 5), (0, 5)], g.rect(9, 5, 2).pts, g.circle(6).pts]
    bad = [[(0, 0), (8, 8), (8, 0), (0, 8)], [(0, 0), (10, 0), (10, 5), (5, 0), (0, 5)], [(0, 0), (10, 0), (4, 0), (4, 5)]]
    assert not any(g.Polygon(p).crosses_itself() for p in ok)
    assert all(g.Polygon(p).crosses_itself() for p in bad)
    assert g.rect(4, 3).moved(10, 5).pts.mean(0).tolist() == [10, 5]


def test_plugin_needs_only_what_every_cura_has():
    """Cura 5.14 dropped shapely and the plug-in stopped loading: allow nothing but numpy."""
    import ast
    folder = os.path.join(os.path.dirname(__file__), "..", "plugin", "CuraCaddy")
    allowed = {"vendor_loader", "geom", "certifi", "numpy", "manifold3d", "cascadio", "UM", "cura", "PyQt6"} | set(sys.stdlib_module_names)
    for name in os.listdir(folder):
        if name.endswith(".py"):
            for n in ast.walk(ast.parse(open(os.path.join(folder, name), encoding="utf-8").read())):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module] if isinstance(n, ast.ImportFrom) and not n.level else []
                assert all(x.split(".")[0] in allowed for x in mods), (name, mods)


def _top_features(solid, x=0.0, z=0.0):
    t = to_topo(solid)
    r = g.region_at(t, t.raycast(np.array([x, 100.0, z]), np.array([0, -1.0, 0]))[0])
    f = g.frame_for(r, up_hint=(0, 0, -1))
    return t, f, g.features_of(r, f)


def to_topo(solid):
    k = solid.to_mesh()
    turn = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    return g.Topo(np.asarray(k.vert_properties)[:, :3] @ turn, np.asarray(k.tri_verts))


def test_features_find_edges_holes_and_rounded_corners():
    import manifold3d as m3
    for segs in (16, 48, 200):
        plate = m3.CrossSection([[(-30, -20), (30, -20), (30, 20), (-30, 20)]]).offset(5, m3.JoinType.Round, 2, segs).extrude(5)
        plate -= m3.Manifold.cylinder(20, 4, 4, segs, True).translate((10, 6, 0))
        plate -= m3.Manifold.cube((8, 4, 20), True).translate((-12, 0, 0))
        t, f, F = _top_features(plate, 20, 0)
        got = {(round(float(c[0]), 2), round(float(c[1]), 2)): (r and round(r, 2), n) for c, r, n in F.centres}
        assert got[(0.0, 0.0)][1] == "middle of the face"
        assert got[(10.0, 6.0)] == (4.0, "centre of the hole")
        assert got[(-12.0, 0.0)] == (None, "middle of the opening")
        corners = [k for k, v in got.items() if "corner" in v[1]]
        assert sorted(corners) == [(-30.0, -20.0), (-30.0, 20.0), (30.0, -20.0), (30.0, 20.0)], (segs, got)
        assert len(F.edges) == 8 and np.allclose(F.sides((10, 6)), ((-35, 35), (-25, 25)), atol=0.03)
        assert F.in_opening((10, 6)) and not F.in_opening((20, 6))
        assert g.region_on(t, f, (10, 6)).area == pytest.approx(g.region_on(t, f, (20, 0)).area)


def test_features_of_awkward_outlines():
    octagon = g.Features([g.ngon(8, 20).pts])
    assert len(octagon.edges) == 8                       # few sides: edges to snap to, not a circle
    disc = g.Features([g.circle(30).pts])
    assert not disc.edges and disc.centres[0][1] == pytest.approx(15) and np.allclose(disc.sides((3, 2)), ((-15, 15), (-15, 15)), atol=0.02)
    ell = g.Features([[(0, 0), (40, 0), (40, 10), (10, 10), (10, 30), (0, 30)]])
    assert np.allclose(ell.sides((5, 20)), ((0, 10), (0, 30))) and np.allclose(ell.sides((30, 5)), ((0, 40), (0, 10)))
    split = g.Features([[(0, 0), (5, 0), (12, 0), (20, 0), (20, 10), (20, 20), (0, 20)]])
    assert len(split.edges) == 4                         # points along a straight edge are ignored
    assert not g.Features().has_face and len(g.Features().centres) == 1


def test_side_names_match_the_resize_panel():
    top, front = g.Frame((0, 0, 0), (1, 0, 0), (0, 0, -1), (0, 1, 0)), g.Frame((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))
    left = g.Frame((0, 0, 0), (0, 0, 1), (0, 1, 0), (-1, 0, 0))
    assert g.side_names(top) == ["Left", "Right", "Front", "Back"]
    assert g.side_names(front) == ["Left", "Right", "Bottom", "Top"]
    assert g.side_names(left) == ["Back", "Front", "Bottom", "Top"]
