# CAD notes in 3MF files (format version 1)

Cura Caddy writes what it knows about a part into the 3MF that Cura saves: which CAD face each triangle came from, where the CAD corners (hardpoints) are, what was done to the part, and the sketch behind each volume that hasn't been fused.

It is a normal 3MF. Nothing else about the file changes, and a program that doesn't know the notes skips them.

This is the [hardpoint STL](https://github.com/The-Dorkknight/hardpoint-stl) idea with more room. An STL has 16 spare bits per triangle, so it can only say "this is a cylinder". A 3MF can say "this cylinder has a radius of 4 mm and its axis is here".

## Where they are

In `3D/3dmodel.model`, in the `<metadatagroup>` of an `<object>`, as one line of JSON:

| Name | On |
|---|---|
| `cura:caddy_part` | a part Caddy opened from STEP or changed |
| `cura:caddy_volume` | a volume Caddy made that hangs under a part |

`cura:` is Cura's own prefix, already declared in its files. Cura drops it if someone without Caddy opens the file and saves it again, so match on the part after the colon.

When a part has volumes under it, Cura puts the part's mesh in a separate object and joins them with components. The notes stay on the object with the components.

## Both kinds

```json
{"format": "caddy-notes", "version": 1, "by": "Cura Caddy 0.5.0",
 "mesh": {"triangles": 2036, "lo": [-37, -11, -20], "hi": [37, 11, 20]}, ...}
```

`mesh` is a check. If the triangle count or the size (`hi` minus `lo`) doesn't match the mesh, the shape was changed by something else: ignore the notes. If only the position differs, shift everything by that much.

All coordinates are those of the `<vertex>` list in mm, before any transform. Cura's meshes are Y-up; the build item turns them.

## Parts

| Field | Meaning |
|---|---|
| `source` | the file it was opened from, name only |
| `edits` | what was done, oldest first: `do`, `text`, and for sketches the same fields as below |
| `hardpoints.faces` | the CAD faces |
| `hardpoints.triangles` | one 32-bit little-endian integer per triangle, in file order: its face, or -1 for not known. zlib, then base64 |
| `hardpoints.corners` | points where three or more faces meet |

A face has a type `t` and says where it came `from`: `step` (exact, from the CAD kernel), `edit` (made by an edit) or `found` (worked out from the mesh).

| `t` | Fields |
|---|---|
| `plane` | `o` a point, `a` the normal |
| `cylinder` | `o` a point on the axis, `a` axis, `r` radius |
| `cone` | `o`, `a`, `r` radius at `o` (0 = the tip), `h` half-angle in radians, growing along `a` |
| `sphere` | `o` centre, `r` |
| `torus` | `o` centre, `a` axis, `r` ring radius, `r2` tube radius |
| `free` | nothing: a curved face with no simple form |

Treat them as hints and check them against the mesh.

## The export for any slicer

**Export 3MF for any slicer...** writes one solid per part with the cuts made real. Coordinates are Z-up there, and each object holds its own mesh. If there were live volumes, `live` says how it was before:

| Field | Meaning |
|---|---|
| `live.v`, `live.f` | corners (32-bit floats) and triangles (32-bit integers) of the part without its volumes; zlib, then base64 |
| `live.off` | add this to those coordinates |
| `live.volumes` | for each: `name`, `cut` (true or false), `v`, `f`, and `entry`, its sketch |

The last edits in `edits` are those volumes, in the same order. Parts over 60,000 triangles don't get this. Any change to the part in Caddy drops it.

An edit of `resize` with `followed` means that the sketches before it were moved along. Without it (files from 0.5.0) their positions can't be trusted.

## Volumes

`sketch` has `shape` (rect, circle, hex, slot, poly), `w`, `h`, `x`, `y`, `r` (corner radius), `depth`, `through`, `op` (cut or join), `base` (the points of a free shape and its size), and `frame`: origin, x, y and normal of the sketch plane.

## Reading them

`python3 tools/caddy_3mf.py part.3mf` lists what is inside. Add `--hardpoint-stl folder` to write a hardpoint STL for a mesh-to-CAD program. `read()` in the same file gives meshes and faces to other Python programs.

## What has been tested

- Real Cura 5.4 to 5.14 on Linux: STEP part, pocket, stretch, live cut, saved as part and as project, reopened. Every face came back and stayed within 0.001 mm of the mesh. The sketch could be edited again.
- Cura without Caddy opens such a file and keeps the notes when it saves again (5.4 and 5.14).
- The hardpoint STL made from it passes the checks of the hardpoint-stl project.

- lib3mf (the official 3MF library) reads files from Cura 5.4 the same with or without the notes. It refuses every file with a model from Cura 5.13 and 5.14, notes or not, because Cura numbers the first object 0.
- The export for any slicer: lib3mf reads it in strict mode without a warning. PrusaSlicer 2.7.2, OrcaSlicer 2.4.2 and Bambu Studio 2.6.0 each read one watertight solid of the right volume, and slice it.

Not tested: turning the result back into STEP.

## Limits

- Fused edits are listed, not undoable after reopening. Volumes you haven't fused can still be edited.
- In a Cura project, other slicers read a live cut as an extra solid. Use the export instead.
- Over 200,000 triangles only the drawing notes are kept. For plain STL parts, faces are only looked for up to 20,000 triangles, and for at most 2 seconds.
- Stretching or scaling a round hole out of round turns it into `free`.
