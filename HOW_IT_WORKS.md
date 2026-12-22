# How it works

| File (in `plugin/CuraCaddy`) | Job |
|---|---|
| `geom.py` | All the geometry, in world millimetres. No Cura imports. |
| `CaddyTool.py` | The toolbar tool: mouse, modes, apply. |
| `CaddyScene.py` | Cura side: mesh to world and back, undo operations, live volumes. |
| `CaddyHandle.py` | Arrows and previews. A `ToolHandle`, so it is never sliced or measured. |
| `SectionView.py` | The cut-open view: solid parts in Prepare, sliced layers in Preview. |
| `CaddyPanel.qml` | The panel. |
| `StepReader.py`, `step_support.py` | STEP files and the on-request download. |
| `vendor_loader.py`, `vendor/` | `manifold3d` for four systems. |

- **Edits** are one small solid cut from or joined to the part. Fusing runs it through Manifold; a live volume hands the same solid to CuraEngine.
- **Live cut**: a child mesh with `cutting_mesh` on and 0 walls, 0 top/bottom and 0 infill. The engine leaves a void with the part's own walls round it.
- **Section view in Prepare**: the part is switched invisible and a cut-open copy is drawn in its place. The copy is never sliced. Leaving the tool, deselecting or saving brings the part back.
- **Section view in Preview**: each sliced object gets a clipped copy of its lines through Cura's own `setLayerData`; the original goes back afterwards.
- **Undo**: each action is one Cura operation holding the old and new mesh. A whole drag is one step.
- **Big models**: over 60,000 triangles a dragged wall moves when you let go instead of live; over 300,000, Apply runs in the background.
- Cura's scene is Y-up; the panel shows Z-up like the rest of Cura. STEP is turned the same way as STL.
- Nothing in Cura is patched.

## Testing

```
python3 -m pytest tests -q                         # needs numpy, manifold3d, pytest
python3 tests/smoke_cura.py squashfs-root/AppRun --wheel cascadio-....whl --save-docs
```

Add `--steps plane` for the section view and plane cut, `--steps deep` for project files, big models and edits in a row, and `--no-manifold` with it to see what happens when the library is missing. `python3 tests/fuzz_geom.py 600` makes random parts and random edits.

The second runs a real Cura under `xvfb-run` with a throwaway HOME.
