#!/usr/bin/env python3
"""Try different CV settings on a scan you already have, without filming or scanning again.

    .venv/bin/python experiments/settings_tests.py plush_toy --height 0.12

Needs work/<object>/ from a local run (points.ply, masks/, dense/0/images, dense/0/sparse_txt).
To get that folder for a new video, on the Mac (no AWS, doesn't count against the daily limit):

    COLMAP_GPU=0 MASK_MODEL=~/models/isnet-general-use.onnx .venv/bin/python \
      backend/worker/run_scan.py --local data/mug.mov --workdir work/mug \
      --options '{"name":"mug","scale":{"mode":"height","heightM":0.10},"triangleBudget":20000,"textureSize":1024}'

How each setting is scored: every 8th outline is held back and never used for carving. The
finished mesh is drawn from those cameras and compared with the held-back outlines.

    iou          overlap of the two outlines, 1 = identical
    outline_mm   mismatched area / outline length, in mm on the object: how far off the edge is
    chamfer_mm   (triangle tests) mean gap to the same mesh before simplifying
    psnr_db      (texture tests) drawn model vs the real held-back frame, inside the object

The outlines come from the masking network, so a score can't show an error that the masks share.
COLMAP did use the held-back frames to place the cameras; the carving and the texture did not.

One setting changes at a time; the rest stay at what the site uses (DEFAULTS).
Writes results/settings_tests.csv (replacing this object's old rows) and, for the texture,
results/figures/<object>_photo_vs_model.jpg.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import open3d as o3d
import trimesh

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from bloxiscan import metrics, score  # noqa: E402
from bloxiscan.colmap_io import read_model_text  # noqa: E402
from bloxiscan.meshops import is_watertight  # noqa: E402
from bloxiscan.qem import simplify  # noqa: E402

DEFAULTS = {"res": 160, "keep": 0.9, "target": 20000, "texture": 1024}
VIEWS = [10, 15, 30, 60, 0]               # 0 = every outline that isn't held back; make_mesh.py needs 10
RES = [40, 80, 160, 240]
KEEP = [0.7, 0.8, 0.9, 0.95, 1.0]
TRIANGLES = [500, 1000, 2000, 5000, 10000, 20000]
FIELDS = ["object", "test", "setting", "is_default", "views", "voxel_mm", "triangles", "watertight",
          "iou", "outline_mm", "chamfer_mm", "psnr_db", "width_mm", "depth_mm", "seconds", "note"]


class Object:
    def __init__(self, name, height, scratch):
        self.name, self.height, self.scratch = name, height, scratch
        self.work = REPO / "work" / name
        self.cams, self.imgs = read_model_text(self.work / "dense/0/sparse_txt")
        have = {p.stem for p in (self.work / "masks").glob("*.png")}
        views = sorted((im for im in self.imgs.values() if Path(im.name).stem in have), key=lambda im: im.name)
        held = set(score.hold_back([im.name for im in views]))
        self.held = [im for im in views if im.name in held]
        self.train = [im for im in views if im.name not in held]

    def mask(self, im):
        cam = self.cams[im.camera_id]
        m = cv2.imread(str(self.work / "masks" / (Path(im.name).stem + ".png")), cv2.IMREAD_GRAYSCALE)
        return cv2.resize(m, (cam.width, cam.height), interpolation=cv2.INTER_NEAREST) > 127

    def build(self, tag, views=0, res=None, keep=None, carve=True, texture=None):
        """make_mesh.py with one setting changed -> (folder, stats, seconds)."""
        out = self.scratch / tag
        args = [sys.executable, str(REPO / "scripts/make_mesh.py"), str(self.work / "points.ply"),
                "--out", str(out), "--depth", "8", "--cameras", str(self.work / "dense/0/sparse_txt"),
                "--real-height", str(self.height), "--target", str(DEFAULTS["target"])]
        if carve:
            chosen = self.train
            if views and views < len(chosen):
                chosen = [chosen[i] for i in np.linspace(0, len(chosen) - 1, views).round().astype(int)]
            folder = self.scratch / f"{tag}_masks"
            folder.mkdir()
            for im in chosen:
                os.symlink(self.work / "masks" / (Path(im.name).stem + ".png"), folder / (Path(im.name).stem + ".png"))
            args += ["--masks", str(folder), "--carve-res", str(res or DEFAULTS["res"]),
                     "--carve-keep", str(keep or DEFAULTS["keep"])]
        if texture:
            args += ["--texture", str(self.work / "dense/0/images"), "--texture-size", str(texture)]
        t0 = time.time()
        r = subprocess.run(args, capture_output=True, text=True)
        secs = time.time() - t0
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1])
        return out, json.loads((out / "stats.json").read_text()), secs

    def outline_scores(self, V, F, M):
        """Mean IoU and edge error (mm) of the mesh against the held-back outlines."""
        views = [(im, self.cams[im.camera_id], self.mask(im)) for im in self.held]
        return score.outline_scores(V, F, M, views, np.mean)


def footprint_mm(V):
    return [1000 * side for side in score.footprint(V)]


def psnr_heldout(obj, folder, M, picture=None):
    """Mean PSNR over the held-back frames, where both the model and the outline are."""
    g = trimesh.load(folder / "model.glb", process=False, force="mesh")
    model = score.Drawing(np.asarray(g.vertices), np.asarray(g.faces), M, np.asarray(g.visual.uv),
                          cv2.imread(str(folder / "texture.png")))
    vals, shots = [], []
    for im in obj.held:
        cam = obj.cams[im.camera_id]
        photo = cv2.imread(str(obj.work / "dense/0/images" / im.name))
        pic, on = model.textured(im, cam.K, cam.width, cam.height)
        vals.append(score.psnr(photo, pic, on & obj.mask(im)))
        shots.append((im, photo, pic))
    if picture:
        rows = []
        for im, photo, pic in (shots[i] for i in (0, len(shots) // 3, 2 * len(shots) // 3)):
            ys, xs = np.nonzero(obj.mask(im))
            half = int(0.58 * max(np.ptp(ys), np.ptp(xs)))          # a square around the object, white past the frame
            cy, cx = (ys.min() + ys.max()) // 2 + half, (xs.min() + xs.max()) // 2 + half
            cut = np.s_[cy - half:cy + half, cx - half:cx + half]
            rows.append(np.hstack([cv2.resize(
                cv2.copyMakeBorder(p, half, half, half, half, cv2.BORDER_CONSTANT, value=(255, 255, 255))[cut],
                (520, 520), interpolation=cv2.INTER_AREA) for p in (photo, pic)]))
        cv2.imwrite(str(picture), np.hstack([np.vstack([r[:, :520], r[:, 520:]]) for r in rows]),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])
    return float(np.mean(vals))


def run(obj, only):
    rows = []

    def add(test, setting, default, **kw):
        row = {"object": obj.name, "test": test, "setting": setting, "is_default": default, **kw}
        rows.append(row)
        shown = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k != "object"}
        print(shown, flush=True)

    def shape(test, setting, default, tag, note="", record=True, **kw):
        try:
            out, st, secs = obj.build(tag, **kw)
        except RuntimeError as e:
            add(test, setting, default, note=f"failed: {e}"[:200])
            return None
        if not record:
            return out, st
        m = trimesh.load(out / "model.ply", process=False)
        V, F = np.asarray(m.vertices), np.asarray(m.faces)
        iou, edge = obj.outline_scores(V, F, st["model_to_cameras"])
        w, d = footprint_mm(V)
        carve = st.get("carve") or {}
        add(test, setting, default, views=carve.get("views", ""), triangles=st["triangles"],
            voxel_mm=round(carve["voxel"] * st["scale"] * 1000, 3) if carve else "",
            watertight=st["watertight"], iou=iou, outline_mm=edge, width_mm=w, depth_mm=d, seconds=secs, note=note)
        return out, st

    base = None
    if "method" in only or "triangles" in only:
        base = shape("method", "carve from outlines", True, "base", record="method" in only)
    if "method" in only:
        shape("method", "sparse points + Poisson", False, "sparse", carve=False)
    if "views" in only:
        for n in VIEWS:
            shape("outlines used", n or len(obj.train), n == 0, f"views{n}", views=n)
    if "res" in only:
        for r in RES:
            shape("voxels along longest side", r, r == DEFAULTS["res"], f"res{r}", res=r)
    if "keep" in only:
        for k in KEEP:
            shape("agreement needed to keep a voxel", k, k == DEFAULTS["keep"], f"keep{k}", keep=k)
    if "triangles" in only and base:
        out, st = base
        full = trimesh.load(out / "model_full.ply", process=False)
        V, F = np.asarray(full.vertices, float), np.asarray(full.faces, np.int64)
        truth = metrics.sample_surface(V, F, 200_000, rng=1)
        noise = metrics.chamfer(metrics.sample_surface(V, F, 200_000, rng=0), truth)["chamfer"] * 1000
        iou, edge = obj.outline_scores(V, F, st["model_to_cameras"])
        add("triangle limit", len(F), False, triangles=len(F), watertight=is_watertight(F), iou=iou,
            outline_mm=edge, chamfer_mm=noise, note="before simplifying; its chamfer is sampling noise")
        for n in sorted(TRIANGLES, reverse=True):
            for who in ("ours", "open3d"):
                t0 = time.time()
                if who == "ours":
                    V2, F2, _ = simplify(V, F, n)
                else:
                    m = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(V), o3d.utility.Vector3iVector(F))
                    m = m.simplify_quadric_decimation(target_number_of_triangles=n)
                    V2, F2 = np.asarray(m.vertices), np.asarray(m.triangles)
                secs = time.time() - t0
                iou, edge = obj.outline_scores(V2, F2, st["model_to_cameras"])
                c = metrics.chamfer(metrics.sample_surface(V2, F2, 200_000, rng=0), truth)["chamfer"] * 1000
                add("triangle limit" if who == "ours" else "triangle limit (Open3D)", n,
                    who == "ours" and n == DEFAULTS["target"], triangles=len(F2), watertight=is_watertight(F2),
                    iou=iou, outline_mm=edge, chamfer_mm=c, seconds=secs)
    if "texture" in only:
        for size in (1024, 512):
            try:
                out, st, secs = obj.build(f"tex{size}", texture=size)
            except RuntimeError as e:
                add("texture size", size, size == DEFAULTS["texture"], note=f"failed: {e}"[:200])
                continue
            pic = REPO / "results/figures" / f"{obj.name}_photo_vs_model.jpg" if size == 1024 else None
            add("texture size", size, size == DEFAULTS["texture"], triangles=st["triangles"],
                watertight=st["watertight"], psnr_db=psnr_heldout(obj, out, st["model_to_cameras"], pic),
                seconds=secs, note=f"{st['texture']['texels_seen']:.1%} of the surface seen")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("object", help="folder name in work/")
    ap.add_argument("--height", type=float, required=True, help="real height in metres")
    ap.add_argument("--only", nargs="+", default=["method", "views", "res", "keep", "triangles", "texture"],
                    choices=["method", "views", "res", "keep", "triangles", "texture"])
    a = ap.parse_args()
    (REPO / "results/figures").mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="settings_"))
    try:
        obj = Object(a.object, a.height, scratch)
        print(f"{a.object}: {len(obj.train)} outlines to carve with, {len(obj.held)} held back", flush=True)
        rows = run(obj, a.only)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    path = REPO / "results/settings_tests.csv"
    old = []
    if path.exists():
        with open(path, newline="") as f:
            tests = {r["test"] for r in rows}
            old = [r for r in csv.DictReader(f) if not (r["object"] == a.object and r["test"] in tests)]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(old)
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
