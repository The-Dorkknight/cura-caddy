# Research notes (2026-12-22)

## Why Cura's own Scale tool misbehaves
Read from Uranium 5.13.0, `ScaleTool.py` and `ScaleOperation.py`:

- It scales about the object's own centre (`scale_around_point = position`), so the wall you are *not* dragging moves too. That is the "mirrored" far wall.
- It measures the drag as a plain distance from the handle (`.length()`), which has no sign. Drag past the centre and the direction reverses.
- With "uniform" ticked, one axis scales all three.

Cura Caddy keeps the far wall as the fixed point, uses the signed distance along the axis, and stops at 0.2 mm.

## What can be borrowed from PrusaSlicer
Checked against the file list and licence of the master branch, 16 December 2026:

| PrusaSlicer has | Taken? |
|---|---|
| Negative volumes, SVG/text volumes on a face, join / cut / modifier choice | The idea, yes: it is how our live volumes behave |
| STEP import (its own wrapper round OpenCASCADE) | Same library, through `cascadio` instead |
| Mesh boolean (CGAL) | Replaced by Manifold: smaller and Apache-2.0 |
| Measure, simplify, cut with connectors | Not in this version |
| Push/pull, chamfer, fillet, sketch | No file for any of these was found, so there was nothing to borrow |

No PrusaSlicer code is used. It is AGPL-3.0, which can't be mixed into a PolyForm Noncommercial plug-in, and it is C++ tied to its own window toolkit.

## Cheapest cut: let CuraEngine do it
A second mesh marked `cutting_mesh` with 0 walls, 0 top/bottom layers and 0 infill leaves a true void with normal walls round it. Tested with the real CuraEngine 5.13.0: 30 x 30 x 6 mm block, 16 mm pocket from 3 mm up. Printing moves inside the pocket above the pocket floor: 383 without the volume, 0 with it.

- Costs no mesh maths, works on broken meshes, and stays movable and resizable.
- The matching "add" volume is just a second model that overlaps, so there may be walls between the two. Fusing is stronger.

## Fusing
`manifold3d` 4.0.0 (Apache-2.0), 1.0 to 1.6 MB per system, runs in Cura's Python 3.12. On 2 shared cores: cut from a 405,000-triangle ball 0.2 s. Whole push/pull on a 437,000-triangle part 0.8 s plus 1.1 s to read the model once. Peak memory about 630 MB for that test process. Not measured on a 7th-gen i3.

## Chamfers and fillets
Not as hard as feared for sharp edges. A small wedge (or wedge minus an arc) is swept along the edge with proper mitres at corners, then cut off (outside edges) or added (inside edges). Checked by unit tests against hand sums for straight edges, loops, hole rims and inside corners.

- Limits: sharp edges only; three fillets meeting at a corner need the upright corners rounded first, then the top; no variable radius; edges on scanned or organic models won't work well.

## Stretch
Finds the longest section where every wall runs parallel to the drag, and only lengthens that. Holes stay round and ends keep their size. No boolean, so it also works on broken meshes.

## STEP
`cascadio` 0.1.1 (MIT, contains OpenCASCADE, LGPL-2.1) turns STEP into triangles. It is 17 to 28 MB per system, so it is fetched on first use instead of bundled. The STEP surfaces themselves are not kept: after import it is a mesh like any other.

## What the hard tests taught us (0.1.1)

- **Flush cuts leave skins.** On turned parts, a cutting volume whose sides lie exactly in the part's walls can leave a film nanometres thick. Random testing found it in about 3 % of inward pushes. The cutter now stands 0.002 mm proud of outside walls and 0.02 mm above the face.
- **Straight cutters are wrong for sloping tops.** Pushing the top of a dome with its own outline leaves a rim. Taking everything above the new level, but only while that is just this top, matches what a CAD user expects.
- **Residue:** in 30,000 random edits, before the sloping-top change, 8 results pinched at a point once rounded to 32-bit numbers. Their volumes were right; a later fuse on such a part may fall back to a live volume.
- **Cura's own normal calculation** took 7.8 s of a 10.2 s resize on 373,000 triangles. A vectorised version replaced it.

## Cura versions are not alike (0.2.1)

Found by starting seven real Curas, not by reading:

- **5.14 dropped `shapely`.** 5.8 has a cut-down one without `affinity`. A plug-in that imports either stops loading, and Cura only says "could not be loaded". The reason is in `cura.log` alone.
- **Python is 3.10 up to 5.8 at least and 3.12 from 5.10 on.** Compiled libraries must be bundled for both.
- **Tool panels** read values through `UM.ActiveTool` in 5.0 and 5.4 and through `UM.Controller` in 5.8 and later. With the wrong one the panel opens with its lower half blank.
- **Rule:** import nothing but numpy, Cura, PyQt6 and what is bundled. A unit test now holds that line.
- **Does a plug-in that failed to load block other panels?** Not in our tests: with the broken 0.2.0 in 5.4, 5.8, 5.13 and 5.14, Hybrid Supports and Scale still opened. A tool that raises an error while Cura switches tools does block them (found in the Staligtights work), so Caddy's tool now catches its own errors.

## Looking inside sliced layers (0.2.0)

- The node that holds the layers has a public `setLayerData`, so a clipped copy can be shown without patching Cura.
- Cura finds layers by counting lines. Hidden lines stay in the list, shrunk to a point, and its shader then draws nothing. Lines that cross the plane get a new corner on it.
- Clipping 2 million made-up lines took about 0.2 s on the test box, before the graphics upload. Above 500,000 lines the view follows when the arrow is let go.
- In Cura 5.13 `MeshData.getColors()` fails on this data; `getColorsAsByteArray()` works.
- A copy made of a hidden part stays hidden, and a copied part without a build plate number is invisible. Both are handled.
- Shared with the other Cura plug-ins as an artifact: https://claude.ai/artifact/XDhRZe4ZL3EiNv5ijmSvzA
