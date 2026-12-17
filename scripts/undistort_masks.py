"""Apply the lens correction to masks made from the original frames.

    python scripts/undistort_masks.py work/obj/masks_raw work/obj/masks \
        --raw work/obj/sparse_txt --undistorted work/obj/dense/0/sparse_txt

Carving needs masks that match the undistorted frames (dense/0/images), but those only exist
once COLMAP has solved the cameras. The AWS worker traces the outlines in the original frames
while COLMAP is still solving, then bends them into place here, which takes a second.

For each pixel of the undistorted image: the ray through it (pinhole camera), where the real
lens put that ray, x_d = x (1 + k1 r^2 + k2 r^4), and the mask's value there.
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bloxiscan.colmap_io import read_model_text  # noqa: E402


def lens_maps(raw, flat):
    """For every pixel of camera `flat` (pinhole), its place in camera `raw`'s image.

    Returned as array coordinates: COLMAP puts the centre of pixel i at i + 0.5.
    """
    if raw.model not in ("SIMPLE_PINHOLE", "PINHOLE", "SIMPLE_RADIAL", "RADIAL"):
        raise ValueError(f"lens model {raw.model} isn't supported here")
    k1 = raw.params[3] if "RADIAL" in raw.model else 0.0
    k2 = raw.params[4] if raw.model == "RADIAL" else 0.0
    K, Kr = flat.K, raw.K
    x = (np.arange(flat.width) + 0.5 - K[0, 2]) / K[0, 0]
    y = (np.arange(flat.height) + 0.5 - K[1, 2]) / K[1, 1]
    x, y = np.meshgrid(x, y)
    r2 = x * x + y * y
    bend = 1 + k1 * r2 + k2 * r2 * r2
    return ((x * bend * Kr[0, 0] + Kr[0, 2] - 0.5).astype(np.float32),
            (y * bend * Kr[1, 1] + Kr[1, 2] - 0.5).astype(np.float32))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("masks", help="masks of the original frames, <frame>.png")
    ap.add_argument("out")
    ap.add_argument("--raw", required=True, help="text model the mapper solved (with the lens)")
    ap.add_argument("--undistorted", required=True, help="text model of dense/0 (pinhole)")
    a = ap.parse_args()

    raw_cams, raw_imgs = read_model_text(a.raw)
    flat_cams, flat_imgs = read_model_text(a.undistorted)
    raw_cam_of = {im.name: im.camera_id for im in raw_imgs.values()}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(Path(a.masks) / (Path(im.name).stem + ".png"), raw_cam_of[im.name], im.camera_id)
            for im in flat_imgs.values()]
    jobs = [j for j in jobs if j[0].exists()]
    maps = {pair: lens_maps(raw_cams[pair[0]], flat_cams[pair[1]]) for pair in {j[1:] for j in jobs}}

    def bend(job):
        path, rc, fc = job
        m = cv2.remap(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE), *maps[rc, fc], cv2.INTER_LINEAR,
                      borderValue=0)
        cv2.imwrite(str(out / path.name), (m > 127).astype(np.uint8) * 255)

    with ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        list(pool.map(bend, jobs))
    print(f"Wrote {len(jobs)} masks")


if __name__ == "__main__":
    main()
