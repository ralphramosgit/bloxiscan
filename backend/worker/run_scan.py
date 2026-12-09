"""One scan on the GPU box: the uploaded video in S3 -> a GLB in S3.

AWS Batch runs this in the worker image (backend/Dockerfile) with JOB_ID set.
It runs the same steps as the laptop (notes: PER-OBJECT-SCAN-AND-UPLOAD.md), with
scripts/make_masks.py in place of make_masks.swift, and reports each of the
frontend's eight stages (web/src/lib/stages.ts) to the DynamoDB job item that
the API serves at GET /scans/:id.

Environment (set by the Batch job definition and the API's submit_job):
    JOB_ID       the scan's id (DynamoDB key, S3 prefix)
    TABLE        DynamoDB table
    BUCKET       S3 bucket: uploads/<id>/video.*  ->  results/<id>/<name>.glb
    MASK_MODEL   isnet-general-use.onnx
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
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = sys.executable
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

    def finish(self, result):
        self._write(force=True, status="done", result=json.dumps(result))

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
def run(cmd, on_line=None, cwd=None):
    """Run a command, stream its output to the log, return (code, last lines)."""
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, cwd=cwd, env={**os.environ, "PYTHONUNBUFFERED": "1"})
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
    code, tail = run([PY, REPO / "scripts/extract_frames.py", video, images, "--fps", "3"])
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


def stage_cameras(rec, work, frames):
    rec.start("cameras")
    kept = frames["kept"]
    state = {"phase": 0.0}

    def on_line(line):
        if m := re.search(r"Processed file \[(\d+)/(\d+)\]", line):
            rec.progress("cameras", 0.35 * int(m.group(1)) / int(m.group(2)))
        elif m := re.search(r"Matching block \[(\d+)/(\d+)", line):
            rec.progress("cameras", 0.35 + 0.15 * int(m.group(1)) / int(m.group(2)))
        elif m := re.search(r"Registering image #\d+ \((\d+)\)", line):
            state["phase"] = max(state["phase"], int(m.group(1)) / kept)
            rec.progress("cameras", 0.5 + 0.45 * state["phase"])

    gpu = os.environ.get("COLMAP_GPU", "1")
    code, tail = run(["colmap", "automatic_reconstructor", "--workspace_path", work,
                      "--image_path", work / "images", "--data_type", "video",
                      "--quality", "high", "--dense", "0", "--use_gpu", gpu], on_line)
    models = sorted(p for p in (work / "sparse").glob("[0-9]*") if p.is_dir()) if (work / "sparse").exists() else []
    if code != 0 and not models:
        raise ScanFailed("COLMAP couldn't place the cameras. Film a slower circle with the whole "
                         "object in view, then upload the new video.")
    best, info = None, {"registered": 0}
    for p in models:
        i = analyze(p)
        if i["registered"] > info["registered"]:
            best, info = p, i
    need = max(20, kept // 2)
    if best is None or info["registered"] < need:
        raise ScanFailed(f"COLMAP placed {info['registered']} of {kept} frames, too few to build a "
                         "shape. Film a slower circle with the whole object in view, then upload "
                         "the new video.")

    dense = work / "dense/0"
    (dense / "sparse_txt").mkdir(parents=True, exist_ok=True)
    for cmd in (["colmap", "image_undistorter", "--image_path", work / "images",
                 "--input_path", best, "--output_path", dense],
                ["colmap", "model_converter", "--input_path", dense / "sparse",
                 "--output_path", dense / "sparse_txt", "--output_type", "TXT"],
                ["colmap", "model_converter", "--input_path", dense / "sparse",
                 "--output_path", work / "points.ply", "--output_type", "PLY"]):
        code, tail = run(cmd)
        if code != 0:
            raise ScanFailed(f"COLMAP failed while preparing the frames: {last_message(tail)}")
    rec.done("cameras", f"{info['registered']} of {kept} frames placed, {info['points']:,} points")
    return {"registered": info["registered"], "total": kept, "points": info["points"],
            "reprojectionErrorPx": round(info["error"], 3)}


def stage_masks(rec, work, registered):
    rec.start("masks")
    model = os.environ.get("MASK_MODEL", str(REPO / "models/isnet-general-use.onnx"))

    def on_line(line):
        if m := re.match(r"\s*(\d+)/(\d+)$", line):
            rec.progress("masks", int(m.group(1)) / int(m.group(2)))

    code, tail = run([PY, REPO / "scripts/make_masks.py", work / "dense/0/images", work / "masks",
                      "--model", model], on_line)
    m = next((re.search(r"Wrote (\d+) masks", t) for t in reversed(tail) if "Wrote" in t), None)
    if code != 0 or not m:
        raise ScanFailed(f"Tracing the object's outline failed: {last_message(tail)}")
    written = int(m.group(1))
    if written < max(10, registered // 2):
        raise ScanFailed(f"The object was found in only {written} of {registered} frames. Film it "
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
            "--texture", work / "dense/0/images",
            "--target", str(options["triangleBudget"]), "--texture-size", str(options["textureSize"])]

    rec.start("isolate")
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

    code, tail = run(args, on_line)
    if code != 0 or not (out / "model.glb").exists():
        raise ScanFailed(friendly(last_message(tail)))
    with open(out / "stats.json") as f:
        return json.load(f)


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
    if carve:
        m["carve"] = {"views": carve["views"], "grid": carve["grid"], "voxels": carve["voxels_kept"]}
    return m


def human_bytes(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


# ----------------------------------------------------------------------- main
def process(rec, video, work, options, upload):
    """The whole pipeline. upload(path, name) stores the GLB, returns its S3 key."""
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    frames = stage_frames(rec, video, work)
    cameras = stage_cameras(rec, work, frames)
    stage_masks(rec, work, cameras["registered"])
    stats = stage_mesh(rec, work, out, options)
    glb = out / "model.glb"
    size = glb.stat().st_size
    key = upload(glb, out / "stats.json")
    rec.done("export", human_bytes(size))
    return {"name": options["name"], "glbKey": key, "glbBytes": size,
            "metrics": metrics_from(stats, frames, cameras, options)}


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

        def upload(glb, stats):
            print(f"[upload] {glb} ({glb.stat().st_size:,} bytes)")
            return str(glb)
    else:
        import boto3
        job_id, bucket = os.environ["JOB_ID"], os.environ["BUCKET"]
        table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
        s3 = boto3.client("s3")
        item = table.get_item(Key={"jobId": job_id}).get("Item")
        if not item:
            sys.exit(f"No job {job_id}")
        if item["status"] == "cancelled":
            print("Cancelled before it started")
            return
        rec = Record(job_id, table)
        options = json.loads(item["options"])
        video = work / ("input" + Path(item["inputKey"]).suffix)
        s3.download_file(bucket, item["inputKey"], str(video))

        def upload(glb, stats):
            key = f"results/{job_id}/{options['name']}.glb"
            s3.upload_file(str(glb), bucket, key, ExtraArgs={"ContentType": "model/gltf-binary"})
            s3.upload_file(str(stats), bucket, f"results/{job_id}/stats.json",
                           ExtraArgs={"ContentType": "application/json"})
            return key

    try:
        rec.status("processing")
        result = process(rec, video, work, options, upload)
        rec.finish(result)
        print(json.dumps(result["metrics"], indent=1))
    except Cancelled:
        print("The scan was cancelled; stopping.")
    except ScanFailed as e:
        rec.fail(e.message)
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
