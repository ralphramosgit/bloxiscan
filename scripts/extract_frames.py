"""Stage 2: video -> sharp still frames for COLMAP.

    python scripts/extract_frames.py sneaker.mov data/sneaker/images --fps 3

Samples the video at (fps x window) frames per second, scores each sample with
our own Laplacian-variance blur measure (bloxiscan/blur.py), keeps the sharpest
sample in every window, then drops frames far below the median sharpness.
Writes JPGs plus scores.csv (for the blur-filter ablation in the report).
Use --no-filter to keep every sample at --fps (the "filter off" ablation).
"""
import argparse
import csv
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bloxiscan.blur import select_sharp, sharpness  # noqa: E402


def resize_max(img, max_side):
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    if s >= 1:
        return img
    return cv2.resize(img, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)


def read_part(path, start, stop, step, use, threads=0):
    """Frames start, start + step, ... below stop (None = to the end), each passed through use().

    Returns (frames read, [(index, use(frame))], first frame, frame number `stop`).
    """
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, threads] if threads else [])
    if not cap.isOpened():
        raise OSError(f"Could not open {path}")
    if start:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    n, out, first, after = start, [], None, None
    while (stop is None or n <= stop) and cap.grab():
        if (n - start) % step == 0 or n == stop:
            ok, frame = cap.retrieve()
            if ok and n == stop:
                after = frame
            elif ok:
                first = frame if first is None else first
                out.append((n, use(frame)))
        n += 1
    cap.release()
    return (n if stop is None else min(n, stop)) - start, out, first, after


def read_video(path, step, use):
    """Every step-th frame of the video through use(), on all CPU cores: (frame count, results).

    Turning a 10-bit phone frame into BGR takes longer than decoding it, and OpenCV does that on
    one core per reader. So the video is cut into parts with a reader each. Seeking isn't exact
    in every file, so each part also reads the frame where the next one starts, and the two must
    be the same picture. If any differ, the video is read again from start to end.
    """
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        sys.exit(f"Could not open {path}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    cores = os.cpu_count() or 4
    parts = min(cores, total // (20 * step)) if total > 0 else 1
    if parts > 1:
        cuts = [total * k // parts // step * step for k in range(parts)] + [None]
        with ThreadPoolExecutor(parts) as pool:
            got = list(pool.map(lambda k: read_part(path, cuts[k], cuts[k + 1], step, use, 2),
                                range(parts)))
        joined = all(a[3] is not None and b[2] is not None and np.array_equal(a[3], b[2])
                     for a, b in zip(got, got[1:]))
        if joined:
            return sum(g[0] for g in got), [x for g in got for x in g[1]]
        print("This file can't be read in parts; reading it from start to end", flush=True)
    n, out, _, _ = read_part(path, 0, None, step, use)
    return n, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("out_dir")
    ap.add_argument("--fps", type=float, default=3.0, help="frames per second to keep")
    ap.add_argument("--max-frames", type=int, default=0,
                    help="lower --fps on a long video so about this many are kept (0 = no limit)")
    ap.add_argument("--window", type=int, default=2, help="samples per kept frame")
    ap.add_argument("--min-ratio", type=float, default=0.35,
                    help="drop frames below this fraction of the median sharpness")
    ap.add_argument("--max-side", type=int, default=1600, help="resize saved frames (pixels)")
    ap.add_argument("--score-side", type=int, default=960, help="resolution used for scoring")
    ap.add_argument("--no-filter", action="store_true", help="ablation: keep every sample")
    a = ap.parse_args()

    cap = cv2.VideoCapture(a.video)
    if not cap.isOpened():
        sys.exit(f"Could not open {a.video}")
    native_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()
    fps = min(a.fps, a.max_frames * native_fps / total) if a.max_frames and total > 0 else a.fps
    window = 1 if a.no_filter else max(1, a.window)
    step = max(1, int(round(native_fps / (fps * window))))

    os.makedirs(a.out_dir, exist_ok=True)
    idx, got = read_video(a.video, step, lambda frame: (
        sharpness(resize_max(frame, a.score_side)), resize_max(frame, a.max_side)))
    scores = [score for _, (score, _) in got]
    samples = [(i, img) for i, (_, img) in got]
    if not samples:
        sys.exit("No frames read from the video.")

    keep = list(range(len(samples))) if a.no_filter else select_sharp(scores, window, a.min_ratio)
    keep_set = set(keep)

    def save(k):
        frame_idx, img = samples[k]
        cv2.imwrite(os.path.join(a.out_dir, f"frame_{frame_idx:06d}.jpg"), img,
                    [cv2.IMWRITE_JPEG_QUALITY, 95])

    with ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        list(pool.map(save, keep))

    with open(os.path.join(Path(a.out_dir).parent, "scores.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "time_s", "sharpness", "kept"])
        for k, ((frame_idx, _), s) in enumerate(zip(samples, scores)):
            w.writerow([frame_idx, round(frame_idx / native_fps, 3), round(s, 2), int(k in keep_set)])

    print(f"{idx} video frames, {len(samples)} sampled, {len(keep)} kept -> {a.out_dir}")


if __name__ == "__main__":
    main()
