# Cura Caddy

![Cura Caddy: a golf bag full of 3D-printed club heads](docs/images/banner.webp)

**WORK IN PROGRESS: MANY FEATURES MAY BE BROKEN**

> **Work in progress (0.2.2-wip).** Tested in real UltiMaker Cura 5.4, 5.8, 5.13 and 5.14 on a Linux test box with software graphics. **Nothing has been printed yet, and Windows and Mac have not been tried.**
>
> Source-available, non-commercial ([PolyForm Noncommercial 1.0.0](LICENSE.md)). No warranty, no liability.

📘 [Manual as one PDF](docs/CuraCaddy-manual.pdf) · 🎬 [Promo pictures to narrate over](docs/promo/CuraCaddy-promo-screen.pdf) ([tall](docs/promo/CuraCaddy-promo-shorts.pdf)) · [Project page](https://The-Dorkknight.github.io/cura-caddy/)

A CAD mode for Cura: pull one wall to size, sketch a pocket, push a face, round an edge, cut it open with a plane, open STEP files.

| Resize one wall | Sketch on a face |
|---|---|
| ![Six arrows, one per wall](docs/images/resize.webp) | ![Rounded rectangle being drawn on the top face](docs/images/sketch.webp) |
| **Push / Pull** | **Chamfer / Fillet** |
| ![Top face pulled up 4 mm](docs/images/pushpull.webp) | ![One edge picked for a fillet](docs/images/edge.webp) |
| **Section view** | **Section view of the sliced layers** |
| ![A part cut open through a hole](docs/images/plane_section.webp) | ![Walls, infill and support cut open in Preview](docs/images/preview_section.webp) |
| **Plane cut** | **Editing with the section on** |
| ![Two halves side by side on the plate](docs/images/plane_cut_halves.webp) | ![A hole seen from the inside](docs/images/plane_inside_edit.webp) |
| **Holes by diameter** | **STEP files** |
| ![Hole set to 12 mm](docs/images/pushpull_hole.webp) | ![An imported STEP part](docs/images/step_part.webp) |

## Why not just Scale?

Cura's Scale tool scales about the middle, so the far wall moves too. It also ignores which way you drag, so dragging past the middle turns round. Here the opposite wall stays put, sizes snap to 1 mm, and nothing flips.

## Install

1. Close Cura.
2. Double-click `Install-Linux.sh` (choose **Run**), `Install-Windows.bat` or `Install-Mac.command` (first time: right-click, **Open**). Needs Python 3.
3. Press **Install**, **Start Cura**, close it, press **Check**.

Cura greys the tool buttons until a model is selected. **Extensions > Cura Caddy > Open Cura Caddy** also works; on an empty plate it gives you a 20 x 20 x 10 mm block to start from, because Cura hides tool panels when there is nothing on the plate.

## Use

| Mode | Do this |
|---|---|
| Resize | Drag an arrow, or type X / Y / Z and pick which side to keep. **Stretch** lengthens a plain section so holes keep their size. |
| Sketch | Click a flat face, drag a shape (or click points), set depth, Cut or Add, Apply. |
| Push/Pull | Click a face or hole, drag or type, Enter. |
| Edge | Click near a sharp edge, choose chamfer or fillet, Apply. |
| Plane | Drag the arrow to look inside. **Cut here** splits the part, keeping both halves or one, cut face down if you like. |

**Section view** stays on in the other modes, so you can click a hole from the inside. Slice, open **Preview** with the model selected, and the same plane cuts the layers open: walls, infill and support. It never changes the print.

**Live volume** (default) stays a separate see-through shape you can select and change; Cura's slicer does the cutting. **Fuse** / **FUSE ALL** makes it part of the model. Added material bonds better when fused. Ctrl+Z undoes everything.

## STEP files

The first time you open one, Cura Caddy asks before downloading the OpenCASCADE library (`cascadio`, 17 to 28 MB, about 45 to 105 MB unpacked) from pypi.org, and checks it. To do it by hand, put the wheel in the folder the message names. STEP becomes an ordinary triangle mesh. A badly damaged STEP file is refused; because the library runs inside Cura, a file that crashes OpenCASCADE would take Cura with it.

## Limits

- Section view in Preview needs a sliced model. It doesn't work on a G-code file you open, because Cura hides its tools then.
- Splitting in two needs a watertight model. If it isn't, you can still look inside, or cut one side away as a live volume.
- Halves come out plain: no pins or dovetails to line them up yet.
- After saving and reopening a project, live volumes still cut, add and fuse, but their sketch numbers are gone.
- STEP parts become triangles on import. You cannot save back to STEP.
- UltiMaker Cura 5.4 or newer (tested: 5.4.0, 5.8.1, 5.13.0, 5.14.0; 5.6, 5.10.2 and 5.12.1 were only started). 5.0 could not be run here.
- Fuse, Push/Pull and Edge need a watertight model. If it isn't, cuts and adds from Push/Pull and Edge become live volumes.
- Edge works on sharp edges only. It refuses a "whole loop" that mixes inside and outside edges.
- Drawing on a face picks the selected model. The first click on an unselected model only selects it.
- A volume that has been scaled loses its sketch numbers (it can still be moved, resized and fused).

## Tested / not tested

| Tested | Not tested |
|---|---|
| Cura 5.4, 5.8, 5.13 and 5.14 on Linux: every mode with posted mouse events, undo, slicing a live cut, installer, STEP ask-and-download (from a local copy of the wheel) | Cura on real Windows, Mac (Intel or Apple), Flatpak, Bazzite, Mint |
| Section view and plane cut, in Prepare and Preview |  |
| Project save and reopen, a 373,000-triangle model, thousands of random edits, geometry under Windows Python (in Wine) | A real print; a 7th-gen i3; a real mouse and GPU |

More: [How it works](HOW_IT_WORKS.md) · [Research notes](research/RESEARCH.md) · [Changelog](CHANGELOG.md) · [Third-party parts](THIRD_PARTY.md)

Project started 2026-12-22 11:21. [Build log](docs/HISTORY.md) · [Security](SECURITY.md)
