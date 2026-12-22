# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Write the sample bracket used by the smoke test: a 70 x 45 x 12 plate, two 8 mm holes, a back wall."""
import struct
import sys

import manifold3d as m
import numpy as np

part = m.Manifold.cube((70, 45, 12), True).translate((0, 0, 6))
part += m.Manifold.cube((70, 8, 24), True).translate((0, 18.5, 12))
for x in (-25, 25):
    part -= m.Manifold.cylinder(40, 4, 4, 48, True).translate((x, -6, 0))
mesh = part.to_mesh()
tri = np.asarray(mesh.vert_properties)[:, :3][np.asarray(mesh.tri_verts)]
with open(sys.argv[1], "wb") as f:
    f.write(b"\0" * 80 + struct.pack("<I", len(tri)))
    for t in tri:
        f.write(struct.pack("<3f", 0, 0, 0) + t.astype("<f4").tobytes() + b"\0\0")
