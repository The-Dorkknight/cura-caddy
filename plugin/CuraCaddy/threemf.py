# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""A plain 3MF that every slicer can open: only the core of the standard, in mm, Z up.

Cura's own writer gives every triangle its own three corners, so other slicers see a mesh full of gaps, and
numbers the first object 0, which the standard forbids. Here corners are shared and numbers start at 1.
No Cura imports.
"""
import zipfile
from xml.sax.saxutils import escape, quoteattr

import numpy as np

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
CURA = "http://software.ultimaker.com/xml/cura/3mf/2015/10"
_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
         '</Relationships>')


def joined(V, F):
    """Corners in the same place made one, at the precision of the file; flat slivers dropped.

    Returns (V, F, which of the old triangles are still there)."""
    V = np.round(np.asarray(V, float), 5) + 0.0
    U, w = np.unique(V, axis=0, return_inverse=True)
    G = w.reshape(-1)[np.asarray(F, np.int64)]
    keep = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 0] != G[:, 2])
    return U, G[keep], np.flatnonzero(keep)


def _num(x):
    return ("%.5f" % x).rstrip("0").rstrip(".") if x else "0"


def write(stream, parts, title, application, date):
    """parts: dicts with name, V and F from joined(), at = (x, y, z) on the plate, meta = {name: text}."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="%s" xmlns:cura="%s">\n'
           % (CORE, CURA)]
    for k, v in (("Title", title), ("Application", application), ("CreationDate", date)):
        out.append(' <metadata name="%s">%s</metadata>\n' % (k, escape(v)))
    out.append(" <resources>\n")
    for i, p in enumerate(parts, 1):
        out.append('  <object id="%d" type="model" name=%s>\n' % (i, quoteattr(p["name"])))
        if p["meta"]:
            out.append("   <metadatagroup>\n")
            out += ['    <metadata name=%s>%s</metadata>\n' % (quoteattr(k), escape(v)) for k, v in p["meta"].items()]
            out.append("   </metadatagroup>\n")
        out.append("   <mesh>\n    <vertices>\n")
        out += ['     <vertex x="%s" y="%s" z="%s"/>\n' % (_num(x), _num(y), _num(z)) for x, y, z in p["V"].tolist()]
        out.append("    </vertices>\n    <triangles>\n")
        out += ['     <triangle v1="%d" v2="%d" v3="%d"/>\n' % tuple(t) for t in p["F"].tolist()]
        out.append("    </triangles>\n   </mesh>\n  </object>\n")
    out.append(" </resources>\n <build>\n")
    for i, p in enumerate(parts, 1):
        out.append('  <item objectid="%d" transform="1 0 0 0 1 0 0 0 1 %s %s %s"/>\n' % ((i,) + tuple(_num(round(float(a), 5)) for a in p["at"])))
    out.append(" </build>\n</model>\n")
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", "".join(out))
