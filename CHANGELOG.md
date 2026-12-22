# Changelog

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
