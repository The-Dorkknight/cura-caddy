# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Export 3MF for any slicer: makes the cuts real, then writes a plain 3MF. Used through Cura's own save dialog."""
import datetime

import numpy

from UM.Logger import Logger
from UM.Mesh.MeshWriter import MeshWriter

from . import cadnotes, geom, threemf
from .CaddyScene import apply

Z_UP = numpy.array([[1.0, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]])      # Cura's scene to a 3MF file
KEEP_LIVE = 60000           # triangles: bigger parts are not kept twice


def finished(job, plate, by):
    """One part, ready for threemf.write."""
    V, F, cad, log = job["V"], job["F"], job["cad"], list(job["log"])
    if job["volumes"]:
        edits = []
        for v in job["volumes"]:
            solid = geom.Topo(v["V"], v["F"])
            edits.append(geom.Edit("cut" if v["cut"] else "join", (solid.V, solid.F), v["name"]))
        V, F = geom.boolean(geom.Topo(V, F), edits)
        if cad is not None and job["keep"]:
            cad = cadnotes.carried(cad, job["V"], job["F"], V, F)
        log += [v["entry"] for v in job["volumes"]]
    up = apply(Z_UP, V)
    c = numpy.round((up.min(axis=0) + up.max(axis=0)) / 2, 4)
    to = Z_UP.copy()
    to[:3, 3] = -c
    U, G, old = threemf.joined(apply(to, V), F)
    meta = dict(job["settings"])
    if job["keep"] and (cad is not None or log or job["volumes"]):
        try:
            d = {"format": cadnotes.FORMAT, "version": cadnotes.VERSION, "by": by, "mesh": cadnotes.shape_of(U, G),
                 "source": job["source"], "edits": [cadnotes.moved_entry(e, to) for e in log]}
            cad = cadnotes.Cad(cad.ids[old], cadnotes.moved(cad, to).faces) if cad is not None else \
                cadnotes.found(U, G) if len(G) <= 20000 else None
            if cad is not None and cad.faces:
                d["hardpoints"] = cadnotes.pack_cad(cad, U, G)
            if job["volumes"] and len(job["F"]) + sum(len(v["F"]) for v in job["volumes"]) <= KEEP_LIVE:
                base = threemf.joined(apply(to, job["V"]), job["F"])
                d["live"] = dict(cadnotes.pack_mesh(*base[:2]), off=[0, 0, 0], volumes=[
                    dict(cadnotes.pack_mesh(*threemf.joined(apply(to, v["V"]), v["F"])[:2]), name=v["name"], cut=bool(v["cut"]),
                         entry=cadnotes.moved_entry(v["entry"], to)) for v in job["volumes"]])
            meta["cura:" + cadnotes.PART_KEY] = cadnotes.dumps(d)
        except Exception:                       # the notes are an extra: the part itself is still saved
            Logger.logException("w", "Cura Caddy: could not write the CAD notes")
    return {"name": job["name"], "V": U, "F": G, "at": c + (plate[0], plate[1], 0.0), "meta": meta}


class SharedWriter(MeshWriter):
    def __init__(self, jobs, plate, title, by) -> None:
        super().__init__(add_to_recent_files=False)
        self._jobs, self._plate, self._title, self._by = jobs, plate, title, by

    def write(self, stream, nodes, mode=MeshWriter.OutputMode.BinaryMode, **kwargs):
        try:
            parts = [finished(j, self._plate, self._by) for j in self._jobs]
            threemf.write(stream, parts, self._title, self._by, datetime.date.today().isoformat())
            return True
        except Exception as exc:
            Logger.logException("e", "Cura Caddy: the export failed")
            self.setInformation(exc.args[0] if isinstance(exc, geom.GeomError) else str(exc))
            return False


class Handler:
    """Stands in for Cura's file handler in the save dialog, with this one format."""

    def __init__(self, writer) -> None:
        self._writer = writer

    def getSupportedFileTypesWrite(self):
        return [{"id": "CuraCaddy", "extension": "3mf", "description": "3MF for any slicer",
                 "mime_type": "application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
                 "mode": MeshWriter.OutputMode.BinaryMode, "hide_in_file_dialog": False}]

    def getWriter(self, _id):
        return self._writer
