"""Object masks on any OS: the Linux stand-in for scripts/make_masks.swift.

    python scripts/make_masks.py work/obj/dense/0/images work/obj/masks \
        --model models/birefnet-general-lite.onnx

Apple's Vision framework (make_masks.swift) only runs on a Mac, and the AWS
backend runs Linux. This script makes the same files, <frame>.png with the
object white and everything else black, from a segmentation network run with ONNX
Runtime: BiRefNet, IS-Net or U^2-Net, the models rembg ships. BiRefNet (Zheng et al.,
2024) is the one to use: it keeps thin parts and the holes in handles, which IS-Net
often misses. It needs about 5 GB of memory, so IS-Net is there for a small machine.

Per frame:
  1. lib   the network predicts how likely each pixel belongs to the main subject
  2. ours  turn that into 0..1, resize back, threshold at --threshold
  3. ours  drop specks under --min-area of the frame (the object is never that small)
"""
import argparse
import os
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

# (input size, mean, std) for each network, as rembg feeds them
PRESETS = {
    "birefnet": (1024, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
    "isnet": (1024, (0.5, 0.5, 0.5), (1.0, 1.0, 1.0)),
    "u2net": (320, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
}


def preset_for(model_path):
    return PRESETS[family(model_path)]


def family(model_path):
    name = Path(model_path).name.lower()
    return next((k for k in ("birefnet", "isnet") if k in name), "u2net")


class SubjectMasker:
    def __init__(self, model_path, threads=0):
        if hasattr(ort, "preload_dlls") and "CUDAExecutionProvider" in ort.get_available_providers():
            try:
                ort.preload_dlls()        # CUDA/cuDNN from the nvidia-* pip packages
            except Exception:             # noqa: BLE001 - the CPU still works
                pass
        opts = ort.SessionOptions()
        if not threads and "CUDAExecutionProvider" in ort.get_available_providers():
            # the GPU does the work: by default the CPU threads would spin while they wait for
            # it, taking cores from COLMAP, which runs at the same time on AWS
            threads = 1
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        if threads:
            opts.intra_op_num_threads = threads
        # HEURISTIC: by default cuDNN times every way to run each convolution on the first frame
        wanted = [("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"}), ("CPUExecutionProvider", {})]
        providers = [p for p in wanted if p[0] in ort.get_available_providers()]
        self.sess = ort.InferenceSession(str(model_path), opts, providers=providers)
        self.input = self.sess.get_inputs()[0].name
        self.size, self.mean, self.std = preset_for(model_path)
        self.logits = family(model_path) == "birefnet"      # its output still needs the sigmoid
        self.provider = self.sess.get_providers()[0]

    def prepare(self, rgb):
        """The network's input for one frame."""
        x = cv2.resize(rgb, (self.size, self.size), interpolation=cv2.INTER_AREA).astype(np.float32)
        x /= max(float(x.max()), 1e-6)
        x = (x - np.array(self.mean, np.float32)) / np.array(self.std, np.float32)
        return np.ascontiguousarray(x.transpose(2, 0, 1)[None])

    def predict(self, x):
        return self.sess.run(None, {self.input: x})[0][0, 0]

    def finish(self, pred, w, h):
        """Raw network output -> probability at the frame's own size."""
        if self.logits:
            pred = 1 / (1 + np.exp(-np.clip(pred, -30, 30)))
        else:
            lo, hi = float(pred.min()), float(pred.max())
            pred = (pred - lo) / max(hi - lo, 1e-6)
        return cv2.resize(pred, (w, h), interpolation=cv2.INTER_LINEAR)

    def probability(self, rgb):
        """(H, W) float in 0..1: how likely each pixel is the subject."""
        h, w = rgb.shape[:2]
        return self.finish(self.predict(self.prepare(rgb)), w, h)


def clean(prob, threshold, min_area):
    """Binary mask without specks; also the number of sizeable separate pieces."""
    m = (prob >= threshold).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    area = stats[1:, cv2.CC_STAT_AREA]
    keep = np.flatnonzero(area >= min_area * m.size) + 1
    out = np.isin(lab, keep)
    big = int(np.sum(area >= 0.02 * m.size))
    return out, big


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", help="frames, normally the undistorted dense/0/images")
    ap.add_argument("out", help="mask folder: <frame>.png, white = object")
    ap.add_argument("--model", required=True, help="birefnet-general-lite.onnx, isnet-general-use.onnx or u2net.onnx")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--min-area", type=float, default=0.002,
                    help="drop pieces smaller than this fraction of the frame")
    ap.add_argument("--threads", type=int, default=0, help="CPU threads (0 = all)")
    ap.add_argument("--require-gpu", action="store_true",
                    help="stop instead of running on the CPU, where a big network takes 10 s or more a frame")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                    help="threads that read, clean and save frames beside the network")
    a = ap.parse_args()

    frames = sorted(p for p in Path(a.images).iterdir()
                    if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not frames:
        sys.exit(f"No frames in {a.images}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)          # each worker thread below handles a whole frame on its own
    masker = SubjectMasker(a.model, a.threads)
    print(f"{len(frames)} frames, {Path(a.model).name} on {masker.provider}", flush=True)
    if a.require_gpu and masker.provider != "CUDAExecutionProvider":
        sys.exit(f"{Path(a.model).name} can't use the GPU here")

    def load(path):
        rgb = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
        return masker.prepare(rgb), rgb.shape[1], rgb.shape[0]

    def save(path, pred, w, h):
        mask, pieces = clean(masker.finish(pred, w, h), a.threshold, a.min_area)
        if mask.any():
            cv2.imwrite(str(out / (path.stem + ".png")), mask.astype(np.uint8) * 255)
        return bool(mask.any()), pieces

    # frames are read ahead and masks saved behind on other threads, so the GPU never waits
    # for them; `ahead` bounds how many prepared frames sit in memory
    empty = several = 0
    t0 = time.time()
    ahead = 2 * a.workers
    with ThreadPoolExecutor(a.workers) as pool:
        todo, loading, saving = iter(frames), deque(), []
        for path in todo:
            loading.append((path, pool.submit(load, path)))
            if len(loading) >= ahead:
                break
        i = 0
        while loading:
            path, job = loading.popleft()
            x, w, h = job.result()
            if (nxt := next(todo, None)) is not None:
                loading.append((nxt, pool.submit(load, nxt)))
            saving.append((path, pool.submit(save, path, masker.predict(x), w, h)))
            i += 1
            if i % 10 == 0:
                print(f"  {i}/{len(frames)}", flush=True)
        for path, job in saving:
            found, pieces = job.result()
            if not found:
                empty += 1
                print(f"  no subject found in {path.name}, skipped", flush=True)
                continue
            several += pieces > 1
    written = len(frames) - empty
    print(f"Wrote {written} masks to {out} ({empty} frames without a subject, "
          f"{several} with more than one) in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
