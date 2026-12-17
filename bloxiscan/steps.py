"""Before and after pictures of every step of one scan, and the zip that holds them.

    from bloxiscan.steps import make_pictures, make_zip
    steps = make_pictures(work, out, video, stats)      # work/steps/*.jpg
    make_zip(zip_path, "mug", work, out, steps, data)

Everything is drawn from what the pipeline left on disk: the frames, COLMAP's database and
cameras, the outlines, the point cloud and the meshes. A step whose files are missing (a scan
that failed half way) or whose picture can't be drawn is left out, so this never fails a scan.
"""
import csv
import io
import json
import sqlite3
import traceback
import zipfile
from pathlib import Path

import cv2
import numpy as np
import open3d as o3d
import trimesh
from PIL import Image, ImageDraw, ImageFont

from .carve import visual_hull
from .colmap_io import read_model_text
from .geometry import orbit_center, orbit_up
from .score import Drawing

INK, MUTED = (25, 25, 25), (102, 102, 102)
BLUE, ORANGE, RED, GREY = (224, 125, 37), (48, 114, 244), (71, 70, 236), (190, 190, 190)   # BGR
GREEN = (148, 184, 0)
PANEL = 620          # side of one square panel, in pixels
GAP = 14


# ------------------------------------------------------------------ drawing
def text(img, at, s, size=24, color=INK):
    pil = Image.fromarray(img[:, :, ::-1])
    ImageDraw.Draw(pil).text(at, s, fill=tuple(color), font=ImageFont.load_default(size))
    return np.asarray(pil)[:, :, ::-1].copy()


def sheet(rows):
    """rows of (label, picture) -> one picture on white, each panel under its label."""
    band, out = 42, []
    for row in rows:
        h = max(p.shape[0] for _, p in row)
        cells = []
        for label, p in row:
            cell = np.full((h + band, p.shape[1], 3), 255, np.uint8)
            cell[band:band + p.shape[0]] = p
            cells += [text(cell, (2, 8), label), np.full((h + band, GAP, 3), 255, np.uint8)]
        out += [np.hstack(cells[:-1])]
    w = max(r.shape[1] for r in out)
    padded = []
    for r in out:
        padded += [np.pad(r, ((0, GAP), (0, w - r.shape[1]), (0, 0)), constant_values=255)]
    return np.vstack(padded)[:-GAP]


class Crop:
    """A square window on one camera's picture, scaled to `side` pixels; white outside the frame."""

    def __init__(self, box, side=PANEL):
        self.x, self.y, self.s = box
        self.side, self.z = side, side / box[2]

    @classmethod
    def around(cls, mask, margin=0.12, side=PANEL):
        ys, xs = np.nonzero(mask)
        s = max(np.ptp(ys), np.ptp(xs), 8) * (1 + 2 * margin)
        return cls(((xs.min() + xs.max()) / 2 - s / 2, (ys.min() + ys.max()) / 2 - s / 2, s), side)

    def closer(self, share):
        """The middle `share` of this window."""
        s = self.s * share
        return Crop((self.x + (self.s - s) / 2, self.y + (self.s - s) / 2, s), self.side)

    def picture(self, img, nearest=False):
        A = np.float32([[self.z, 0, -self.z * self.x], [0, self.z, -self.z * self.y]])
        how = cv2.INTER_NEAREST if nearest else (cv2.INTER_AREA if self.z < 1 else cv2.INTER_CUBIC)
        white = 0 if img.ndim == 2 else (255, 255, 255)
        return cv2.warpAffine(img, A, (self.side, self.side), flags=how, borderValue=white)

    def K(self, K):
        K = np.array(K, float)
        K[:2] *= self.z
        K[0, 2] -= self.z * self.x
        K[1, 2] -= self.z * self.y
        return K


def tint(photo, mask, color=GREEN, strength=0.55):
    out = photo.copy()
    out[mask] = ((1 - strength) * out[mask] + strength * np.array(color)).astype(np.uint8)
    edge, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    return cv2.drawContours(out, edge, -1, color, 2, cv2.LINE_AA)


# -------------------------------------------------------------- one scan's files
class Scan:
    """What the pipeline left on disk. Each part is read when a picture first needs it."""

    def __init__(self, work, out, video=None, stats=None):
        self.work, self.out, self.video, self.stats = Path(work), Path(out), video, stats or {}
        self._cams = None

    @property
    def model(self):
        if self._cams is None:
            cams, imgs = read_model_text(self.work / "dense/0/sparse_txt")
            self._cams = cams, sorted(imgs.values(), key=lambda i: i.name)
        return self._cams

    def photo(self, im):
        return cv2.imread(str(self.work / "dense/0/images" / im.name))

    def mask(self, im):
        for folder in ("masks", "masks_held"):
            p = self.work / folder / (Path(im.name).stem + ".png")
            if p.exists():
                cam = self.model[0][im.camera_id]
                m = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
                return cv2.resize(m, (cam.width, cam.height), interpolation=cv2.INTER_NEAREST) > 127
        return None

    def masked(self, n, folder=None):
        """n evenly spread cameras that have an outline (in `folder`, or in either)."""
        names = {p.stem for f in ([folder] if folder else ["masks", "masks_held"]) for p in (self.work / f).glob("*.png")}
        ims = [im for im in self.model[1] if Path(im.name).stem in names]
        if folder == "masks_held" and not ims:
            return self.masked(n)
        return [ims[i] for i in np.unique(np.linspace(0, len(ims) - 1, min(n, len(ims))).round().astype(int))]

    def mesh(self, name):
        m = trimesh.load(self.out / name, process=False)
        return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)

    def drawing(self, name):
        return Drawing(*self.mesh(name), self.stats["model_to_cameras"])

    def textured(self):
        g = trimesh.load(self.out / "model.glb", process=False, force="mesh")
        return Drawing(np.asarray(g.vertices), np.asarray(g.faces), self.stats["model_to_cameras"],
                       np.asarray(g.visual.uv), cv2.imread(str(self.out / "texture.png")))

    def cloud(self):
        """COLMAP's points with their colours (BGR)."""
        rows = []
        with open(self.work / "dense/0/sparse_txt/points3D.txt") as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    rows.append([float(v) for v in line.split()[1:7]])
        a = np.array(rows)
        return a[:, :3], a[:, 5:2:-1].astype(np.uint8)


# ------------------------------------------------------------------ the steps
def step_frames(s):
    with open(s.work / "scores.csv") as f:
        rows = [(int(r["frame"]), float(r["sharpness"]), r["kept"] == "1") for r in csv.DictReader(f)]
    kept = [r for r in rows if r[2]]
    dropped = [r for r in rows if not r[2]] or rows
    next_to = lambda r: min(kept, key=lambda k: abs(k[0] - r[0]))  # noqa: E731
    # the biggest difference between two frames filmed right after each other, so both show the same view
    gap = rows[1][0] - rows[0][0] if len(rows) > 1 else 1
    beside = [r for r in dropped if abs(next_to(r)[0] - r[0]) <= gap] or dropped
    worst = min(beside, key=lambda r: r[1] / next_to(r)[1])
    near = next_to(worst)
    good = cv2.imread(str(s.work / "images" / f"frame_{near[0]:06d}.jpg"))
    h, w = good.shape[:2]
    cap = cv2.VideoCapture(str(s.video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, worst[0])
    ok, bad = cap.read()
    cap.release()
    if not ok:
        raise ValueError("the dropped frame couldn't be read again")
    bad = cv2.resize(bad, (w, h), interpolation=cv2.INTER_AREA)
    side = 0.55 * min(h, w)
    c = Crop(((w - side) / 2, (h - side) / 2, side))
    # every sampled frame's sharpness, in the order it was filmed
    W, H = 2 * PANEL + GAP, 250
    chart = np.full((H, W, 3), 255, np.uint8)
    top, bw = np.percentile([r[1] for r in rows], 99.5), (W - 4) / len(rows)
    for i, (_, v, k) in enumerate(rows):
        x0, x1 = int(2 + i * bw), int(2 + (i + 1) * bw) - (1 if bw >= 3 else 0)
        cv2.rectangle(chart, (x0, int(H - 4 - (H - 10) * min(v / top, 1))), (max(x1 - 1, x0), H - 4), BLUE if k else GREY, -1)
    pic = sheet([[(f"Dropped: sharpness {worst[1]:.0f}", c.picture(bad)), (f"Kept: sharpness {near[1]:.0f}", c.picture(good))],
                 [("Sharpness of every sampled frame, start to end of the video. Blue = kept, grey = dropped", chart)]])
    return pic, (f"{len(rows)} frames were sampled from the video and {len(kept)} kept. Each frame is scored by the variance of "
                 "its Laplacian, which is high when edges are crisp. The sharper frame of each pair stays.")


PAIR = 2147483647          # COLMAP packs two image ids into one pair id


def features(s):
    db = sqlite3.connect(f"file:{s.work / 'database.db'}?mode=ro", uri=True)
    names = dict(db.execute("SELECT image_id, name FROM images"))

    def points(i):
        rows, cols, data = db.execute("SELECT rows, cols, data FROM keypoints WHERE image_id = ?", (i,)).fetchone()
        return np.frombuffer(data, np.float32).reshape(rows, cols)
    return db, names, points


def step_features(s):
    db, names, points = features(s)
    counts = dict(db.execute("SELECT image_id, rows FROM keypoints"))
    ids = sorted(names, key=names.get)
    i = ids[len(ids) // 3]
    img, k = cv2.imread(str(s.work / "images" / names[i])), points(i)
    after = img.copy()
    size = np.hypot(k[:, 2], k[:, 4]) if k.shape[1] >= 6 else np.full(len(k), 3.0)
    for (x, y), r in zip(k[:, :2], size):
        cv2.circle(after, (int(x), int(y)), int(np.clip(2.5 * r, 4, 60)), GREEN, 2, cv2.LINE_AA)
    z = 900 / img.shape[0]
    small = lambda p: cv2.resize(p, None, fx=z, fy=z, interpolation=cv2.INTER_AREA)  # noqa: E731
    return sheet([[("Frame", small(img)), (f"{len(k):,} SIFT features found", small(after))]]), (
        f"COLMAP looks for SIFT features: spots it can recognize again from another angle. A circle's size is the "
        f"feature's scale. The frames have {np.mean(list(counts.values())):,.0f} each on average.")


def step_matches(s):
    db, names, points = features(s)
    order = {n: i for i, n in enumerate(sorted(names.values()))}
    best = None
    for pair, good in db.execute("SELECT pair_id, rows FROM two_view_geometries WHERE rows > 0"):
        a, b = (pair - pair % PAIR) // PAIR, pair % PAIR
        gap = abs(order[names[a]] - order[names[b]])
        score = good * (1.0 if 5 <= gap <= 15 else 0.02)      # far enough apart to see the camera move
        if best is None or score > best[0]:
            best = (score, pair, a, b)
    _, pair, a, b = best
    get = lambda t: np.frombuffer(db.execute(f"SELECT data FROM {t} WHERE pair_id = ?", (pair,)).fetchone()[0],  # noqa: E731
                                  np.uint32).reshape(-1, 2)
    raw, good = get("matches"), get("two_view_geometries")
    keep = {tuple(m) for m in good.tolist()}
    bad = np.array([m for m in raw.tolist() if tuple(m) not in keep]).reshape(-1, 2).astype(int)
    pa, pb = points(a), points(b)
    A, B = (cv2.imread(str(s.work / "images" / names[i])) for i in (a, b))
    z = 700 / A.shape[0]
    A, B = (cv2.resize(p, None, fx=z, fy=z, interpolation=cv2.INTER_AREA) for p in (A, B))
    base = np.hstack([A, np.full((A.shape[0], 6, 3), 255, np.uint8), B])
    rng = np.random.default_rng(0)

    def lines(img, ms, color, most):
        over = img.copy()
        for i, j in (ms if len(ms) <= most else ms[rng.choice(len(ms), most, replace=False)]):
            p = (pa[i, :2] * z).astype(int)
            q = (pb[j, :2] * z).astype(int) + [A.shape[1] + 6, 0]
            cv2.line(over, tuple(map(int, p)), tuple(map(int, q)), color, 1, cv2.LINE_AA)
        return cv2.addWeighted(over, 0.8, img, 0.2, 0)
    share = len(good) / max(len(raw), 1)
    before = lines(lines(base, good, GREEN, int(250 * share)), bad, RED, int(250 * (1 - share)) + 1)
    total = db.execute("SELECT COUNT(*) FROM two_view_geometries WHERE rows > 0").fetchone()[0]
    return sheet([[(f"Matched by looks alone: {len(raw):,} (red = rejected)", before),
                   (f"After the geometry check: {len(good):,}", lines(base, good, GREEN, 250))]]), (
        f"Features are paired up by how they look, which gets some wrong. RANSAC then keeps the pairs that one camera "
        f"movement can explain: {len(good):,} of {len(raw):,} here. {total:,} pairs of frames were linked this way. "
        "A sample of the lines is drawn.")


def axes_of(up):
    """Rows: two level directions and up."""
    up = np.asarray(up, float) / np.linalg.norm(up)
    e = np.cross(up, [1.0, 0, 0]) if abs(up[0]) < 0.9 else np.cross(up, [0, 1.0, 0])
    e /= np.linalg.norm(e)
    return np.stack([e, np.cross(up, e), up])


def plot_cloud(P, colors, view, half, w, h, dot=2, extra=None):
    """Points seen straight on: view = (right, up) unit vectors, half = half the width shown."""
    img = np.full((h, w, 3), 255, np.uint8)
    z = w / (2 * half)

    def at(X):
        X = np.atleast_2d(X)
        return np.c_[w / 2 + z * (X @ view[0]), h / 2 - z * (X @ view[1])].astype(int)
    q = at(P)
    inside = (q[:, 0] >= 0) & (q[:, 0] < w) & (q[:, 1] >= 0) & (q[:, 1] < h)
    for (x, y), c in zip(q[inside], np.broadcast_to(colors, (len(P), 3))[inside].tolist()):
        cv2.circle(img, (int(x), int(y)), dot, c, -1, cv2.LINE_AA)
    if extra:
        extra(img, at, z)
    return img


def step_cameras(s):
    _, ims = s.model
    C = np.array([im.center for im in ims])
    D = np.array([im.R.T @ [0, 0, 1.0] for im in ims])
    mid, up = orbit_center(C, D), orbit_up(C, D)
    P, col = s.cloud()
    e1, e2, e3 = axes_of(up)
    reach = np.percentile(np.linalg.norm(C - mid, axis=1), 98) * 1.25
    near = np.linalg.norm(P - mid, axis=1) < 2 * reach
    P, col = P[near] - mid, col[near]

    def cameras(img, at, z):
        path = at(C - mid)
        cv2.polylines(img, [path.reshape(-1, 1, 2).astype(np.int32)], False, BLUE, 1, cv2.LINE_AA)
        for c, d in zip(at(C - mid), at(C - mid + D * 0.09 * reach)):
            cv2.line(img, tuple(map(int, c)), tuple(map(int, d)), BLUE, 2, cv2.LINE_AA)
            cv2.circle(img, tuple(map(int, c)), 5, BLUE, -1, cv2.LINE_AA)
    tilt = np.deg2rad(25)
    lift = np.cos(tilt) * e3 + np.sin(tilt) * e2
    frames = [cv2.imread(str(s.work / "images" / ims[i].name)) for i in np.linspace(0, len(ims) - 1, 9).astype(int)]
    t = (PANEL - 2 * 6) // 3
    tiles = [cv2.resize(f[(f.shape[0] - min(f.shape[:2])) // 2:][:min(f.shape[:2]), :min(f.shape[:2])], (t, t),
                        interpolation=cv2.INTER_AREA) for f in frames]
    grid = np.vstack([np.pad(np.hstack([np.pad(x, ((0, 0), (0, 6), (0, 0)), constant_values=255) for x in tiles[r:r + 3]]),
                             ((0, 6), (0, 0), (0, 0)), constant_values=255) for r in (0, 3, 6)])[:PANEL, :PANEL]
    return sheet([[("Before: separate frames", grid),
                   ("After: cameras (blue) and points, from above", plot_cloud(P, col, (e1, -e2), reach, PANEL, PANEL, 1, cameras)),
                   ("From the side", plot_cloud(P, col, (e1, lift), reach, PANEL, PANEL, 1, cameras))]]), (
        f"Structure from motion works out where the phone was for each of the {len(ims)} frames and, from the same matches, "
        f"where {len(s.cloud()[0]):,} points of the scene are. Blue is the path of the phone.")


def step_outlines(s):
    top, bottom = [], []
    for i, im in enumerate(s.masked(4)):
        m, p = s.mask(im), s.photo(im)
        c = Crop.around(m, 0.18, 400) if m.any() else Crop((0, 0, min(p.shape[:2])), 400)
        top.append((f"Frame {int(Path(im.name).stem.split('_')[-1])}" if i else "Before: the frames", c.picture(p)))
        bottom.append(("" if i else "After: the traced outlines", c.picture(tint(p, m))))
    n = sum(len(list((s.work / f).glob("*.png"))) for f in ("masks", "masks_held"))
    note = s.work / "mask_network.txt"
    network = "IS-Net" if note.exists() and "isnet" in note.read_text() else "BiRefNet"
    return sheet([top, bottom]), (f"A segmentation network ({network}) marks the object in {n} frames, shown in green. Everything "
                                  "after this step trusts these outlines: a hole or thin part they miss is gone for good.")


def step_table(s):
    P, col = s.cloud()
    st = s.stats
    n, d, band = np.array(st["plane"]["normal"]), st["plane"]["d"], st["plane"]["band"]
    mid, radius = np.array(st["orbit"]["center"]), st["orbit"]["radius"]
    h = P @ n + d
    near = np.linalg.norm(P - mid, axis=1) < radius
    P, col, h = P[near], col[near], h[near]
    table, obj = np.abs(h) <= band, h > band
    e1, e2, e3 = axes_of(n)
    base = mid - (mid @ n + d) * n
    tilt = np.deg2rad(12)
    side = (e1, np.cos(tilt) * e3 + np.sin(tilt) * e2)
    kind = np.full((len(P), 3), GREY)
    kind[table], kind[obj] = ORANGE, BLUE
    half = radius * 0.95
    off = base + 0.35 * half * n
    draw = lambda keep, c: plot_cloud((P - off)[keep], c[keep], side, half, PANEL, PANEL, 2)  # noqa: E731
    every = np.ones(len(P), bool)
    return sheet([[("Before: points around the object", draw(every, col)),
                   ("Table (orange), above it (blue)", draw(every, kind)),
                   ("After: table removed", draw(obj, col))]]), (
        f"RANSAC finds the flat surface that most points lie on ({st['plane']['inlier_fraction']:.0%} of them): the table. "
        f"Points on or below it are removed, which leaves {int(obj.sum()):,}. They show where the object stands, and the table "
        "shows which way is up; the shape itself comes from the outlines in the next step.")


def step_carving(s):
    st, (cams, _) = s.stats, s.model
    im = s.masked(3, "masks_held")[0]
    cam, c = cams[im.camera_id], Crop.around(s.mask(im), 0.12, 460)
    n, d = np.array(st["plane"]["normal"]), st["plane"]["d"]
    axis = np.array(st["cylinder"]["axis"] if "cylinder" in st else st["orbit"]["center"])
    r = st["orbit"]["radius"]
    row = []
    for k in (3, 6, 12):
        views = [(v.P(cams[v.camera_id]), s.mask(v)) for v in s.masked(k, "masks")]
        pts, nrm, _ = visual_hull(views, n, d, axis, r, 2 * r, res=96, coarse=48, min_seen=2)
        pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pts))
        pc.normals = o3d.utility.Vector3dVector(nrm)
        m, _ = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(pc, depth=7, n_threads=1)
        dr = Drawing(np.asarray(m.vertices), np.asarray(m.triangles), np.eye(4))
        row.append((f"{k} outlines", dr.plain(im, c.K(cam.K), c.side, c.side)))
    total = st["carve"]["views"]
    last = s.drawing("model_full.ply").plain(im, c.K(cam.K), c.side, c.side)
    g = st["carve"]["grid"]
    return sheet([[("The object", c.picture(s.photo(im))), *row, (f"After: all {total} outlines", last)]]), (
        f"Space carving starts from a solid block of voxels and cuts away every voxel that falls outside the outlines. More "
        f"outlines cut closer to the real shape. The full run used {total} outlines on a {g[0]} x {g[1]} x {g[2]} grid and kept "
        f"{st['carve']['voxels_kept']:,} voxels. Dents that no outline shows stay filled.")


def step_triangles(s):
    cams, _ = s.model
    im = s.masked(3, "masks_held")[0]
    cam, c = cams[im.camera_id], Crop.around(s.mask(im), 0.08)
    z = c.closer(0.36)
    full, low = s.drawing("model_full.ply"), s.drawing("model.ply")
    a, b = len(full.F), len(low.F)
    pic = lambda dr, w, e: dr.plain(im, w.K(cam.K), w.side, w.side, edges=e)  # noqa: E731
    return sheet([[(f"Before: {a:,} triangles", pic(full, c, False)), (f"After: {b:,} triangles", pic(low, c, False))],
                  [("Before, close up", pic(full, z, True)), ("After, close up", pic(low, z, True))]]), (
        f"Quadric edge collapse removes the triangles that change the shape least, from {a:,} down to {b:,}, so Roblox accepts "
        f"the model (its limit is 20,000). The mesh is {'closed, with no holes' if s.stats['watertight'] else 'not closed: it has holes'}.")


def step_texture(s):
    cams, _ = s.model
    im = s.masked(3, "masks_held")[0]
    cam, c = cams[im.camera_id], Crop.around(s.mask(im), 0.08)
    tex = s.textured()
    flat = cv2.resize(tex.texture, (PANEL, PANEL), interpolation=cv2.INTER_AREA)
    t = s.stats["texture"]
    return sheet([[("Before: shape only", tex.plain(im, c.K(cam.K), c.side, c.side)), ("The texture, laid out flat", flat),
                   ("After: textured", tex.textured(im, c.K(cam.K), c.side, c.side)[0])]]), (
        f"Every spot on the model takes its color from the frames that see it, mostly the ones looking straight at it. The "
        f"{t['views']} frames used cover {t['texels_seen']:.0%} of the surface; the rest, usually the bottom, copies its neighbours.")


def step_result(s):
    cams, _ = s.model
    tex, top, bottom = s.textured(), [], []
    for i, im in enumerate(s.masked(4, "masks_held")):
        cam, c = cams[im.camera_id], Crop.around(s.mask(im), 0.12, 460)
        top.append(("" if i else "Real frames, kept out of the model", c.picture(s.photo(im))))
        bottom.append(("" if i else "The model, from the same cameras", tex.textured(im, c.K(cam.K), c.side, c.side)[0]))
    sc = s.stats.get("score") or {}
    told = (f" Typically its outline overlaps the real one by {sc['iou']:.1%} and is {sc['outlineMm']:.1f} mm off."
            if sc else "")
    return sheet([top, bottom]), ("The finished model next to video frames that were held back from building it." + told)


STEPS = [("sharp_frames", "Sharp frames", step_frames), ("features", "Features", step_features),
         ("matches", "Matches", step_matches), ("cameras", "Camera positions", step_cameras),
         ("outlines", "Outlines", step_outlines), ("table_removed", "Table removed", step_table),
         ("carving", "Carving", step_carving), ("triangles", "Fewer triangles", step_triangles),
         ("texture", "Texture", step_texture), ("result", "Photo and model", step_result)]


def make_pictures(work, out, video=None, stats=None):
    """Draw every step that can be drawn into work/steps -> [{id, title, caption, file}]."""
    s = Scan(work, out, video, stats)
    folder = s.work / "steps"
    folder.mkdir(exist_ok=True)
    done = []
    for i, (sid, title, draw) in enumerate(STEPS, 1):
        try:
            pic, caption = draw(s)
        except Exception as e:  # noqa: BLE001 - a missing picture must never fail a scan
            print(f"no picture of {sid}: {type(e).__name__}: {e}", flush=True)
            if (s.out / "model.glb").exists():       # the scan finished, so this is a bug to look at
                traceback.print_exc()
            continue
        name = f"{i:02d}_{sid}.jpg"
        cv2.imwrite(str(folder / name), pic, [cv2.IMWRITE_JPEG_QUALITY, 88])
        done.append({"id": sid, "title": title, "caption": caption, "file": name})
    return done


def make_thumb(work, out, stats):
    """A small square picture for the results table: the model, or a frame when there is none."""
    s = Scan(work, out, None, stats)
    path = s.work / "steps/thumb.jpg"
    try:
        im = s.masked(3, "masks_held")[0]
        c = Crop.around(s.mask(im), 0.08, 240)
        pic = s.textured().textured(im, c.K(s.model[0][im.camera_id].K), 240, 240)[0]
    except Exception:  # noqa: BLE001
        frames = sorted((s.work / "images").glob("*.jpg"))
        if not frames:
            return None
        img = cv2.imread(str(frames[len(frames) // 3]))
        h, w = img.shape[:2]
        pic = Crop(((w - min(h, w)) / 2, (h - min(h, w)) / 2, min(h, w)), 240).picture(img)
    cv2.imwrite(str(path), pic, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return path.name


def make_zip(path, name, work, out, steps, data):
    """One folder per step: its picture, plus the files it produced. data: [(label, value)]."""
    work, out, root = Path(work), Path(out), f"{name}_dataResults"
    folder = {x["id"]: f"{root}/{x['file'][:-4]}" for x in steps}
    place = lambda sid: folder.get(sid, f"{root}/{[k for k, _, _ in STEPS].index(sid) + 1:02d}_{sid}")  # noqa: E731
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        def add(src, dst, squeeze=False):
            if Path(src).exists():
                z.write(src, dst, zipfile.ZIP_DEFLATED if squeeze else zipfile.ZIP_STORED)
        table = io.StringIO()
        csv.writer(table).writerows([("Measure", "Value"), *data])
        z.writestr(f"{root}/data.csv", table.getvalue(), zipfile.ZIP_DEFLATED)
        md = [f"# {name}", "", "| Measure | Value |", "|---|---|", *(f"| {a} | {b} |" for a, b in data), ""]
        for i, x in enumerate(steps, 1):
            rel = f"{folder[x['id']].split('/', 1)[1]}/{x['file']}"
            md += [f"## {i}. {x['title']}", "", x["caption"], "", f"![{x['title']}]({rel})", ""]
            add(work / "steps" / x["file"], f"{root}/{rel}")
        z.writestr(f"{root}/README.md", "\n".join(md), zipfile.ZIP_DEFLATED)
        add(work / "scores.csv", f"{place('sharp_frames')}/sharpness.csv", True)
        for p in sorted((work / "images").glob("*.jpg")):
            ok, jpg = cv2.imencode(".jpg", cv2.imread(str(p)), [cv2.IMWRITE_JPEG_QUALITY, 82])
            z.writestr(f"{place('sharp_frames')}/frames/{p.name}", jpg.tobytes())
        for f in ("masks", "masks_held"):
            for p in sorted((work / f).glob("*.png")):
                add(p, f"{place('outlines')}/masks/{p.name}")
        add(work / "points.ply", f"{place('cameras')}/points.ply", True)
        add(out / "model_full.ply", f"{place('carving')}/model_full.ply", True)
        add(out / "texture.png", f"{place('texture')}/texture.png")
        add(out / "model.glb", f"{place('result')}/{name}.glb", True)
        add(out / "stats.json", f"{root}/stats.json", True)
    return Path(path).stat().st_size


def load_stats(out):
    p = Path(out) / "stats.json"
    return json.loads(p.read_text()) if p.exists() else {}
