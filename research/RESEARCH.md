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

## Finding centres and edges in a mesh (0.3.0)

An STL has no circles, only short straight steps, so they are worked out from the outline of the clicked face:

- Points on a straight run are dropped first (within 0.004 mm).
- A closed outline of 12 or more even steps that fits one circle is a hole. With fewer sides it is treated as a polygon, so an octagon keeps its edges to snap to.
- Three or more equal steps that bend alike, between straight edges, are a rounded corner. Tested with 16, 48 and 200 steps to the circle.
- On a 63,000-triangle part, finding the face and everything on it took about 40 ms on the test box. Above 150,000 triangles nothing is searched while only pointing; snapping starts when the button goes down.
- Cura has no text for tools to draw in the scene, so the numbers are seven-segment figures made of rods, turned to face the camera.

## Making the sketch quick and readable (0.4.0)

- **Where the time went.** Not in finding edges or in Cura: 166 ms of every mouse move on a 24-hole plate went on building the overlay, one small rod at a time in Python. Building all rods of a colour in one numpy step took 7 ms on the same box (two cores, no graphics card).
- **Why it was hard to read.** The sketch was drawn in perspective from wherever the camera stood, so a square looked like a diamond. CAD programs turn to face the plane; so does this now.
- **Two steps, not one.** Turning while the button is held would slide the face from under the pointer, so the first click only turns. If you already face the plane, the first press draws.
- **Cura's perspective matrix is doubled.** All terms, the bottom row too, are twice the textbook values. Work out sizes with `p[0,0] / |p[3,2]|`, not `p[0,0]`.
- **Exactly overhead has no "up".** `lookAt` straight down spins the view. Standing 0.0005 off square fixes it and cannot be seen.
- **A second window can steal clicks more than once.** Cura reads the selection picture from the current graphics context. Handing it back when the window reports a finished drawing was not enough: after its first showing the window took it again without another signal, and every click missed. An event filter on Cura's main window now hands it back before each mouse event. This applies to every Cura plug-in with its own window.

## CAD notes in 3MF (0.5.0)

- **Cura has a place for this.** Each model has a `metadata` dictionary. Cura's 3MF writer stores it per object, in mesh exports as well as projects, and the reader gives it back. Checked in 5.4 and 5.14: over 100 KB of text with quotes and angle brackets came back the same, and Cura without Caddy kept it through a second save.
- **Not used:** `WorkspaceMetadataStorage`. It only works for project files and isn't tied to a model.
- **Why 3MF suits hardpoints better than STL.** The hardpoint STL has 16 bits per triangle: enough for "a cylinder", not for its radius and axis. In 3MF there is room for the exact surface.
- **Exact faces from STEP.** cascadio can write the kernel's surfaces and a face number per triangle (`include_brep=True`). On the test part, no corner was more than 0.0001 mm off its surface.
- **Keeping faces through an edit.** The boolean library returns new triangles. Those left alone are recognised by their corners. Others are tested against each old surface: all three corners on it, and facing the right way. Curved faces get the slack their own old triangles needed, because a cut makes new corners on the flat facets. Left-overs are looked at again as new flat or round faces.
- **Resizes.** A face may move, or scale with the part, or neither. Each is tried against the real corners. A hole that is no longer round is marked `free`, not called a cylinder.
- **Safety.** A 3MF can come from anywhere. Wrong length, bad numbers, unknown types and compressed bombs are refused, and the model still opens.
- **Marketplace rules** come from UltiMaker's wiki page "Creating Packages Plugins For The Marketplace": zip of one folder named like the package id, licence file in it, changelog for big updates, at most 50 MB, works on every system Cura runs on, sends no user data, changes only its own preferences, no updates outside their system. Picture sizes are not given there.
- **Other readers.** lib3mf 2.5.0, the 3MF Consortium's own library, opens the files Cura 5.4 saves, with or without notes, with the same single warning. It refuses files from Cura 5.13 and 5.14, also without the notes, because those Curas number the first object 0 ("No Model Object ID has been given"). With the numbers raised by one, the same files open, notes included. trimesh opens them all. So the notes do no harm there, but programs built on lib3mf may not open 3MFs from new Curas at all.

## Other slicers, and printers (0.6.0)

- **What Cura's own 3MF looks like elsewhere.** The test part (2,036 triangles): PrusaSlicer 2.7.2 reported 6,108 open edges and 2,036 separate pieces, because Cura gives every triangle its own three corners. A live cut came in as a second solid.
- **One file for all.** PrusaSlicer, and Bambu Studio with OrcaSlicer, each have their own way to mark a part as a cut, and neither is Cura's. So the export makes the cuts real and keeps the pieces in the notes instead.
- **Result.** The same file in PrusaSlicer 2.7.2, OrcaSlicer 2.4.2 and Bambu Studio 2.6.0: one piece, no open edges, 33,872.55 mm3 in all three, the same as in Cura. lib3mf 2.5.0 reads it in strict mode with no warnings.
- **Printers.** Marlin and Klipper read G-code, not 3MF. The export was sliced in Cura 5.14 and PrusaSlicer for an Ender 3, in OrcaSlicer with its Ender 3 profile, and in Bambu Studio with its A1 profile. Klipper (22 Dec 2026, built for the Ender 3 board) ran the first three from start to end in its test mode and produced the motor commands. A file with a move off the bed was refused, so the test can fail. OrcaSlicer's Ender 3 profile adds M201, M203 and M205, which Klipper reports as unknown and skips. Every command in those three files is in Marlin's source (22 Dec 2026). No real board or printer was used.
- Bambu Studio's command line crashed with its Ender 3 V2 profile. It does the same with a plain STL, so it isn't the export.
