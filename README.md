# Cura Caddy

![Cura Caddy: a golf bag full of 3D-printed club heads](docs/images/banner.webp)

**WORK IN PROGRESS: MANY FEATURES MAY BE BROKEN**

> **Work in progress (0.6.1-wip).** Tested in real UltiMaker Cura 5.4 to 5.14 on a Linux test box with software graphics. **Nothing has been printed yet, and Windows and Mac have not been tried.**
>
> Source-available, non-commercial ([PolyForm Noncommercial 1.0.0](LICENSE.md)). No warranty, no liability.

📘 [Manual as one PDF](docs/CuraCaddy-manual.pdf) · 🎬 [Promo pictures to narrate over](docs/promo/CuraCaddy-promo-screen.pdf) ([tall](docs/promo/CuraCaddy-promo-shorts.pdf)) · [Project page](https://The-Dorkknight.github.io/cura-caddy/)

A CAD mode for Cura: pull one wall to size, sketch a pocket, push a face, round an edge, cut it open with a plane, open STEP files.

| Resize one wall | Sketch on a face |
|---|---|
| ![Six arrows, one per wall](docs/images/resize.webp) | ![Rounded rectangle being drawn on the top face](docs/images/sketch.webp) |
| **Turns to face your sketch** | **Or see it in 3D** |
| ![Looking straight at the face, sizes written on the shape](docs/images/view_flat_sketch.webp) | ![The same sketch from the side, with its depth](docs/images/view_3d_sketch.webp) |
| **Snaps to centres and edges** | **Shows and takes distances** |
| ![Pointer snapped to the centre of a hole](docs/images/snap_hole_centre.webp) | ![Circle on a hole, 10 mm and 16.5 mm from the edges](docs/images/snap_circle_dims.webp) |
| **Fused sketches stay as ghosts** | **Opens in any slicer, comes apart again in Cura** |
| ![Underneath the part: the outline of a pocket cut from above, its centre snapped to](docs/images/ghost_underneath.webp) | ![An exported part reopened, with a button that makes the sketch editable again](docs/images/notes_revive.webp) |
| **Push / Pull** | **Chamfer / Fillet** |
| ![Top face pulled up 4 mm](docs/images/pushpull.webp) | ![One edge picked for a fillet](docs/images/edge.webp) |
| **Section view** | **Section view of the sliced layers** |
| ![A part cut open through a hole](docs/images/plane_section.webp) | ![Walls, infill and support cut open in Preview](docs/images/preview_section.webp) |
| **Plane cut** | **Editing with the section on** |
| ![Two halves side by side on the plate](docs/images/plane_cut_halves.webp) | ![A hole seen from the inside](docs/images/plane_inside_edit.webp) |
| **Holes by diameter** | **STEP faces, kept in the 3MF** |
| ![Hole set to 12 mm](docs/images/pushpull_hole.webp) | ![A STEP part with edits and a live cut; the panel counts its CAD faces](docs/images/notes_panel.webp) |

## Why not just Scale?

Cura's Scale tool scales about the middle, so the far wall moves too. It also ignores which way you drag, so dragging past the middle turns round. Here the opposite wall stays put, sizes snap to 1 mm, and nothing flips.

## Install

1. Close Cura.
2. Double-click `Install-Linux.sh` (choose **Run**), `Install-Windows.bat` or `Install-Mac.command` (first time: right-click, **Open**). Needs Python 3.
3. Press **Install**, **Start Cura**, close it, press **Check**.

Cura greys the tool buttons until a model is selected. **Extensions > Cura Caddy > Control panel** also works; on an empty plate it gives you a 20 x 20 x 10 mm block to start from, because Cura hides tool panels when there is nothing on the plate.

## Use

| Mode | Do this |
|---|---|
| Resize | Drag an arrow, or type X / Y / Z and pick which side to keep. **Stretch** lengthens a plain section so holes keep their size. |
| Sketch | Click a flat face: the view turns to look straight at it. Drag a shape (or click points), set depth, Cut or Add, Apply. |
| Push/Pull | Click a face or hole, drag or type, Enter. |
| Edge | Click near a sharp edge, choose chamfer or fillet, Apply. |
| Plane | Drag the arrow to look inside. **Cut here** splits the part, keeping both halves or one, cut face down if you like. **Close cut view** (or Esc) makes it whole again. |

Everything is in one **control panel window**. Move it, resize it, or close it and carry on; it comes back where you left it. Open it with the tool's icon or **Extensions > Cura Caddy > Control panel**. **Enter** applies, **Esc** cancels. Closing the window also closes a cut view.

### Sketching flat

- The first click on a face turns the view square on to it, beside the panel. The next drag draws. Drawing on a face you are already looking at starts straight away.
- The face turns white and the shape is filled in: orange to cut, green to add, with its width and height written on it.
- **3D view** swings back so you can see and drag the depth. **Look straight at it** returns. You can also orbit by hand at any time.
- After Apply or Cancel the view goes back to where it was, unless you turned it yourself.
- Prefer it the old way? Untick **Turn to face the sketch**.

### Changing a finished sketch

- Once a shape is drawn, nothing new starts by accident. **Drag the shape** to move it, **drag a side or corner** to size it (circles by their rim).
- **Tab** goes to the next number, Shift+Tab back.
- **E** for extrude: the view tips up and the depth is ready to type. **Enter** applies.
- **Esc** drops the sketch. **Apply** finishes it; then you can draw the next one.
- Select a body or volume you made to change it again. **Click a face of it** (without dragging) to draw on that face instead.

![A finished sketch, sized by its corners](docs/images/draw_finished.webp)

### Placing a sketch

- **Snapping.** Point at a face: small crosses mark its centres (the face, holes, openings, rounded corners, volumes you haven't fused). The pointer also catches corners, the middle of an edge, edges, and lines level with a centre. A circle can catch "touches the edge" or the size of the hole it sits on. Hold **Shift** for no snapping and 0.1 mm steps, or untick **Snap to edges and centres**.
- **Move it.** Drag the shape itself. Its sides and its middle snap too.
- **Distances.** The gap to the nearest edges is drawn on the part. The panel has all four; type one and the shape moves, keeping its size. Circles and hexagons are measured to their middle, other shapes to their side. The tick box changes that.
- **Measure from...** then click an edge or a hole to measure from that instead. Zero and zero puts the shape exactly on the hole.
- **Centre on face** does what it says.
- **Ghosts.** A sketch you fused stays as a faint purple outline. New sketches snap to its centre, corners, edges and size, from any parallel face, also from underneath. It follows the part when you resize, move or cut it. Untick **Show fused sketches** to hide them.
- **Round holes and posts** anywhere in the part can be lined up with too, even if they don't come through the face you draw on.

![Placed 12.5 mm from the centre of a hole](docs/images/snap_from_hole.webp)

**Section view** stays on in the other modes, so you can click a hole from the inside. **Close cut view**, **Esc** or closing the window ends it. Slice, open **Preview** with the model selected, and the same plane cuts the layers open: walls, infill and support. It never changes the print.

**Live volume** (default) stays a separate see-through shape you can select and change; Cura's slicer does the cutting. **Fuse** / **FUSE ALL** makes it part of the model. Added material bonds better when fused. Ctrl+Z undoes everything.

## STEP files

The first time you open one, Cura Caddy asks before downloading the OpenCASCADE library (`cascadio`, 17 to 28 MB, about 45 to 105 MB unpacked) from pypi.org, and checks it. To do it by hand, put the wheel in the folder the message names. STEP becomes an ordinary triangle mesh. The exact CAD faces are kept beside the mesh (see below). A badly damaged STEP file is refused; because the library runs inside Cura, a file that crashes OpenCASCADE would take Cura with it.

## CAD notes in 3MF files

Two ways to save:

| | **Export 3MF for any slicer...** (in the control panel) | Cura's own Save Project |
|---|---|---|
| For | sharing, other slicers | carrying on in Cura, with printer settings |
| Your cuts | made real: one solid part | stay separate volumes |
| Opens in | Cura, PrusaSlicer, OrcaSlicer, Bambu Studio (tested), and anything that follows the 3MF standard | Cura |
| Editable again in Cura | yes: press **Make sketches editable again** | yes |

Printers don't read 3MF models. Slice it, and send the G-code. (Bambu's own printers take a sliced `.gcode.3mf` from Bambu Studio.)

Caddy's notes inside the file:

- **Sketches you haven't fused can be edited again** when you reopen it: size, position, depth, shape.
- **CAD faces and hardpoints.** For a STEP part, every triangle still knows which exact plane, cylinder, cone, sphere or torus it came from, also after pockets, cuts and stretches. A mesh-to-CAD program can use that instead of guessing.
- **What was done** to the part, in order.

Cura without Caddy opens these files as usual, and keeps the notes if it saves them again. `python3 tools/caddy_3mf.py part.3mf` shows what is inside, and can write [hardpoint STLs](https://github.com/The-Dorkknight/hardpoint-stl). Format: [CAD notes](CAD_NOTES.md). Untick **Keep CAD notes in 3MF files** to leave them out.

## Limits

- Section view in Preview needs a sliced model. It doesn't work on a G-code file you open, because Cura hides its tools then.
- Splitting in two needs a watertight model. If it isn't, you can still look inside, or cut one side away as a live volume.
- Plane cuts the selected part and its Caddy volumes. Meshes other plug-ins put in it, such as Staligtights tubes, stay where they were: remove them, cut, and add them again. To see them, slice and use Plane in Preview.
- Halves come out plain: no pins or dovetails to line them up yet.
- After reopening a 3MF, fused edits are listed but can't be undone. Volumes you haven't fused can still be edited.
- A Cura project shows live cuts as extra solids in other slicers. Use **Export 3MF for any slicer...** for those.
- The export needs a watertight model if there are live volumes. Modifiers made by other tools, such as support blockers, are left out.
- Scaling a part one way only turns round ghosts oval, so those are dropped.
- STEP parts become triangles on import. You cannot save back to STEP.
- UltiMaker Cura 5.4 or newer (tested: 5.4.0, 5.8.1, 5.10.2, 5.12.1, 5.13.0, 5.14.0; 5.6 was only started). 5.0 could not be run here.
- Fuse, Push/Pull and Edge need a watertight model. If it isn't, cuts and adds from Push/Pull and Edge become live volumes.
- Distances are typed once, not remembered as rules: if you resize the part later, the sketch does not follow.
- Edge distances run along the face's own two directions. For a sloping edge use **Measure from...**.
- Edge works on sharp edges only. It refuses a "whole loop" that mixes inside and outside edges.
- Drawing on a face picks the selected model. The first click on an unselected model only selects it.
- A volume that has been scaled loses its sketch numbers (it can still be moved, resized and fused).

## Tested / not tested

| Tested | Not tested |
|---|---|
| Cura 5.4, 5.8, 5.10, 5.12, 5.13 and 5.14 on Linux: every mode with posted mouse events, undo, slicing a live cut, installer, STEP ask-and-download (from a local copy of the wheel) | Cura on real Windows, Mac (Intel or Apple), Flatpak, Bazzite, Mint |
| Section view and plane cut, in Prepare and Preview |  |
| Snapping, distances, turning to the sketch and the panel window, in the same six |  |
| CAD notes: STEP part edited, saved as part and project, reopened, edited again | Turning the 3MF back into STEP; SuperSlicer, Creality Print, Simplify3D |
| The export opened and sliced in Cura 5.14, PrusaSlicer 2.7.2, OrcaSlicer 2.4.2 and Bambu Studio 2.6.0; the G-code of the first three run through Klipper | The file dialogs and windows of those other slicers; a Marlin board |
| Project save and reopen, a 373,000-triangle model, thousands of random edits, geometry under Windows Python (in Wine) | A real print; a 7th-gen i3; a real mouse and GPU |

More: [How it works](HOW_IT_WORKS.md) · [CAD notes](CAD_NOTES.md) · [Research notes](research/RESEARCH.md) · [Changelog](CHANGELOG.md) · [Third-party parts](THIRD_PARTY.md)

Project started 2026-12-22 11:21. [Build log](docs/HISTORY.md) · [Security](SECURITY.md)
