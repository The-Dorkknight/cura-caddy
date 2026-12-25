# Changelog

## 0.6.1-wip (2026-12-24)

From Matthew's own use in Cura 5.14 on Linux Mint.

- **The cut view can be closed:** a **Close cut view** button, Esc, or closing the window. Before, only a tick box did it, and closing the window left the part cut open.
- **No more crash report after Cura's factory reset.** The reset empties Caddy's folder while Cura still runs, and Cura then crashed on Caddy's icon or menu. Now it says to restart Cura.
- **A finished sketch stays put:** drawing elsewhere starts nothing. Drag it to move it, drag a side or corner to size it.
- **Tab** goes through the numbers, **E** goes to the depth (extrude).
- **Bodies and live volumes can be drawn on:** click a face. Before, that only edited the volume itself.
- **Fixed: extrusions could vanish in a plane cut.** What was drawn on a live volume hung under that volume, and the cut and Fuse left it out.
- **Fixed:** a number box that still had the cursor wrote its old number back later, which could change the size of another body.
- **Fixed:** a click just off the part's outline while editing a body deselected it and dropped the sketch.
- **Fixed:** an edit could be refused with "the model changed" when it hadn't.
- **Tested for real** (Linux, software graphics, simulated mouse, real key presses): 25 checks for sketching and keys in Cura 5.4, 5.8, 5.10, 5.12, 5.13 and 5.14; 30 for cutting stacked bodies in 5.4 and 5.14; 14 for getting out of the cut view, also beside Staligtights 0.6.1 in 5.14; everything older again in 5.14, the basics and more in 5.4 and 5.13. 81 unit tests.
- **Not tested:** the exact part that lost its extrusion, real Windows, Mac, a 7th-gen i3, a print.

## 0.6.0-wip (2026-12-23)

Ghost sketches, and a 3MF that opens in other slicers (both asked for by Matthew).

- **Ghosts:** a fused sketch stays as a faint outline. New sketches snap to its centre, corners, edges and size, and can be measured from it, on any parallel face. Ghosts follow stretches, scaling, moves, undo and cutting in two, and come back from a saved file.
- **Round holes and posts anywhere in the part** can be lined up with, also when they don't reach the face being drawn on (`geom.round_parts`).
- **Export 3MF for any slicer...** (`threemf.py`, `sharing.py`) replaces the 0.5.0 export, which only Cura could use properly: other slicers saw thousands of gaps, and live cuts as solid lumps. Now it is one watertight solid.
- **Make sketches editable again:** takes such a file apart again in Cura. One undo step.
- **Fixed:** after a resize or a cut laid flat, the positions of sketches in the saved notes were wrong.
- **Tested for real** (Linux, software graphics, simulated mouse): 14 ghost checks in each of Cura 5.4, 5.8, 5.10, 5.12, 5.13 and 5.14; 34 for the notes and the export in 5.4, 5.8, 5.13 and 5.14; everything else again in 5.14, parts of it in 5.4 and 5.13. 81 unit tests.
- **The export was opened and sliced** in Cura 5.14, PrusaSlicer 2.7.2, OrcaSlicer 2.4.2 and Bambu Studio 2.6.0 (from their command lines): one watertight solid, same volume in each. The G-code from the first three ran through Klipper's own test mode for an Ender 3 to the end, and uses only commands that are in Marlin's source.
- **Not tested:** other slicers, a real printer or board, real Windows, Mac, a 7th-gen i3.

## 0.5.0-wip (2026-12-23)

CAD notes in 3MF files (Matthew's idea), and a kit for the UltiMaker Marketplace.

- **Reopen and carry on:** volumes you haven't fused keep their sketch when a 3MF or project is saved and opened again (`cadnotes.py`, `CaddyScene.py`). Before, the numbers were lost.
- **Hardpoints for STEP parts:** every triangle keeps the exact plane, cylinder, cone, sphere or torus it came from, through pockets, cuts, chamfers, stretches, undo and splitting. Saved in the 3MF with the CAD corners. Parts from an STL that you edit get the flat and round faces that can be found.
- **A list of what was done** to the part, saved too.
- **Export 3MF...** button and a **Keep CAD notes in 3MF files** tick in the control panel.
- **`tools/caddy_3mf.py`** reads the notes without Cura and writes hardpoint STLs. Format in `CAD_NOTES.md`.
- **`tools/make_marketplace.py`** makes the folder to submit to the UltiMaker Marketplace: upload zip, texts, pictures, steps and checks.
- **Tested for real** (Linux, software graphics, simulated mouse): 26 new checks in each of Cura 5.4, 5.8, 5.10, 5.12, 5.13 and 5.14. In 5.14 also the 61 basic checks, 33 for snapping, 25 for the view, 43 for Plane and 23 deep ones; the basic ones in 5.4, 5.8 and 5.13 too. 76 unit tests.
- **Not tested:** the 3MF in other slicers, the Marketplace form itself, real Windows, Mac, a 7th-gen i3, a print.

## 0.4.0-wip (2026-12-23)

Sketching made quicker and easier to read (asked for by Matthew).

- **Quicker** (`CaddyHandle.py`): redrawing the sketch took up to 166 ms for every mouse move on a busy face (a plate with 24 holes). Now about 7 ms on the same box.
- **Flat** (`CaddyTool.py`): the first click on a face turns the view to look straight at it; then you draw. **3D view** swings back to show the depth. It returns by itself after Apply or Cancel. There is a tick to turn this off.
- **Clearer:** white face, filled shape (orange cuts, green adds), width and height written on it. The depth box and arrow only show in 3D.
- **Control panel window** (`CaddyWindow.py`, `CaddyWindow.qml`, `ControlPanel.py`): every setting is now in a window you can move and resize. Apply and Cancel stay in sight; Enter and Esc do the same. STEP detail is in there too.
- **Fix in the shared window code:** after a new window opened, Cura could miss clicks on the model until the next redraw. It is now put right before every mouse event.
- **Tested for real** (Linux, software graphics, simulated mouse): 25 new checks, the 33 for snapping and the 57 basic ones in each of Cura 5.4, 5.8, 5.10, 5.12, 5.13 and 5.14; Plane mode's 43 in 5.4, 5.13 and 5.14; the 23 deep ones in 5.14. 61 unit tests. Cura's own slicing engine dropped its connection in one of the runs and the same check passed when repeated.
- **Not tested:** a real mouse and graphics card, real Windows, Mac, a 7th-gen i3, a print.

## 0.3.0-wip (2026-12-22)

Placing a sketch exactly where you want it (asked for by Matthew).

- **Snapping** (`geom.py`: `Features`, `CaddyTool.py`): to edges, corners, the middle of an edge, and level with a centre. It shows what it will catch before you press. Shift or a tick box turns it off.
- **Centres:** the face, holes, openings, rounded corners and unfused volumes are found and marked. You can press inside a hole to start a circle on its centre.
- **Distances from the edges:** drawn on the part, and typed in the panel. **Measure from...** picks another edge or a hole.
- **Drag a drawn shape to move it.** Before, dragging inside it started a new one. Applied live volumes can be dragged and measured too.
- **Circles** can stop exactly at an edge, or at the size of the hole underneath.
- **Tested for real** (Linux, software graphics, simulated mouse): 33 new checks in each of Cura 5.4, 5.8, 5.13 and 5.14, and the older 57 and 43 again in 5.14. 61 unit tests.
- **Not tested:** a real mouse and graphics card, real Windows, Mac, a 7th-gen i3, a print.

## 0.2.2-wip (2026-12-22)

Artwork only. The plug-in's code is the same as 0.2.1.

- **Artwork:** Matthew's golf bag picture with the 3D-printed title is now the README banner, the web page header, the manual and promo covers, and the picture shown when a link is shared (`docs/images/artwork.webp`, `banner.webp`, `social-preview.jpg`).

## 0.2.1-wip (2026-12-22)

A fix for "The plugin CuraCaddy could not be loaded" (reported by Matthew).

- **Fix:** 0.2.0 did not load in Cura 5.14 or 5.8. It used `shapely`, which 5.14 no longer ships and 5.8 only has in part. Outlines and connected faces are now plain numpy (`geom.py`: `Polygon`, `_labels`), so neither `shapely` nor `scipy` is needed.
- **Fix:** in Cura 5.4 the panel was blank under the mode buttons (`CaddyPanel.qml`).
- **Older Curas:** fusing, push/pull and STEP now work with Python 3.10 too (`vendor/`, `step_support.py`).
- **Says why:** if it ever fails to start, a message in Cura and the installer's Check both give the reason. The installer no longer shows an old failure after an update.
- **Safer:** an error in the tool is logged and cannot stop Cura opening other tools' panels (`CaddyTool.py`).
- **Tested for real** (Linux, software graphics): 5.14 with 61, 43 and 23 checks; 5.13 with 57 and 43; 5.8 with 61, 43 and 23; 5.4 with 57 and 43. 5.6, 5.10 and 5.12 were only started. Side by side with Hybrid Supports 0.6.6 and Staligtights 0.5.3. 58 unit tests.
- **Not tested:** a print, real Windows, Mac, a 7th-gen i3, a real mouse and graphics card, Cura Stress View alongside.

## 0.2.0-wip (2026-12-22)

- **New Plane mode** (`CaddyTool.py`, `SectionView.py`, `geom.py`): section view and plane cut, along X, Y, Z or a clicked face, with tilt and flip.
- **Section view** stays on in the other modes. Clicks go through the part that is taken away, and live volumes are shown worked in.
- **Section view in Preview:** the same plane cuts the sliced layers open, support and infill included. Cura's own layers go back afterwards and the G-code is never touched.
- **Plane cut:** both halves side by side on the plate, or only the shown side, with the cut face laid flat if wanted. One undo step.
- **Fix:** opened from the Extensions menu, a tall panel ran off the bottom of the window (Sketch had this too).
- **Tested for real** (Cura 5.13.0, Linux, software graphics): 43 new checks, run three times, plus the earlier 61, 23 and 3. 54 unit tests.
- **Not tested:** a print, real Windows, Mac, a 7th-gen i3, a real mouse and graphics card, Cura's compatibility layer view.

## 0.1.1-wip (2026-12-22)

A checking release: harder tests, and fixes for what they found.

- **Push/Pull:** about 1 inward push in 30 on turned parts left a hair-thin skin or a broken surface at the old height. Fixed (`geom.py`: `_clear_of_walls`).
- **Push/Pull:** pushing the top of a cone, dome or chamfered block left a sharp rim standing round the pit. It now takes the whole top down (`_whole_top`).
- **Fusing:** the result is checked at the precision Cura stores it in, and cleaned a little more if needed.
- **Reopened projects:** FUSE ALL now finds added volumes as well as cuts.
- **Big models:** typed resize of 373,000 triangles 10.2 s -> 2.3 s, background push 11.3 s -> 3.5 s on the test box. A dragged wall is live up to 60,000 triangles and applies on release above that.
- **Message:** when the solid library is missing it says so, instead of blaming the model.
- **Tested for real** (Cura 5.13.0, Linux, software graphics): 61 basic checks, 23 deep ones (project save and reopen, five edits in a row, big model, two models, slicing fused parts) and 3 with the solid library removed. 51 unit tests. Random edits on made-up parts: `tests/fuzz_geom.py`.
- **Windows, under Wine only:** the geometry and STEP tests pass with the bundled Windows library. The installer ran with one Windows file-copy call swapped out, because Wine lacks it. Cura for Windows itself was not run.
- **Not tested:** a print, real Windows, Mac, a 7th-gen i3, a real mouse and graphics card.

## 0.1.0-wip (2026-12-22)

First version.

- Resize from one side (drag or type), Scale or Stretch, keep proportions.
- Sketch: rectangle, circle, slot, hexagon, free outline; live cutting / added volumes or Fuse; FUSE ALL.
- Push/Pull faces; set the diameter of holes and posts.
- Chamfer and fillet on sharp edges.
- STEP import (library fetched on request).
- Installer for Linux, Windows and Mac.
- Tested for real: 61 checks in Cura 5.13.0 (Linux, software graphics) and 48 unit tests. Not tested: a print, Windows, Mac, a 7th-gen i3.
