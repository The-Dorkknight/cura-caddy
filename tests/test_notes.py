# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""CAD notes: the faces of tests/data/surfaces.step must survive edits, moves, resizes and the trip through text."""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "plugin", "CuraCaddy")]
import cadnotes as c  # noqa: E402
import geom as g  # noqa: E402
import step_support  # noqa: E402

cascadio = pytest.importorskip("cascadio")
pytest.importorskip("manifold3d")


@pytest.fixture(scope="module")
def part():
    data = step_support.step_to_glb_bytes(cascadio, os.path.join(HERE, "data", "surfaces.step"))
    (_name, V, F, cad), = g.read_glb(data, c)
    return V, F, cad


def kinds(cad):
    k = [f["t"] for f in cad.faces]
    return {t: k.count(t) for t in set(k)}


def worst(cad, V, F):
    """Furthest any corner is from the face it is said to be on."""
    return max(c.off_surface(cad.faces[i], V[np.unique(F[t])])[0].max()
               for i, t in c._groups(cad.ids, len(cad.faces)) if cad.faces[i]["t"] != "free")


def test_step_gives_exact_faces(part):
    V, F, cad = part
    k = kinds(cad)
    assert (cad.ids >= 0).all() and "free" not in k
    assert k["cylinder"] == 2 and k["cone"] == 1 and k["torus"] == 1 and k["sphere"] >= 1 and k["plane"] >= 7
    assert worst(cad, V, F) < 1e-4
    assert sorted(round(f["r"], 4) for f in cad.faces if f["t"] == "cylinder") == [4.0, 7.0]


def test_plain_glb_reading_is_unchanged(part):
    data = step_support.step_to_glb_bytes(cascadio, os.path.join(HERE, "data", "surfaces.step"))
    (_n, V, F), = g.read_glb(data)
    assert np.array_equal(V, part[0]) and np.array_equal(F, part[1])


def test_faces_survive_an_edit(part):
    V, F, cad = part
    t = g.Topo(V, F)
    top = g.region_at(t, t.raycast((30, 5, 90), (0, 0, -1))[0])
    fr = g.frame_for(top)
    uv = fr.to2d(np.array([[29.0, 33.0, 12.0]]))[0]
    V2, F2 = g.sketch(t, fr, g.rect(6, 6).moved(*uv), 5.0, "cut").apply(t)
    new = c.carried(cad, V, F, V2, F2)
    k = kinds(new)
    assert (new.ids >= 0).mean() > 0.999
    assert k["torus"] == 1 and k["cone"] == 1 and k["cylinder"] == 2
    assert sum(f["from"] == "edit" for f in new.faces) == 5           # four walls and a floor
    assert worst(new, V2, F2) < 0.01
    assert len(c.corners(new, V2, F2)) >= len(c.corners(cad, V, F)) + 8


def test_moves_and_mirrors(part):
    V, F, cad = part
    a, s = np.radians(33), np.array([-1.0, 1, 1])
    m = np.identity(4)
    m[:3, :3] = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]) @ np.diag(s) * 1.5
    m[:3, 3] = 5, -7, 11
    new = c.moved(cad, m)
    assert kinds(new) == kinds(cad)
    assert worst(new, V @ m[:3, :3].T + m[:3, 3], F) < 2e-4


def test_uneven_scale_does_not_claim_round_holes(part):
    V, F, cad = part
    S = V * (2.0, 1.0, 1.0)
    new = c.reshaped(cad, V, F, S, F)
    k = kinds(new)
    assert k["plane"] == kinds(cad)["plane"] and "cylinder" not in k and "torus" not in k
    assert worst(new, S, F) < 1e-3


def test_stretch_keeps_round_holes(part):
    V, F, cad = part
    S = g.drag_box(V, 0, 1, np.ptp(V[:, 0]) + 20, "stretch", g.stretch_gap(V, F, 0))
    new = c.reshaped(cad, V, F, S, F)
    assert kinds(new) == kinds(cad) and worst(new, S, F) < 1e-3


def test_text_round_trip(part):
    V, F, cad = part
    d = c.loads(c.dumps({"format": c.FORMAT, "version": 1, "mesh": c.shape_of(V, F), "hardpoints": c.pack_cad(cad, V, F)}))
    new = c.unpack_cad(d["hardpoints"], len(F))
    assert np.array_equal(new.ids, cad.ids) and worst(new, V, F) < 1e-4
    assert np.allclose(c.same_mesh(d["mesh"], V + 3, F), 3, atol=1e-3)
    assert c.same_mesh(d["mesh"], V * 1.01, F) is None and c.same_mesh(d["mesh"], V, F[1:]) is None


@pytest.mark.parametrize("bad", [
    {}, {"triangles": "!!", "faces": []}, {"triangles": "AAAA", "faces": []},
    {"faces": [{"t": "plane"}]}, {"faces": [{"t": "plane", "o": [0, 0, float("nan")], "a": [0, 0, 1]}]},
    {"faces": []}])
def test_bad_notes_are_refused(part, bad):
    V, F, cad = part
    d = dict(c.pack_cad(cad, V, F), **bad) if bad and "triangles" not in bad else bad
    assert c.unpack_cad(d, len(F)) is None
    for text in ("", "[]", "{", '{"format":"caddy-notes","version":99}', None):
        assert c.loads(text) is None


def test_a_bomb_is_refused():
    import base64
    import zlib
    d = {"triangles": base64.b64encode(zlib.compress(bytes(50_000_000))).decode(), "faces": [{"t": "free"}]}
    assert c.unpack_cad(d, 100) is None


def test_plain_stl_faces_are_found():
    import manifold3d as m
    man = m.Manifold.cube((40, 30, 10)) - m.Manifold.cylinder(12, 5, 5, 64).translate((20, 15, -1))
    x = man.to_mesh()
    V, F = np.asarray(x.vert_properties, float), np.asarray(x.tri_verts, np.int64)
    cad = c.found(V, F)
    assert kinds(cad) == {"plane": 6, "cylinder": 1} and len(c.corners(cad, V, F)) == 8
    assert [f["r"] for f in cad.faces if f["t"] == "cylinder"] == [pytest.approx(5, abs=1e-3)]


# ---------------------------------------------------------------- the plain 3MF, and ghosts
def test_plain_3mf_is_joined_up_and_reads_back(tmp_path, part):
    import threemf
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    import caddy_3mf
    V, F, cad = part
    U, G, old = threemf.joined(V, F)
    t = g.Topo(U, G)
    assert t.closed and len(U) < len(V)
    notes = {"format": c.FORMAT, "version": 1, "mesh": c.shape_of(U, G), "edits": [], "source": 'a "b" <c>.step',
             "hardpoints": c.pack_cad(c.Cad(cad.ids[old], cad.faces), U, G)}
    path = tmp_path / "x.3mf"
    threemf.write(str(path), [{"name": 'a "b" <c> & d', "V": U, "F": G, "at": (10, 20, 6), "meta": {"cura:caddy_part": c.dumps(notes)}}],
                  "t & t", "test", "2026-12-23")
    got, = caddy_3mf.read(str(path))
    assert got["name"] == 'a "b" <c> & d' and got["source"] == 'a "b" <c>.step'
    assert np.allclose(got["V"], U + (10, 20, 6), atol=2e-5) and np.array_equal(got["F"], G)
    assert kinds(got["cad"]) == kinds(cad) and worst(got["cad"], got["V"], got["F"]) < 1e-4


def test_mesh_text_round_trip_and_rubbish(part):
    V, F, _cad = part
    V2, F2 = c.unpack_mesh(c.pack_mesh(V, F))
    assert np.allclose(V, V2, atol=1e-5) and np.array_equal(F, F2)
    for bad in ({"v": "AAAA", "f": "AAAA"}, c.pack_mesh(V, F + len(V)), c.pack_mesh(V * np.nan, F)):
        with pytest.raises(Exception):
            c.unpack_mesh(bad)


def outline(e, poly):
    return g.Frame(*(np.array(k, float) for k in e["frame"])).to3d(poly.moved(e["x"], e["y"]).pts)


def test_ghosts_follow_a_resize():
    e = {"do": "sketch", "shape": "rect", "w": 10.0, "h": 6.0, "x": 3.0, "y": -2.0, "r": 0.0, "depth": 4.0,
         "frame": [[1, 2, 5], [0, 1, 0], [-1, 0, 0], [0, 0, 1]]}
    P = outline(e, g.rect(10, 6))
    grow = np.array([2.0, 1.5, 1.0])
    new = c.resized_entry(e, P, lambda p: p * grow + (7, 0, 0))
    assert np.allclose(outline(new, g.rect(new["w"], new["h"])), P * grow + (7, 0, 0), atol=1e-6)
    assert new["w"] == pytest.approx(15) and new["h"] == pytest.approx(12)
    disc = dict(e, shape="circle", h=10.0)
    Q = outline(disc, g.circle(10))
    assert "frame" not in c.resized_entry(disc, Q, lambda p: p * grow)          # an oval is no circle
    new = c.resized_entry(disc, Q, lambda p: p * 3 + 1)
    assert new["w"] == pytest.approx(30) and np.allclose(outline(new, g.circle(30)).mean(0), Q.mean(0) * 3 + 1, atol=1e-6)


def test_old_notes_do_not_show_ghosts_in_the_wrong_place():
    a = {"do": "sketch", "frame": 1, "shape": "rect"}
    assert len(c.ghosts_of([a, {"do": "resize"}, a])) == 1 and len(c.ghosts_of([a, {"do": "resize", "followed": True}, a])) == 2


def test_round_parts_are_found_anywhere(part):
    V, F, _cad = part
    got = g.round_parts(g.Topo(V, F), np.array([0.0, 0, 1]))
    assert sorted(round(r, 2) for _c, r in got) == [4.0, 7.0]
    assert {tuple(np.round(p[:2], 2)) for p, _r in got} == {(15.0, 20.0), (42.0, 20.0)}
    assert g.round_parts(g.Topo(V, F), np.array([1.0, 0, 0])) == []
