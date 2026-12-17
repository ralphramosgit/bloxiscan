"""The AWS worker's own logic (backend/worker/run_scan.py) and the lens correction for masks."""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/worker"), str(ROOT / "scripts")]
import run_scan  # noqa: E402
from bloxiscan.colmap_io import Camera  # noqa: E402
from undistort_masks import lens_maps  # noqa: E402


def test_frame_pairs_cover_neighbours_and_close_the_loop():
    names = [f"frame_{i:06d}.jpg" for i in range(196)]
    pairs = run_scan.frame_pairs(names)
    assert len(pairs) == len(set(pairs)) and all(a < b for a, b in pairs)
    have = set(pairs)
    assert all((names[i], names[i + d]) in have for i in range(150) for d in range(1, 9))
    # the last lap's frames are matched with the first frames
    assert any(a in names[:8] and b in names[-8:] for a, b in pairs)
    assert len(pairs) < 20 * len(names)          # far from all 19,110 pairs


def test_frame_pairs_on_a_short_video():
    assert run_scan.frame_pairs(["a", "b", "c"]) == [("a", "b"), ("a", "c"), ("b", "c")]


def test_lens_maps_invert_the_lens():
    """A point projected through the real lens lands where the map says to look for it."""
    raw = Camera(1, "SIMPLE_RADIAL", 900, 1600, np.array([1360.0, 450, 800, 0.04]))
    flat = Camera(1, "PINHOLE", 880, 1570, np.array([1360.0, 1360.0, 440, 785]))
    mx, my = lens_maps(raw, flat)
    assert mx.shape == (1570, 880)
    for X in ([0.1, -0.2, 1.0], [-0.3, 0.5, 1.0], [0.0, 0.0, 1.0]):
        x, y = X[0] / X[2], X[1] / X[2]
        bend = 1 + 0.04 * (x * x + y * y)
        want = np.array([1360 * x * bend + 450, 1360 * y * bend + 800]) - 0.5
        col, row = 1360 * x + 440 - 0.5, 1360 * y + 785 - 0.5
        got = np.array([mx[int(round(row)), int(round(col))], my[int(round(row)), int(round(col))]])
        assert np.abs(got - want).max() < 0.75    # within the rounding to whole pixels


def test_shape_frames_are_spread_over_the_whole_video():
    names = [str(i) for i in range(196)]
    some = run_scan.shape_frames(names)
    assert some[0] == "0" and int(some[-1]) >= 194 and len(some) == 98
    assert run_scan.shape_frames(names[:123]) == names[:123]      # none to spare
