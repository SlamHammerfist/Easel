"""Vector paths (the Pen tool): Bézier curves made of anchor points with handles.

A path:    {"name": str, "subs": [sub, ...]}
A subpath: {"nodes": [node, ...], "closed": bool}
A node:    [ax, ay, ix, iy, ox, oy, smooth]
           the anchor, the handle on the side of the previous node ("in"), the handle towards the next node
           ("out"), and whether the two handles stay in line (1) or move independently (0). A handle at the
           anchor itself means there is none (a corner).

Plain lists and dicts, so they copy cheaply for undo and go straight into JSON for saving.
"""
import math

import numpy as np

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath

AX, AY, IX, IY, OX, OY, SMOOTH = range(7)


def node(x, y):
    return [float(x), float(y), float(x), float(y), float(x), float(y), 0]


def new_path(name):
    return {"name": name, "subs": []}


def copy_path(p):
    return {"name": p["name"], "subs": [{"nodes": [list(n) for n in s["nodes"]], "closed": bool(s["closed"])}
                                        for s in p["subs"]]}


def copy_paths(paths):
    return [copy_path(p) for p in paths]


def anchor(n):
    return QPointF(n[AX], n[AY])


def h_in(n):
    return QPointF(n[IX], n[IY])


def h_out(n):
    return QPointF(n[OX], n[OY])


def has_in(n):
    return abs(n[IX] - n[AX]) > 1e-6 or abs(n[IY] - n[AY]) > 1e-6


def has_out(n):
    return abs(n[OX] - n[AX]) > 1e-6 or abs(n[OY] - n[AY]) > 1e-6


def set_out(n, pt, mirror=True):
    """Put the out handle at pt; with `mirror`, the in handle goes opposite at the same distance (smooth)."""
    n[OX], n[OY] = pt.x(), pt.y()
    if mirror:
        n[IX], n[IY] = 2 * n[AX] - pt.x(), 2 * n[AY] - pt.y()
        n[SMOOTH] = 1


def move_handle(n, which, pt, keep_smooth=True):
    """Move one handle ("in" or "out"). A smooth point turns its other handle to stay in line (keeping that
    handle's length); otherwise the point becomes a corner."""
    a = anchor(n)
    if which == "in":
        n[IX], n[IY] = pt.x(), pt.y()
        other = (OX, OY)
    else:
        n[OX], n[OY] = pt.x(), pt.y()
        other = (IX, IY)
    if not (keep_smooth and n[SMOOTH]):
        n[SMOOTH] = 0
        return
    d = pt - a
    ln = math.hypot(d.x(), d.y())
    olen = math.hypot(n[other[0]] - n[AX], n[other[1]] - n[AY])
    if ln < 1e-6 or olen < 1e-6:
        return
    n[other[0]] = n[AX] - d.x() / ln * olen
    n[other[1]] = n[AY] - d.y() / ln * olen


def translate_node(n, dx, dy):
    for i in (AX, IX, OX):
        n[i] += dx
    for i in (AY, IY, OY):
        n[i] += dy


def make_corner(n):
    n[IX], n[IY], n[OX], n[OY] = n[AX], n[AY], n[AX], n[AY]
    n[SMOOTH] = 0


def segments(sub):
    """(i, j) node index pairs for each curve of a subpath."""
    k = len(sub["nodes"])
    out = [(i, i + 1) for i in range(k - 1)]
    if sub["closed"] and k > 1:
        out.append((k - 1, 0))
    return out


def seg_points(sub, i, j):
    a, b = sub["nodes"][i], sub["nodes"][j]
    return anchor(a), h_out(a), h_in(b), anchor(b)


def bez(p0, p1, p2, p3, t):
    u = 1 - t
    return p0 * (u * u * u) + p1 * (3 * u * u * t) + p2 * (3 * u * t * t) + p3 * (t * t * t)


def sub_qpath(sub, qp=None):
    qp = qp if qp is not None else QPainterPath()
    nodes = sub["nodes"]
    if not nodes:
        return qp
    qp.moveTo(anchor(nodes[0]))
    for i, j in segments(sub):
        _, c1, c2, p3 = seg_points(sub, i, j)
        qp.cubicTo(c1, c2, p3)
    if sub["closed"] and len(nodes) > 1:
        qp.closeSubpath()
    return qp


def to_qpath(path):
    """The whole path as a QPainterPath. Where subpaths overlap, the overlap is left out (a shape inside
    another makes a hole)."""
    qp = QPainterPath()
    qp.setFillRule(Qt.OddEvenFill)
    for s in path["subs"]:
        sub_qpath(s, qp)
    return qp


def fill_qpath(path):
    """What Fill Path and Make Selection use: open subpaths are filled as though closed."""
    qp = QPainterPath()
    qp.setFillRule(Qt.OddEvenFill)
    for s in path["subs"]:
        if len(s["nodes"]) >= 2:
            sub_qpath({"nodes": s["nodes"], "closed": True}, qp)
    return qp


def polylines(path):
    """Each subpath flattened into points, for stroking with a brush: [(points, closed)]."""
    out = []
    for s in path["subs"]:
        if len(s["nodes"]) < 2:
            continue
        polys = sub_qpath(s).toSubpathPolygons()
        if polys:
            out.append(([QPointF(p) for p in polys[0]], s["closed"]))
    return out


def transform(path, m):
    """Map every anchor and handle through a QTransform (in place); returns the path."""
    for s in path["subs"]:
        for n in s["nodes"]:
            for x, y in ((AX, AY), (IX, IY), (OX, OY)):
                q = m.map(QPointF(n[x], n[y]))
                n[x], n[y] = q.x(), q.y()
    return path


def bounds(path):
    r = to_qpath(path).controlPointRect()
    return r if not r.isNull() else QRectF()


def is_empty(path):
    return not any(len(s["nodes"]) >= 2 for s in path["subs"])


def split(sub, i, j, t):
    """Add an anchor point on the curve from node i to node j at t, keeping the curve's shape. Returns the
    new node's index."""
    nodes = sub["nodes"]
    p0, p1, p2, p3 = seg_points(sub, i, j)
    a = p0 + (p1 - p0) * t
    b = p1 + (p2 - p1) * t
    c = p2 + (p3 - p2) * t
    d = a + (b - a) * t
    e = b + (c - b) * t
    f = d + (e - d) * t
    nodes[i][OX], nodes[i][OY] = a.x(), a.y()
    nodes[j][IX], nodes[j][IY] = c.x(), c.y()
    n = node(f.x(), f.y())
    if not _is_line(p0, p1, p2, p3):        # on a straight line the new point is a corner
        n[IX], n[IY], n[OX], n[OY] = d.x(), d.y(), e.x(), e.y()
        n[SMOOTH] = 1
    nodes.insert(i + 1, n)                  # (the closing curve's i is the last node: appends)
    return i + 1


def _is_line(p0, p1, p2, p3):
    return (abs(p1.x() - p0.x()) < 1e-6 and abs(p1.y() - p0.y()) < 1e-6 and
            abs(p2.x() - p3.x()) < 1e-6 and abs(p2.y() - p3.y()) < 1e-6)


def nearest(sub, i, j, pt, samples=32):
    """(t, distance) of the point on curve i→j nearest pt."""
    p = seg_points(sub, i, j)
    best = (0.0, float("inf"))
    for k in range(samples + 1):
        t = k / samples
        q = bez(*p, t)
        dd = math.hypot(q.x() - pt.x(), q.y() - pt.y())
        if dd < best[1]:
            best = (t, dd)
    # refine around the best sample
    lo, hi = max(0.0, best[0] - 1 / samples), min(1.0, best[0] + 1 / samples)
    for _ in range(12):
        t1, t2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        q1, q2 = bez(*p, t1), bez(*p, t2)
        d1 = math.hypot(q1.x() - pt.x(), q1.y() - pt.y())
        d2 = math.hypot(q2.x() - pt.x(), q2.y() - pt.y())
        if d1 < d2:
            hi = t2
        else:
            lo = t1
    t = (lo + hi) / 2
    q = bez(*p, t)
    dd = math.hypot(q.x() - pt.x(), q.y() - pt.y())
    return (t, dd) if dd < best[1] else best


def reverse(sub):
    """Run a subpath the other way (so its first point becomes its last)."""
    out = []
    for n in reversed(sub["nodes"]):
        out.append([n[AX], n[AY], n[OX], n[OY], n[IX], n[IY], n[SMOOTH]])
    sub["nodes"] = out


def from_qpath(qp, name, fit=True, tolerance=1.0):
    """A path tracing a QPainterPath (such as a selection). Outlines made only of short straight lines
    (curves and pixel edges, flattened) get smooth curves fitted to them, within `tolerance` pixels."""
    path = new_path(name)
    cur = None
    k, count = 0, qp.elementCount()
    while k < count:
        e = qp.elementAt(k)
        if e.type == QPainterPath.MoveToElement:
            cur = {"nodes": [node(e.x, e.y)], "closed": False}
            path["subs"].append(cur)
            k += 1
        elif e.type == QPainterPath.LineToElement:
            cur["nodes"].append(node(e.x, e.y))
            k += 1
        elif e.type == QPainterPath.CurveToElement:
            c2, end = qp.elementAt(k + 1), qp.elementAt(k + 2)
            last = cur["nodes"][-1]
            last[OX], last[OY] = e.x, e.y
            n = node(end.x, end.y)
            n[IX], n[IY] = c2.x, c2.y
            cur["nodes"].append(n)
            k += 3
        else:
            k += 1
    for s in path["subs"]:
        nodes = s["nodes"]
        if len(nodes) >= 2 and abs(nodes[0][AX] - nodes[-1][AX]) < 1e-6 and abs(nodes[0][AY] - nodes[-1][AY]) < 1e-6:
            last = nodes.pop()
            nodes[0][IX], nodes[0][IY] = last[IX], last[IY]
            s["closed"] = True
        if fit and len(nodes) > 4 and not any(has_in(n) or has_out(n) for n in nodes):
            # a flattened outline (selections are kept as polygons): fit curves to it
            s["nodes"] = fit_polyline([(n[AX], n[AY]) for n in nodes], s["closed"], tolerance)
            nodes = s["nodes"]
            continue
        _drop_collinear(s)
        for n in nodes:
            if has_in(n) and has_out(n):
                a = anchor(n)
                d1, d2 = h_in(n) - a, h_out(n) - a
                cross = d1.x() * d2.y() - d1.y() * d2.x()
                if abs(cross) < 1e-3 * max(1.0, math.hypot(d1.x(), d1.y()) * math.hypot(d2.x(), d2.y())) and \
                        d1.x() * d2.x() + d1.y() * d2.y() < 0:
                    n[SMOOTH] = 1
    path["subs"] = [s for s in path["subs"] if len(s["nodes"]) >= 2]
    return path


def _drop_collinear(sub):
    """Remove corner points in the middle of a straight line."""
    nodes = sub["nodes"]
    changed = True
    while changed and len(nodes) > 3:
        changed = False
        k = len(nodes)
        rng = range(k) if sub["closed"] else range(1, k - 1)
        for i in rng:
            n = nodes[i]
            a, b = nodes[i - 1], nodes[(i + 1) % k]
            if has_in(n) or has_out(n) or has_out(a) or has_in(b):
                continue
            cross = (n[AX] - a[AX]) * (b[AY] - a[AY]) - (n[AY] - a[AY]) * (b[AX] - a[AX])
            if abs(cross) < 1e-6:
                del nodes[i]
                changed = True
                break


def to_json(paths):
    return [{"name": p["name"], "subs": [{"nodes": [[round(v, 4) for v in n[:6]] + [int(n[6])] for n in s["nodes"]],
                                          "closed": bool(s["closed"])} for s in p["subs"]]} for p in paths]


def from_json(data):
    out = []
    for p in data or []:
        subs = []
        for s in p.get("subs", []):
            nodes = [[float(v) for v in n[:6]] + [int(n[6]) if len(n) > 6 else 0] for n in s.get("nodes", [])
                     if len(n) >= 6]
            if nodes:
                subs.append({"nodes": nodes, "closed": bool(s.get("closed"))})
        out.append({"name": str(p.get("name", "Path")), "subs": subs})
    return out


# ---------------------------------------------------------------- fitting curves to outlines
def _dp(pts, tol):
    """Douglas-Peucker: indices of pts (an open polyline) to keep."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = pts[b] - pts[a]
        ln = math.hypot(*seg)
        rel = pts[a + 1:b] - pts[a]
        if ln < 1e-9:
            dist = np.hypot(rel[:, 0], rel[:, 1])
        else:
            dist = np.abs(rel[:, 0] * seg[1] - rel[:, 1] * seg[0]) / ln
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = a + 1 + k
            keep.add(m)
            stack += [(a, m), (m, b)]
    return sorted(keep)


def _unit(v):
    ln = math.hypot(v[0], v[1])
    return v / ln if ln > 1e-12 else np.array([1.0, 0.0])


def _tangent_from(pts, i, step, reach):
    """Direction from pts[i] towards the points `reach` pixels along (step = +1 forwards, -1 backwards)."""
    n = len(pts)
    j = i
    for _ in range(n - 1):
        j = j + step
        if j < 0 or j >= n:
            j -= step
            break
        if math.hypot(*(pts[j] - pts[i])) >= reach:
            break
    return _unit(pts[j] - pts[i])


def _walk_dir(pts, i, step, reach, closed):
    """Unit direction from pts[i] to the point `reach` pixels away along the outline (step +1 / -1)."""
    n = len(pts)
    j = i
    for _ in range(n - 1):
        nj = j + step
        if closed:
            nj %= n
        elif nj < 0 or nj >= n:
            break
        j = nj
        if math.hypot(*(pts[j] - pts[i])) >= reach:
            break
    return _unit(pts[j] - pts[i])


def _bez_pts(b, u):
    u = u[:, None]
    v = 1 - u
    return b[0] * v ** 3 + b[1] * 3 * v * v * u + b[2] * 3 * v * u * u + b[3] * u ** 3


def _generate(d, u, t1, t2):
    p0, p3 = d[0], d[-1]
    b1 = 3 * u * (1 - u) ** 2
    b2 = 3 * u * u * (1 - u)
    a0 = t1[None, :] * b1[:, None]
    a1 = t2[None, :] * b2[:, None]
    c00, c01, c11 = (a0 * a0).sum(), (a0 * a1).sum(), (a1 * a1).sum()
    tmp = d - _bez_pts(np.array([p0, p0, p3, p3]), u)
    x0, x1 = (a0 * tmp).sum(), (a1 * tmp).sum()
    det = c00 * c11 - c01 * c01
    seg = math.hypot(*(p3 - p0))
    al = ar = 0.0
    if abs(det) > 1e-12:
        al = (x0 * c11 - x1 * c01) / det
        ar = (c00 * x1 - c01 * x0) / det
    eps = 1e-6 * seg
    if al < eps or ar < eps:
        al = ar = seg / 3
    return np.array([p0, p0 + t1 * al, p3 + t2 * ar, p3])


def _reparam(d, u, b):
    q = _bez_pts(b, u)
    # first and second derivatives of the cubic
    uu = u[:, None]
    d1 = 3 * ((1 - uu) ** 2 * (b[1] - b[0]) + 2 * (1 - uu) * uu * (b[2] - b[1]) + uu ** 2 * (b[3] - b[2]))
    d2 = 6 * ((1 - uu) * (b[2] - 2 * b[1] + b[0]) + uu * (b[3] - 2 * b[2] + b[1]))
    num = ((q - d) * d1).sum(axis=1)
    den = (d1 * d1).sum(axis=1) + ((q - d) * d2).sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        step = np.where(np.abs(den) > 1e-12, num / den, 0.0)
    return np.clip(u - step, 0.0, 1.0)


def _max_error(d, u, b):
    q = _bez_pts(b, u)
    err = np.hypot(*(q - d).T)
    k = int(np.argmax(err))
    return err[k], k


def _fit(d, t1, t2, tol, out, depth=0):
    """Schneider's curve fitting: cubic curves through the points d (first and last exactly), leaving each
    end along the given unit tangents. Appends (bezier, smooth_join_after) to out."""
    n = len(d)
    p0, p3 = d[0], d[-1]
    seg = p3 - p0
    ln = math.hypot(*seg)
    if n <= 2 or ln < 1e-9 and n <= 3:
        out.append((np.array([p0, p0, p3, p3]), False))
        return
    if ln > 1e-9:
        rel = d - p0
        if np.max(np.abs(rel[:, 0] * seg[1] - rel[:, 1] * seg[0]) / ln) <= tol * 0.5:
            out.append((np.array([p0, p0, p3, p3]), False))       # straight enough: a line
            return
    steps = np.hypot(*np.diff(d, axis=0).T)
    u = np.concatenate([[0.0], np.cumsum(steps)])
    u = u / u[-1] if u[-1] > 0 else np.linspace(0, 1, n)
    b = _generate(d, u, t1, t2)
    err, k = _max_error(d, u, b)
    if err <= tol:
        out.append((b, False))
        return
    if err <= tol * 12:
        for _ in range(10):
            u = _reparam(d, u, b)
            b = _generate(d, u, t1, t2)
            err, k = _max_error(d, u, b)
            if err <= tol:
                out.append((b, False))
                return
    if depth > 40 or n < 4:
        out.append((b, False))
        return
    k = min(max(k, 1), n - 2)
    tc = _unit(d[k - 1] - d[k + 1])
    _fit(d[:k + 1], t1, tc, tol, out, depth + 1)
    b_last, _ = out[-1]
    out[-1] = (b_last, True)           # the curves on either side of the split meet smoothly
    _fit(d[k:], -tc, t2, tol, out, depth + 1)


def fit_polyline(points, closed, tol=1.0):
    """Anchor points with handles for a smooth path through `points` (corners kept as corners)."""
    pts = np.array(points, dtype=float)
    if len(pts) > 1:
        keep_rows = np.concatenate([[True], np.hypot(*np.diff(pts, axis=0).T) > 1e-9])
        pts = pts[keep_rows]
    if closed and len(pts) > 2 and math.hypot(*(pts[0] - pts[-1])) < 1e-9:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return [node(x, y) for x, y in pts]
    # where are the corners? (on a polyline simplified to within tol)
    if closed:
        far = int(np.argmax(np.hypot(*(pts - pts[0]).T)))
        a = _dp(pts[:far + 1], tol)
        b = _dp(np.vstack([pts[far:], pts[:1]]), tol)
        keep = sorted(set(a) | {far + i for i in b if far + i < n})
    else:
        keep = _dp(pts, tol)
    reach = max(4.0, 4 * tol)
    corners = []
    m = len(keep)
    for idx in range(m):
        k = keep[idx]
        if not closed and (idx == 0 or idx == m - 1):
            corners.append(k)
            continue
        # the outline's direction coming in and going out, judged over a few pixels (not pixel steps)
        v1 = -_walk_dir(pts, k, -1, reach, closed)
        v2 = _walk_dir(pts, k, 1, reach, closed)
        turn = math.degrees(math.acos(max(-1.0, min(1.0, float(v1 @ v2)))))
        # a sharp turn, or a real vertex of the outline between two long straight sides
        l1 = math.hypot(*(pts[k] - pts[k - 1])) if (k > 0 or closed) else 0
        l2 = math.hypot(*(pts[(k + 1) % n] - pts[k])) if (k < n - 1 or closed) else 0
        if turn > 55 or (turn > 15 and l1 >= 6 * tol and l2 >= 6 * tol):
            if corners and closed is not None and math.hypot(*(pts[corners[-1]] - pts[k])) < reach:
                continue                    # one corner per place
            corners.append(k)
    beziers = []
    if closed and not corners:
        # one smooth loop, starting anywhere
        loop = np.vstack([pts, pts[:1]])
        if len(loop) > 4:
            loop = np.vstack([loop[:1], (loop[1:-2] + loop[2:-1]) / 2, loop[-1:]])
        t = _unit(_tangent_from(loop, 0, 1, reach) - _tangent_from(np.vstack([pts[-1:], pts]), 1, -1, reach))
        _fit(loop, t, -t, tol, beziers)
        beziers[-1] = (beziers[-1][0], True)
    else:
        if closed:
            # start at a corner, go all the way round back to it
            c0 = corners[0]
            pts = np.vstack([pts[c0:], pts[:c0]])
            corners = sorted((c - c0) % n for c in corners)
            runs = list(zip(corners, corners[1:] + [n]))
            pts = np.vstack([pts, pts[:1]])
        else:
            runs = list(zip(corners, corners[1:]))
        for a, b in runs:
            d = pts[a:b + 1]
            if len(d) < 2:
                continue
            if len(d) > 3:
                # fit to the middles of the little edges: a pixel staircase's middles lie on the outline it
                # stands for (and a finely flattened curve's middles are on the curve anyway)
                d = np.vstack([d[:1], (d[1:-2] + d[2:-1]) / 2, d[-1:]])
            t1 = _tangent_from(d, 0, 1, reach)
            t2 = _tangent_from(d, len(d) - 1, -1, reach)
            _fit(d, t1, t2, tol, beziers)
    nodes = [node(*beziers[0][0][0])]
    for bz, smooth in beziers:
        nodes[-1][OX], nodes[-1][OY] = bz[1]
        nd = node(*bz[3])
        nd[IX], nd[IY] = bz[2]
        nd[SMOOTH] = 1 if smooth else 0
        nodes.append(nd)
    if closed:
        last = nodes.pop()
        nodes[0][IX], nodes[0][IY] = last[IX], last[IY]
        nodes[0][SMOOTH] = last[SMOOTH]
    for nd in nodes:
        if not (has_in(nd) and has_out(nd)):
            nd[SMOOTH] = 0
    return nodes
