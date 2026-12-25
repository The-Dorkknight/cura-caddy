# How it works

| File (in `plugin/CuraCaddy`) | Job |
|---|---|
| `geom.py` | All the geometry, in world millimetres. No Cura imports. |
| `CaddyTool.py` | The toolbar tool: mouse, modes, apply. |
| `cadnotes.py` | CAD faces and hardpoints, and their text form for 3MF files. No Cura imports. |
| `threemf.py`, `sharing.py` | The export for any slicer: makes the cuts real and writes a plain 3MF through Cura's own save dialog. |
| `CaddyScene.py` | Cura side: mesh to world and back, undo operations, live volumes. |
| `CaddyHandle.py` | Arrows and previews. A `ToolHandle`, so it is never sliced or measured. |
| `SectionView.py` | The cut-open view: solid parts in Prepare, sliced layers in Preview. |
| `CaddyPanel.qml` | What is in the control panel. |
| `CaddyWindow.py`, `CaddyWindow.qml` | The control panel window round it, with Apply and Cancel. |
| `ControlPanel.py`, `ToolButtonPanel.qml` | Shared by all of Matthew's Cura plug-ins: the window's place and size, and handing the graphics back to Cura. |
| `StepReader.py`, `step_support.py` | STEP files and the on-request download. |
| `vendor_loader.py`, `vendor/` | `manifold3d` for four systems. |

- **Edits** are one small solid cut from or joined to the part. Fusing runs it through Manifold; a live volume hands the same solid to CuraEngine.
- **Live cut**: a child mesh with `cutting_mesh` on and 0 walls, 0 top/bottom and 0 infill. The engine leaves a void with the part's own walls round it.
- **Section view in Prepare**: the part is switched invisible and a cut-open copy is drawn in its place. The copy is never sliced. Leaving the tool, deselecting or saving brings the part back.
- **Section view in Preview**: each sliced object gets a clipped copy of its lines through Cura's own `setLayerData`; the original goes back afterwards.
- **Snapping**: the outline of the clicked face is split into straight edges and round parts (points on a straight run are dropped; three or more equal steps that bend alike and fit a circle count as round). Everything within a few screen pixels is a candidate; centres, corners and edge middles win over edges, and edges over whole millimetres.
- **Turning to the sketch**: the camera moves for 0.25 s until it looks along the face's normal, with the face filling the space beside the panel. It stands 0.0005 off square above a flat face, because Cura cannot tell which way is up from exactly overhead.
- **Speed**: the drawing over the part is built as whole arrays, not line by line.
- **Clicks with a second window open**: Cura reads what you clicked from the graphics context in use. The panel hands Cura's back after each drawing and before each mouse event.
- **Ghosts**: every fused sketch is kept in the part's list of edits, in the part's own coordinates, and moved along with each edit. Round holes elsewhere are found from walls that run straight along the drawing direction and fit a circle.
- **Export for any slicer**: Cura's own 3MF gives each triangle its own corners, so other slicers see a mesh full of gaps. This one shares corners and uses only the core of the standard. The part before the cuts, and the cuts, are kept in the notes, so Caddy can take it apart again.
- **CAD notes**: the STEP library gives the exact surface behind every triangle. After an edit, triangles that were left alone keep their face; new ones are matched to the old surfaces, and what is left over becomes new faces. Just before any save, the notes are put in each model's metadata, which Cura's own 3MF writer stores. Nothing in Cura is changed. Notes are only believed on opening if the mesh still has the same size and triangle count.
- **Distances**: measured from the face's outer straight edges level with the shape, or from its outline where there is none. The numbers on the part are drawn as small rods, so no font is needed.
- **Undo**: each action is one Cura operation holding the old and new mesh. A whole drag is one step.
- **Big models**: over 60,000 triangles a dragged wall moves when you let go instead of live; over 300,000, Apply runs in the background.
- Cura's scene is Y-up; the panel shows Z-up like the rest of Cura. STEP is turned the same way as STL.
- **Cura's factory reset** empties the plug-in folder while Cura still runs. Cura then stops with a crash report on any plug-in tool with a panel, so Caddy leaves its panel out and asks for a restart.
- **Tab and E** are taken from Cura's window only while a sketch is finished and no text box is in use. Otherwise E stays Cura's support blocker.
- Nothing in Cura is patched.

## Testing

```
python3 -m pytest tests -q                         # needs numpy, manifold3d, pytest
python3 tests/smoke_cura.py squashfs-root/AppRun --wheel cascadio-....whl --save-docs
```

Add `--steps snap` for sketch snapping and distances, `--steps view` for turning to the sketch and the window, `--steps notes` for the CAD notes and the export (needs `--wheel`), `--steps ghosts` for lining up with fused sketches, `--steps draw` for a finished sketch, Tab and E (real key presses, needs libXtst), `--steps bodies` for cutting stacked bodies, `--steps stuck` for getting out of the cut view and Cura's reset (add `--with <Staligtights folder>` to run beside it), `--steps prof` for timings, `--steps plane` for the section view and plane cut, `--steps deep` for project files, big models and edits in a row, and `--no-manifold` with it to see what happens when the library is missing. `python3 tests/fuzz_geom.py 600` makes random parts and random edits.

The second runs a real Cura under `xvfb-run` with a throwaway HOME.
