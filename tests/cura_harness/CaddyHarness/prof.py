import os, time
from PyQt6.QtCore import QUrl
from UM.Scene.Selection import Selection
from UM.Logger import Logger
def run(h):
    app, c = h.app, h.app.getController()
    app.readLocalFile(QUrl.fromLocalFile(os.environ.get("CC_PROF_MODEL", os.environ["CC_HARNESS_MODEL"])))
    for _ in range(40):
        yield 1000
        if h.nodes(): break
    n = h.nodes()[0]; Selection.clear(); Selection.add(n); h.camera(); yield 1500
    c.setActiveTool("CuraCaddy"); h.tool = c.getActiveTool(); yield 1000
    t = h.tool
    if hasattr(t, "_opts") and "turn" in t._opts: t.command("turn=false")
    t.command("mode=sketch"); t.command("shape=rect"); yield 500
    top = float(t._bounds(n)[1][1])
    for w in h.drag3d((-20.4, top, 10), (12, top, -4)): yield w
    sk = t._sk
    t._drag = {"type": "draw", "a": sk["frame"].to2d(numpy_point(-20, top, 10))[0]}
    N = 30
    x, y = h.pixel((5, top, 2)).x(), h.pixel((5, top, 2)).y()
    cam = c.getScene().getActiveCamera()
    ex = 2 * x / cam.getViewportWidth() - 1; ey = 2 * y / cam.getViewportHeight() - 1
    out = {}
    def tick(name, f):
        t0 = time.perf_counter(); f(); out[name] = out.get(name, 0) + (time.perf_counter() - t0) * 1000 / N
    for i in range(N):
        t._pending_move = None
        tick("snap+move", lambda: t._moveDraw(ex + i * .002, ey))
        tick("draw list", t._draw)
        tick("build mesh", lambda: t._handle._build(t._handle.unitSize()))
        tick("state once", t.getState)
        tick("panel", t.propertyChanged.emit)
    n = [0]; orig = t.getState
    t.getState = lambda: (n.__setitem__(0, n[0] + 1), orig())[1]
    t.propertyChanged.emit(); del t.getState
    out["state calls per change"] = n[0]
    from PyQt6.QtCore import QCoreApplication
    w = app.getMainWindow()
    t0 = time.perf_counter()
    for i in range(10):
        t._handle.show(*[t._handle._arrows, t._handle._lines, t._handle._canvas]); w.grabWindow()
    out["whole frame (software GL)"] = (time.perf_counter() - t0) * 100
    t._drag = None
    h.check("profiled", True, {k: round(v, 1) for k, v in out.items()})


def numpy_point(*p):
    import numpy
    return numpy.array(p, float)
