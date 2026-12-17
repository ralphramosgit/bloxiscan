"""One scan on the GPU box: the uploaded video in S3 -> a GLB in S3.

AWS Batch runs this in the worker image (backend/Dockerfile) with JOB_ID set.
It runs the same steps as the laptop (notes: PER-OBJECT-SCAN-AND-UPLOAD.md), with
scripts/make_masks.py in place of make_masks.swift, and reports each of the
frontend's eight stages (web/src/lib/stages.ts) to the DynamoDB job item that
the API serves at GET /scans/:id.

Every scan also leaves a record (bloxiscan/steps.py): a before and after picture of each
computer vision step, and <name>_dataResults.zip with the pictures, the frames, the outlines,
the model and the numbers. A scan that fails leaves the pictures of the steps it got through.

Environment (set by the Batch job definition and the API's submit_job):
    JOB_ID       the scan's id (DynamoDB key, S3 prefix)
    TABLE        DynamoDB table
    BUCKET       S3 bucket: uploads/<id>/video.*  ->  results/<id>/<name>.glb, the zip and steps/
    MASK_MODEL   the network that traces the object, birefnet-general-lite.onnx
    MASK_MODEL_FALLBACK   used if that one can't run, isnet-general-use.onnx (optional)
    CARVE_KEEP   keep a voxel if it's inside this share of the outlines that see it, default 0.875
    COLMAP_GPU   1 on the GPU box, 0 to run COLMAP on the CPU

Local run, no AWS (prints the job record instead of writing it):
    python backend/worker/run_scan.py --local data/plush_toy.mov \
        --options '{"name":"plush_toy","scale":{"mode":"height","heightM":0.12},
                    "triangleBudget":20000,"textureSize":1024}' --workdir /tmp/scan
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = sys.executable
sys.path.insert(0, str(REPO))
STAGE_IDS = ["frames", "cameras", "masks", "isolate", "mesh", "simplify", "texture", "export"]


class Cancelled(Exception):
    pass


class ScanFailed(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


# --------------------------------------------------------------------- record
class Record:
    """The job item: status, the eight stages, then the result or the error.

    Writes go to DynamoDB at most every few seconds, and at once when a stage
    starts, ends or fails. Every write fails if the user cancelled the scan,
    which stops the worker.
    """

    def __init__(self, job_id, table=None):
        self.job_id = job_id
        self.table = table
        self.stages = [{"id": s, "state": "waiting"} for s in STAGE_IDS]
        self.started = {}
        self.last_write = 0.0
        self.current = None

    def _stage(self, sid):
        return next(s for s in self.stages if s["id"] == sid)

    def _write(self, force=False, **extra):
        now = time.time()
        if not force and now - self.last_write < 3:
            return
        self.last_write = now
        for s in self.stages:
            if s["state"] == "running":
                s["seconds"] = round(now - self.started[s["id"]], 1)
        if self.table is None:
            if force:
                print("[record]", json.dumps({"stages": self.stages, **extra})[:600], flush=True)
            return
        from botocore.exceptions import ClientError
        names = {"#s": "status", "#st": "stages", "#u": "updatedAt"}
        values = {":st": json.dumps(self.stages), ":u": int(now), ":c": "cancelled"}
        sets = ["#st = :st", "#u = :u"]
        for i, (k, v) in enumerate(extra.items()):
            names[f"#x{i}"] = k
            values[f":x{i}"] = v
            sets.append(f"#x{i} = :x{i}")
        try:
            self.table.update_item(
                Key={"jobId": self.job_id},
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression="#s <> :c",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Cancelled() from None
            raise

    def status(self, status):
        self._write(force=True, status=status)

    def start(self, sid):
        self.current = sid
        self.started[sid] = time.time()
        s = self._stage(sid)
        s.update(state="running", progress=0.0)
        s.pop("detail", None)
        print(f"== {sid}", flush=True)
        self._write(force=True)

    def progress(self, sid, p):
        s = self._stage(sid)
        if s["state"] == "running":
            s["progress"] = round(min(max(p, 0.0), 0.99), 3)
            self._write()

    def done(self, sid, detail=None):
        s = self._stage(sid)
        if s["state"] != "running":
            self.start(sid)
        s.update(state="done", seconds=round(time.time() - self.started[sid], 1))
        s.pop("progress", None)
        if detail:
            s["detail"] = detail
        print(f"   {sid}: {detail or 'done'}", flush=True)
        self._write(force=True)

    def finish(self, result, record=None):
        extra = {"record": json.dumps(record)} if record else {}
        self._write(force=True, status="done", result=json.dumps(result), **extra)

    def keep(self, record):
        """The pictures of a failed scan, stored after its error is already on screen."""
        if record:
            self._write(force=True, record=json.dumps(record))

    def fail(self, message):
        sid = self.current
        if sid:
            s = self._stage(sid)
            if s["state"] == "running":
                s.update(state="failed", seconds=round(time.time() - self.started[sid], 1))
                s.pop("progress", None)
        err = {"message": message, **({"stage": sid} if sid else {})}
        print(f"FAILED at {sid}: {message}", flush=True)
        self._write(force=True, status="failed", error=json.dumps(err))


# ------------------------------------------------------------------ processes
def run(cmd, on_line=None, cwd=None, env=None):
    """Run a command, stream its output to the log, return (code, last lines)."""
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, cwd=cwd, env={**os.environ, "PYTHONUNBUFFERED": "1", **(env or {})})
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        print(line, flush=True)
        tail = (tail + [line])[-40:]
        if on_line:
            on_line(line)
    return proc.wait(), tail


def last_message(tail):
    """The error line a script ended with (sys.exit text, or an exception's last line)."""
    for line in reversed(tail):
        line = line.strip()
        if line and not line.startswith(("$", "  File", "Traceback")):
            return line
    return "no output"


def num(s):
    return int(s.replace(",", ""))


# --------------------------------------------------------------------- stages
def stage_frames(rec, video, work):
    rec.start("frames")
    images = work / "images"
    code, tail = run([PY, REPO / "scripts/extract_frames.py", video, images, "--fps", "3",
                      "--max-frames", os.environ.get("MAX_FRAMES", "200")])
    m = next((re.search(r"(\d+) video frames, (\d+) sampled, (\d+) kept", t) for t in reversed(tail)
              if re.search(r"video frames", t)), None)
    if code != 0 or not m:
        raise ScanFailed("The video couldn't be read. Upload an MP4 or MOV straight from the phone's camera.")
    video_n, sampled, kept = map(int, m.groups())
    if kept < 20:
        raise ScanFailed(f"Only {kept} sharp frames came out of the video. Film a slower circle of "
                         "60 to 90 seconds with the whole object in view, then upload the new video.")
    rec.done("frames", f"{kept} of {sampled} sampled frames kept")
    return {"video": video_n, "sampled": sampled, "kept": kept}


def analyze(model_dir):
    code, tail = run(["colmap", "model_analyzer", "--path", model_dir])
    text = "\n".join(tail)
    get = lambda pat, f=float: f(m.group(1)) if (m := re.search(pat, text)) else None  # noqa: E731
    return {"registered": get(r"Registered images:\s*(\d+)", int) or 0,
            "points": get(r"Points:\s*(\d+)", int) or 0,
            "error": get(r"Mean reprojection error:\s*([\d.]+)") or 0.0}


def frame_pairs(names):
    """Which frames to match: each with its neighbours in time, plus the links that close the loop.

    The camera circles the object, so late frames see the same side as early ones. Without
    matches between them the circle doesn't close and the cameras drift apart. Every 5th frame
    is therefore matched with every other 5th frame, whichever lap each was filmed on.
    (More neighbours than this cost time and didn't make the test scans any more accurate.)
    """
    n = len(names)
    pairs = {(i, i + d) for d in (*range(1, 9), 11, 15) for i in range(n - d)}
    sparse = range(0, n, 5)
    pairs |= {(i, j) for i in sparse for j in sparse if i < j}
    return [(names[i], names[j]) for i, j in sorted(pairs)]


def best_model(folder):
    """The reconstruction with the most frames placed, of those in folder/0, folder/1, ..."""
    best, info = None, {"registered": 0, "points": 0, "error": 0.0}
    for p in sorted(folder.glob("[0-9]*")):
        if p.is_dir() and (i := analyze(p))["registered"] > info["registered"]:
            best, info = p, i
    return best, info


def stage_cameras(rec, work, frames, start_masks):
    """COLMAP: features and matches on the GPU, then every camera solved at once.

    This used to be `colmap automatic_reconstructor --quality high`, which took 21 of the 30
    minutes of a 196-frame scan. That preset estimates affine feature shapes, which COLMAP can
    only do on the CPU, and adds cameras one by one with a bundle adjustment after each. Plain
    SIFT runs on the GPU, and the global mapper places all the cameras together. The one-by-one
    mapper is still here for a video the global one can't place.
    """
    rec.start("cameras")
    kept = frames["kept"]
    gpu = os.environ.get("COLMAP_GPU", "1")
    images, db = work / "images", work / "database.db"

    def progress(pattern, lo, hi):
        def on_line(line):
            if m := re.search(pattern, line):
                rec.progress("cameras", lo + (hi - lo) * int(m.group(1)) / int(m.group(2)))
        return on_line

    # one phone filmed every frame, so they share one lens model
    code, tail = run(["colmap", "feature_extractor", "--database_path", db, "--image_path", images,
                      "--ImageReader.single_camera", "1", "--FeatureExtraction.use_gpu", gpu,
                      "--SiftExtraction.max_num_features", os.environ.get("SIFT_FEATURES", "4096")],
                     progress(r"Processed file \[(\d+)/(\d+)\]", 0.0, 0.2))
    if code != 0:
        raise ScanFailed(f"COLMAP failed while finding features: {last_message(tail)}")

    pairs = work / "pairs.txt"
    pairs.write_text("".join(f"{a} {b}\n" for a, b in frame_pairs(sorted(p.name for p in images.iterdir()))))
    code, tail = run(["colmap", "matches_importer", "--database_path", db, "--match_list_path", pairs,
                      "--match_type", "pairs", "--FeatureMatching.use_gpu", gpu,
                      # what COLMAP itself sets for the global mapper: fewer, stricter matches
                      "--TwoViewGeometry.max_error", "1", "--TwoViewGeometry.min_num_inliers", "30",
                      "--TwoViewGeometry.min_inlier_ratio", "0.25"],
                     progress(r"block \[(\d+)/(\d+)", 0.2, 0.4))
    if code != 0:
        raise ScanFailed(f"COLMAP failed while matching frames: {last_message(tail)}")

    start_masks()          # the GPU is free from here on
    need = max(20, kept // 2)
    steps = {"rotation averaging": 0.42, "global positioning": 0.45, "iterative bundle adjustment": 0.55,
             "iterative retriangulation": 0.8}

    def on_global(line):
        for name, p in steps.items():
            if f"Running {name}" in line:
                rec.progress("cameras", p)

    sparse = work / "sparse"
    sparse.mkdir(exist_ok=True)
    # 5,000 well-spread tracks fix the cameras as well as all 60,000 do (within 0.06 degrees on
    # the Hydro Flask) in a quarter of the time; the other points are triangulated afterwards
    run(["colmap", "global_mapper", "--database_path", db, "--image_path", images,
         "--output_path", sparse, "--GlobalMapper.keep_max_num_tracks", "5000",
         "--GlobalMapper.ba_num_iterations", "1", "--GlobalMapper.ba_ceres_max_num_iterations", "50"], on_global)
    best, info = best_model(sparse)
    if info["registered"] < max(need, int(0.8 * kept)):
        print(f"The global mapper placed {info['registered']} of {kept} frames; "
              "trying the one-by-one mapper", flush=True)

        def on_mapper(line):
            if m := re.search(r"Registering image #\d+ \((?:num_reg_frames=)?(\d+)\)", line):
                rec.progress("cameras", 0.5 + 0.45 * int(m.group(1)) / kept)

        slow = work / "sparse_incremental"
        slow.mkdir(exist_ok=True)
        run(["colmap", "mapper", "--database_path", db, "--image_path", images,
             "--output_path", slow], on_mapper)
        other, other_info = best_model(slow)
        if other_info["registered"] > info["registered"]:
            best, info = other, other_info
    if best is None:
        raise ScanFailed("COLMAP couldn't place the cameras. Film a slower circle with the whole "
                         "object in view, then upload the new video.")
    if info["registered"] < need:
        raise ScanFailed(f"COLMAP placed {info['registered']} of {kept} frames, too few to build a "
                         "shape. Film a slower circle with the whole object in view, then upload "
                         "the new video.")

    dense = work / "dense/0"
    (dense / "sparse_txt").mkdir(parents=True, exist_ok=True)
    (work / "sparse_txt").mkdir(exist_ok=True)
    code, tail = run(["colmap", "image_undistorter", "--image_path", images,
                      "--input_path", best, "--output_path", dense])
    if code != 0:
        raise ScanFailed(f"COLMAP failed while preparing the frames: {last_message(tail)}")
    with ThreadPoolExecutor(3) as pool:
        for code, tail in pool.map(run, [
                ["colmap", "model_converter", "--input_path", src, "--output_path", dst, "--output_type", kind]
                for src, dst, kind in ((best, work / "sparse_txt", "TXT"),
                                       (dense / "sparse", dense / "sparse_txt", "TXT"),
                                       (dense / "sparse", work / "points.ply", "PLY"))]):
            if code != 0:
                raise ScanFailed(f"COLMAP failed while preparing the frames: {last_message(tail)}")
    rec.done("cameras", f"{info['registered']} of {kept} frames placed, {info['points']:,} points")
    return {"registered": info["registered"], "total": kept, "points": info["points"],
            "reprojectionErrorPx": round(info["error"], 3)}


def shape_frames(names, most=100):
    """The frames that give the shape and the colours: evenly spread, about `most` of a long scan.

    The cameras need every frame to come out accurate, but their outlines repeat each other: on
    the Hydro Flask, carving with 98 of 196 gives the same shape in half the time.
    """
    return names[::max(1, round(len(names) / most))]


class MasksAhead:
    """make_masks.py on the original frames, run while COLMAP solves the cameras.

    The network needs the GPU and the solver only the CPU, so they overlap almost for free.
    (Finding and matching features needs the GPU too: overlapping with that slows both.)
    Carving needs masks that match the undistorted frames; stage_masks bends them into place
    once the cameras (and so the lens) are known.
    """

    def __init__(self, work):
        self.raw = work / "masks_raw"
        self.fraction = 0.0
        self.result = None
        models = [os.environ.get("MASK_MODEL", str(REPO / "models/birefnet-general-lite.onnx")),
                  os.environ.get("MASK_MODEL_FALLBACK")]
        chosen = work / "images_shape"
        chosen.mkdir()
        for name in shape_frames(sorted(p.name for p in (work / "images").iterdir())):
            os.link(work / "images" / name, chosen / name)
        self.count = len(list(chosen.iterdir()))
        cmds = {m: [PY, REPO / "scripts/make_masks.py", chosen, self.raw, "--model", m,
                    "--workers", str(max(2, (os.cpu_count() or 4) // 2))] for m in models if m}
        if len(cmds) > 1 and os.environ.get("COLMAP_GPU", "1") != "0":
            cmds[models[0]] += ["--require-gpu"]
        self.note = work / "mask_network.txt"          # which one traced them, for the pictures
        self.thread = threading.Thread(target=self._run, args=(cmds,), daemon=True)
        self.thread.start()

    def _run(self, cmds):
        def on_line(line):
            if m := re.match(r"\s*(\d+)/(\d+)$", line):
                self.fraction = int(m.group(1)) / int(m.group(2))
        for model, cmd in cmds.items():
            try:
                self.result = run(cmd, on_line)
            except OSError as e:
                self.result = (1, [str(e)])
            if self.result[0] == 0:
                self.note.write_text(Path(model).stem)
                return
            print(f"{Path(model).name} didn't work: {last_message(self.result[1])}", flush=True)


def stage_masks(rec, work, ahead):
    rec.start("masks")
    while ahead.thread.is_alive():
        rec.progress("masks", ahead.fraction)
        ahead.thread.join(0.5)
    code, tail = ahead.result
    if code != 0 or not any("Wrote" in t for t in tail):
        raise ScanFailed(f"Tracing the object's outline failed: {last_message(tail)}")
    code, tail = run([PY, REPO / "scripts/undistort_masks.py", ahead.raw, work / "masks",
                      "--raw", work / "sparse_txt", "--undistorted", work / "dense/0/sparse_txt"])
    m = next((re.search(r"Wrote (\d+) masks", t) for t in reversed(tail) if "Wrote" in t), None)
    if code != 0 or not m:
        raise ScanFailed(f"Tracing the object's outline failed: {last_message(tail)}")
    written = int(m.group(1))
    if written < max(10, ahead.count // 2):
        raise ScanFailed(f"The object was found in only {written} of {ahead.count} frames. Film it "
                         "on a plain table with nothing else around it, then upload the new video.")
    rec.done("masks", f"{written} outlines traced")
    return written


# make_mesh.py's own messages, reworded for someone who doesn't read the code
FRIENDLY = [
    ("No table plane", "Couldn't find the table under the object. Film with more of the table in "
     "view around it, then upload the new video."),
    ("masks in", "The outlines didn't match the camera positions. Upload the video again."),
    ("Need the marker", "Couldn't find the printed marker in at least 3 frames. Keep the whole marker "
     "in view while filming, or enter the object's height instead."),
]


def stage_mesh(rec, work, out, options):
    scale = options["scale"]
    args = [PY, "-u", REPO / "scripts/make_mesh.py", work / "points.ply", "--out", out,
            "--depth", "8", "--cameras", work / "dense/0/sparse_txt", "--masks", work / "masks",
            "--carve-keep", os.environ.get("CARVE_KEEP", "0.875"),   # results/masking_networks.md
            "--texture", work / "dense/0/images",
            "--target", str(options["triangleBudget"]), "--texture-size", str(options["textureSize"])]

    rec.start("isolate")
    hold_back_outlines(work)
    if scale["mode"] == "marker":
        code, tail = run([PY, REPO / "scripts/aruco_scale.py", "--model", work / "dense/0/sparse_txt",
                          "--images", work / "dense/0/images", "--length", str(scale["markerSideM"]),
                          "--out", out / "scale.json"])
        if code != 0:
            raise ScanFailed(friendly(last_message(tail)))
        args += ["--scale-json", out / "scale.json"]
    else:
        args += ["--real-height", str(scale["heightM"])]

    seen = {}
    qem = {}

    def on_line(line):
        if m := re.search(r"Table plane: (\d+)% of points", line):
            seen["table"] = int(m.group(1))
        elif m := re.search(r"Object cut-out: ([\d,]+) points", line):
            rec.done("isolate", f"Table under {seen.get('table', 0)}% of points, "
                     f"{m.group(1)} left on the object")
            rec.start("mesh")
        elif m := re.search(r"Carved from (\d+) masks: ([\d,]+) voxels", line):
            if rec.current == "isolate":
                rec.done("isolate", f"Table under {seen.get('table', 0)}% of points")
                rec.start("mesh")
            seen["voxels"] = m.group(2)
            rec.progress("mesh", 0.6)
        elif m := re.search(r"Largest piece: ([\d,]+) triangles", line):
            rec.done("mesh", f"{seen.get('voxels', '?')} voxels carved, {m.group(1)} triangles")
            qem["start"] = num(m.group(1))
            rec.start("simplify")
        elif m := re.search(r"QEM: (\d+) faces left", line):
            if qem.get("start"):
                total = max(qem["start"] - options["triangleBudget"], 1)
                rec.progress("simplify", 1 - int(m.group(1)) / total)
        elif m := re.search(r"Simplified \(\w+\) to ([\d,]+) triangles.*watertight=(\w+)", line):
            wt = "watertight" if m.group(2) == "True" else "not watertight"
            rec.done("simplify", f"{m.group(1)} triangles, {wt}")
            rec.start("texture")
        elif m := re.search(r"Texture (\d+)x\d+ from \d+ frames: (\d+)% of the surface", line):
            rec.done("texture", f"{m.group(1)} × {m.group(1)}, {m.group(2)}% of the surface seen")
            rec.start("export")

    # make_mesh.py already uses every core with its own threads; without this, the matrix
    # library starts as many again inside each of them and they all slow each other down
    code, tail = run(args, on_line, env={"OPENBLAS_NUM_THREADS": "1"})
    if code != 0 or not (out / "model.glb").exists():
        raise ScanFailed(friendly(last_message(tail)))
    with open(out / "stats.json") as f:
        return json.load(f)


def hold_back_outlines(work):
    """Move every 8th outline aside: neither the shape nor the colours use it, so it can test both.

    It costs nothing: on the plush toy and the conditioner bottle, 60 outlines carve the same
    shape as 170 (results/settings_tests.csv).
    """
    from bloxiscan.score import hold_back
    held = work / "masks_held"
    held.mkdir(exist_ok=True)
    for name in hold_back([p.name for p in (work / "masks").glob("*.png")]):
        (work / "masks" / name).rename(held / name)


def score_model(work, out, stats):
    """Compare the model with the held-back frames -> {iou, outlineMm, psnrDb, frames}, or None.

    Each is the median over those frames."""
    import numpy as np
    from bloxiscan import score
    from bloxiscan.steps import Scan
    scan = Scan(work, out, None, stats)
    held = {p.stem for p in (work / "masks_held").glob("*.png")}
    cams, ims = scan.model
    ims = [im for im in ims if Path(im.name).stem in held]
    if not ims:
        return None
    views = [(im, cams[im.camera_id], scan.mask(im)) for im in ims]
    iou, edge = score.outline_scores(*scan.mesh("model.ply"), stats["model_to_cameras"], views)
    tex, db = scan.textured(), []
    for im, cam, mask in views:
        pic, on = tex.textured(im, cam.K, cam.width, cam.height)
        if (on & mask).any():
            db.append(score.psnr(scan.photo(im), pic, on & mask))
    return {"iou": round(iou, 4), "outlineMm": round(edge, 3), "psnrDb": round(float(np.median(db)), 2), "frames": len(ims)}


def friendly(msg):
    for key, text in FRIENDLY:
        if key in msg:
            return text
    return f"Building the mesh failed: {msg}"


def metrics_from(stats, frames, cameras, options):
    scale = options["scale"]
    tex = stats.get("texture") or {}
    carve = stats.get("carve")
    m = {
        "triangles": stats["triangles"],
        "trianglesBeforeSimplify": stats["full_triangles"],
        "watertight": stats["watertight"],
        "holesFilled": stats["holes_filled"],
        "sizeM": [round(v, 4) for v in stats["size_xyz"]],
        "scale": {"mode": scale["mode"], "factor": round(stats["scale"], 6),
                  "referenceM": scale.get("heightM", scale.get("markerSideM"))},
        "texture": {"size": tex.get("texture_size", options["textureSize"]),
                    "seenFraction": round(tex.get("texels_seen", 0.0), 4)},
        "frames": frames,
        "cameras": cameras,
        "meshSeconds": stats["total_seconds"],
    }
    if stats.get("footprint"):
        m["footprintM"] = [round(v, 4) for v in stats["footprint"]]
    if stats.get("score"):
        m["score"] = stats["score"]
    if carve:
        m["carve"] = {"views": carve["views"], "grid": carve["grid"], "voxels": carve["voxels_kept"]}
    return m


def human_bytes(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


# ----------------------------------------------------------------------- main
def wait_for_upload(table, job_id, minutes=10):
    """The API starts this job when the upload begins, so the machine boots meanwhile.

    Returns the job item once the API has marked the video as uploaded ("queued"), or None if
    the scan was cancelled or the upload took too long. On giving up, batchJobId is removed in
    the same write that checks the status, so the API knows to start a new job.
    """
    from botocore.exceptions import ClientError
    end = time.time() + 60 * minutes
    while True:
        item = table.get_item(Key={"jobId": job_id}, ConsistentRead=True).get("Item")
        if not item:
            sys.exit(f"No job {job_id}")
        if item["status"] == "queued":
            return item
        if item["status"] != "created":
            print(f"Nothing to do: the scan is {item['status']}", flush=True)
            return None
        if time.time() > end:
            try:
                table.update_item(Key={"jobId": job_id}, UpdateExpression="REMOVE batchJobId",
                                  ConditionExpression="#s = :c",
                                  ExpressionAttributeNames={"#s": "status"},
                                  ExpressionAttributeValues={":c": "created"})
                print("The upload didn't finish in time; stopping the machine", flush=True)
                return None
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                continue           # it was marked as uploaded just now
        time.sleep(1)


def measure(work, out, stats):
    """Add the model's width and depth and its scores to stats.json. The scan stands without them."""
    from bloxiscan.score import footprint
    from bloxiscan.steps import Scan
    try:
        stats["footprint"] = footprint(Scan(work, out).mesh("model.ply")[0])
        stats["score"] = score_model(work, out, stats)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    (out / "stats.json").write_text(json.dumps(stats, indent=2))


def data_rows(options, stages, metrics=None, error=None):
    """The numbers of one scan as (label, value) rows, for data.csv and the README in the zip."""
    cm = lambda v: f"{100 * v:.1f} cm"  # noqa: E731
    rows = [("Object", options["name"]), ("Result", "Failed: " + error if error else "Done")]
    if metrics:
        m, fr, cam = metrics, metrics["frames"], metrics["cameras"]
        w, d = m.get("footprintM") or (m["sizeM"][0], m["sizeM"][2])
        rows += [("Frames in the video", fr["video"]), ("Frames sampled", fr["sampled"]), ("Frames kept", fr["kept"]),
                 ("Cameras placed", f"{cam['registered']} of {cam['total']}"), ("3D points", cam["points"]),
                 ("Reprojection error", f"{cam['reprojectionErrorPx']:.2f} px")]
        if m.get("carve"):
            rows += [("Outlines carved with", m["carve"]["views"]), ("Voxels kept", m["carve"]["voxels"])]
        rows += [("Triangles before", m["trianglesBeforeSimplify"]), ("Triangles after", m["triangles"]),
                 ("Watertight", "Yes" if m["watertight"] else "No"),
                 ("Width x height x depth", f"{cm(w)} x {cm(m['sizeM'][1])} x {cm(d)}")]
        if real := options.get("measured"):
            short, long = sorted((real["widthM"], real["depthM"]))
            rows += [("Measured width x depth", f"{cm(short)} x {cm(long)}"),
                     ("Width error", f"{w / short - 1:+.1%}"), ("Depth error", f"{d / long - 1:+.1%}")]
        if sc := m.get("score"):
            rows += [("Outline overlap (IoU), held-back frames", f"{sc['iou']:.1%}"),
                     ("Outline error, held-back frames", f"{sc['outlineMm']:.2f} mm"),
                     ("Color match (PSNR), held-back frames", f"{sc['psnrDb']:.1f} dB")]
        rows += [("Surface seen by the texture", f"{m['texture']['seenFraction']:.0%}")]
    rows += [(f"Seconds: {x['id']}", x["seconds"]) for x in stages
             if x.get("seconds") is not None and x["state"] != "running"]
    return rows


def save_record(rec, work, out, video, options, store, metrics=None, error=None):
    """Draw the step pictures, zip everything and store both -> what the API needs to list them."""
    from bloxiscan import steps as st
    t0 = time.time()
    try:
        stats = st.load_stats(out)
        steps = st.make_pictures(work, out, video, stats)
        thumb = st.make_thumb(work, out, stats)
        zip_name = f"{options['name']}_dataResults.zip"
        size = st.make_zip(work / zip_name, options["name"], work, out, steps,
                           data_rows(options, rec.stages, metrics, error))
        files = [(work / "steps" / f, f"steps/{f}", "image/jpeg") for f in [x["file"] for x in steps] + [thumb] if f]
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda a: store(*a), [*files, (work / zip_name, zip_name, "application/zip")]))
        print(f"Record: {len(steps)} step pictures, zip of {human_bytes(size)} ({time.time() - t0:.1f}s)", flush=True)
        return {"steps": steps, "thumb": thumb, "zip": zip_name, "zipBytes": size}
    except Exception:  # noqa: BLE001 - the model matters more than its pictures
        traceback.print_exc()
        return None


def process(rec, video, work, options, store):
    """The whole pipeline. store(path, name, type) keeps a file, returns its S3 key."""
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    frames = stage_frames(rec, video, work)
    masks = []
    cameras = stage_cameras(rec, work, frames, lambda: masks.append(MasksAhead(work)))
    stage_masks(rec, work, masks[0])
    stats = stage_mesh(rec, work, out, options)
    measure(work, out, stats)
    rec.progress("export", 0.2)
    glb = out / "model.glb"
    size = glb.stat().st_size
    key = store(glb, f"{options['name']}.glb", "model/gltf-binary")
    store(out / "stats.json", "stats.json", "application/json")
    metrics = metrics_from(stats, frames, cameras, options)
    record = save_record(rec, work, out, video, options, store, metrics)
    rec.done("export", human_bytes(size) + (f", {len(record['steps'])} step pictures" if record else ""))
    return {"name": options["name"], "glbKey": key, "glbBytes": size, "metrics": metrics}, record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", metavar="VIDEO", help="run on a local video, without AWS")
    ap.add_argument("--options", help="ScanOptions JSON (with --local)")
    ap.add_argument("--workdir", default="/tmp/scan")
    a = ap.parse_args()

    work = Path(a.workdir)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    if a.local:
        rec = Record("local")
        options = json.loads(a.options)
        video = Path(a.local).resolve()

        def store(path, name, kind):
            print(f"[store] {name} ({path.stat().st_size:,} bytes, {kind})")
            return str(path)
    else:
        import boto3
        job_id, bucket = os.environ["JOB_ID"], os.environ["BUCKET"]
        table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
        s3 = boto3.client("s3")
        item = wait_for_upload(table, job_id)
        if item is None:
            return
        rec = Record(job_id, table)
        options = json.loads(item["options"])
        video = work / ("input" + Path(item["inputKey"]).suffix)
        s3.download_file(bucket, item["inputKey"], str(video))

        def store(path, name, kind):
            key = f"results/{job_id}/{name}"
            s3.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": kind})
            return key

    try:
        rec.status("processing")
        result, record = process(rec, video, work, options, store)
        rec.finish(result, record)
        print(json.dumps(result["metrics"], indent=1))
    except Cancelled:
        print("The scan was cancelled; stopping.")
    except ScanFailed as e:
        rec.fail(e.message)
        record = save_record(rec, work, work / "out", video, options, store, error=e.message)
        rec.keep(record)
    except Exception as e:  # noqa: BLE001 - report anything, then let Batch see the failure
        traceback.print_exc()
        try:
            rec.fail(f"The scan stopped unexpectedly ({type(e).__name__}). Try again; if it fails "
                     "the same way, the worker log has the details.")
        except Cancelled:
            pass
        sys.exit(1)
    finally:
        if not a.local:
            try:
                s3.delete_object(Bucket=bucket, Key=item["inputKey"])  # the video is no longer needed
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    main()
