# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Opens .step / .stp files. STEP is Z-up millimetres; Cura's scene is Y-up, as for STL."""
import html
import os

import numpy

from PyQt6.QtCore import QUrl

from UM.Job import Job
from UM.Logger import Logger
from UM.Mesh.MeshData import MeshData
from UM.Mesh.MeshReader import MeshReader
from UM.Message import Message
from UM.MimeTypeDatabase import MimeType, MimeTypeDatabase
from UM.Resources import Resources
from UM.Scene.GroupDecorator import GroupDecorator

from cura.CuraApplication import CuraApplication
from cura.Scene.BuildPlateDecorator import BuildPlateDecorator
from cura.Scene.ConvexHullDecorator import ConvexHullDecorator
from cura.Scene.CuraSceneNode import CuraSceneNode
from cura.Scene.SliceableObjectDecorator import SliceableObjectDecorator

from . import step_support
from .CaddyScene import CaddyPartDecorator, Part

QUALITY_PREF = "cura_caddy/step_quality"
YUP = numpy.array([[1.0, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])     # STEP is Z-up


def lib_dir():
    return os.path.join(Resources.getDataStoragePath(), "cura_caddy_libs")


class StepReader(MeshReader):
    def __init__(self) -> None:
        super().__init__()
        self._supported_extensions = [".step", ".stp"]
        MimeTypeDatabase.addMimeType(MimeType(name="model/step", comment="STEP CAD file", suffixes=["step", "stp"]))
        CuraApplication.getInstance().getPreferences().addPreference(QUALITY_PREF, "normal")
        self._offer = None
        self._pending = []
        self._job = None

    def preRead(self, file_name, *args, **kwargs):
        """No library yet: ask about downloading it, without Cura also reporting a broken file."""
        try:
            if step_support.load(lib_dir()) is not None:
                return MeshReader.PreReadResult.accepted
        except Exception as exc:
            Logger.logException("e", "Cura Caddy: the STEP library would not load")
            self._say("The STEP library would not load: %s" % exc)
            return MeshReader.PreReadResult.cancelled
        self._pending.append(file_name)
        CuraApplication.getInstance().callLater(self.offerDownload)
        return MeshReader.PreReadResult.cancelled

    def _read(self, file_name):
        cascadio = step_support.load(lib_dir())
        if cascadio is None:
            return []
        from . import cadnotes, geom
        quality = CuraApplication.getInstance().getPreferences().getValue(QUALITY_PREF)
        try:
            parts = geom.read_glb(step_support.step_to_glb_bytes(cascadio, file_name, quality), cadnotes)
        except Exception as exc:
            Logger.logException("e", "Cura Caddy: could not read %s" % file_name)
            self._say("Could not read %s: %s" % (os.path.basename(file_name), exc))
            return []

        app = CuraApplication.getInstance()
        plate = app.getMultiBuildPlateModel().activeBuildPlate
        base = os.path.basename(file_name)
        meshes = []
        for _name, verts, faces, cad in parts:
            if len(faces) == 0:
                continue
            v = numpy.asarray(verts, dtype=numpy.float64)
            yup = numpy.column_stack([v[:, 0], v[:, 2], -v[:, 1]])  # same swap as the STL reader
            flat_v, flat_n = geom.flat_shaded(yup, numpy.asarray(faces))
            meshes.append((numpy.asarray(flat_v, dtype=numpy.float32), numpy.asarray(flat_n, dtype=numpy.float32),
                           cadnotes.moved(cad, YUP) if len(flat_v) == 3 * len(faces) else None))
        if not meshes:
            self._say("There is no solid or surface in %s." % base)
            return []
        # one shift for the whole file so parts keep their places relative to each other
        lo = numpy.min([m[0].min(axis=0) for m in meshes], axis=0)
        hi = numpy.max([m[0].max(axis=0) for m in meshes], axis=0)
        centre = (lo + hi) / 2.0
        nodes = []
        for i, (v, n, cad) in enumerate(meshes):
            node = CuraSceneNode()
            node.setMeshData(MeshData(vertices=v - centre, normals=n, file_name=file_name))
            node.setSelectable(True)
            node.setName(base if len(meshes) == 1 else "%s %d" % (base, i + 1))
            node.addDecorator(BuildPlateDecorator(plate))
            node.addDecorator(SliceableObjectDecorator())
            shift = numpy.identity(4)
            shift[:3, 3] = -centre
            node.addDecorator(CaddyPartDecorator(Part(cadnotes.moved(cad, shift), (), base)))
            nodes.append(node)
        if len(nodes) == 1:
            return nodes[0]
        group = CuraSceneNode()
        group.addDecorator(GroupDecorator())
        group.addDecorator(ConvexHullDecorator())
        group.addDecorator(BuildPlateDecorator(plate))
        for node in nodes:
            node.setParent(group)
        return group

    # ------------------------------------------------------------ library download
    def _say(self, text, title="Cura Caddy"):
        CuraApplication.getInstance().callLater(
            lambda: Message(html.escape(text), title=title, lifetime=0).show())

    def offerDownload(self) -> None:
        """Ask first. Nothing is fetched until the Download button is pressed."""
        if step_support.installed(lib_dir()):
            self._say("STEP support is already installed.")
            return
        info = step_support.wheel_info()
        if info is None:
            self._say("STEP files cannot be opened on this computer: there is no STEP library for it.")
            return
        if self._job is not None:
            return
        if self._offer is not None:
            self._offer.hide()
        text = ("Opening STEP files needs the OpenCASCADE library (cascadio %s, about %d MB), "
                "downloaded once from pypi.org and checked before use."
                % (step_support.VERSION, round(info[3] / 1e6)))
        by_hand = "Or put %s into the folder %s and open the file again." % (info[0], lib_dir())
        self._offer = Message(html.escape(text) + "<br/><br/><i>" + html.escape(by_hand) + "</i>",
                              title="STEP support", lifetime=0)
        self._offer.addAction("download", "Download", "", "Download the STEP library now")
        self._offer.actionTriggered.connect(self._onOffer)
        self._offer.show()

    def _onOffer(self, message, action) -> None:
        if action != "download" or self._job is not None:
            return
        message.hide()
        self._offer = None
        self._job = _DownloadJob()
        self._job.finished.connect(self._onDownloaded)
        self._job.start()

    def _onDownloaded(self, job) -> None:
        self._job = None
        if job.failure:
            self._say("The STEP library could not be downloaded: %s" % job.failure, "STEP support")
            return
        pending, self._pending = self._pending, []
        if not pending:
            self._say("STEP support is installed. You can open STEP files now.", "STEP support")
        for file_name in pending:
            CuraApplication.getInstance().readLocalFile(QUrl.fromLocalFile(file_name))


class _DownloadJob(Job):
    def __init__(self) -> None:
        super().__init__()
        self.failure = None
        self._message = None

    def run(self) -> None:
        self._message = Message("Downloading the STEP library...", title="STEP support", lifetime=0,
                                dismissable=False, progress=0)
        self._message.show()
        try:
            step_support.download(lib_dir(), lambda f: self._message.setProgress(int(f * 100)))
        except Exception as exc:
            Logger.logException("e", "Cura Caddy: STEP library download failed")
            self.failure = str(exc)
        finally:
            self._message.hide()
