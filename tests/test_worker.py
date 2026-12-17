"""The AWS worker's own logic (backend/worker/run_scan.py) and the lens correction for masks."""
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/worker"), str(ROOT / "scripts")]
import run_scan  # noqa: E402
from bloxiscan.colmap_io import Camera  # noqa: E402
from bloxiscan.score import footprint, hold_back  # noqa: E402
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


def test_held_back_outlines_leave_enough_to_carve_with():
    names = [f"frame_{i:06d}.png" for i in range(100)]
    held = hold_back(names)
    assert 10 <= len(held) <= 14 and set(held) < set(names)
    assert hold_back(names[:15]) == []           # too few outlines: use them all


def test_footprint_ignores_which_way_the_model_faces():
    box = np.array([[x, y, z] for x in (0, 0.08) for y in (0, 0.1) for z in (0, 0.12)])
    a = np.deg2rad(33)
    turn = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    assert np.allclose(footprint(box @ turn), [0.08, 0.12], atol=1e-6)


def test_a_scan_that_failed_early_still_gets_its_zip(tmp_path):
    """Only frames on disk, as when COLMAP can't place the cameras: no pictures, but no error either."""
    (tmp_path / "images").mkdir()
    for i in range(3):
        cv2.imwrite(str(tmp_path / f"images/frame_{i:06d}.jpg"), np.full((120, 80, 3), 60 * i, np.uint8))
    kept = {}
    rec = run_scan.Record("local")
    options = {"name": "mug", "scale": {"mode": "height", "heightM": 0.1}}
    record = run_scan.save_record(rec, tmp_path, tmp_path / "out", tmp_path / "none.mov", options,
                                  lambda p, name, kind: kept.update({name: p}), error="COLMAP couldn't place the cameras.")
    assert record["steps"] == [] and record["zip"] == "mug_dataResults.zip" and "steps/thumb.jpg" in kept
    with zipfile.ZipFile(kept["mug_dataResults.zip"]) as z:
        names = z.namelist()
        assert "mug_dataResults/01_sharp_frames/frames/frame_000002.jpg" in names
        assert "Failed: COLMAP couldn't place the cameras." in z.read("mug_dataResults/data.csv").decode()


def test_size_errors_compare_like_with_like():
    """The ruler's width and depth can be typed in either order."""
    metrics = {"frames": {"video": 9, "sampled": 4, "kept": 2}, "cameras": {"registered": 2, "total": 2, "points": 5, "reprojectionErrorPx": 1},
               "trianglesBeforeSimplify": 9, "triangles": 5, "watertight": True, "sizeM": [0.1, 0.1, 0.1],
               "footprintM": [0.082, 0.12], "texture": {"seenFraction": 0.8}}
    options = {"name": "mug", "measured": {"widthM": 0.12, "depthM": 0.08}}
    rows = dict(run_scan.data_rows(options, [], metrics))
    assert rows["Width error"] == "+2.5%" and rows["Depth error"] == "+0.0%"


def test_masks_fall_back_to_the_second_network(tmp_path, monkeypatch):
    """When the first network can't run, the second one traces the outlines and the scan goes on."""
    (tmp_path / "images").mkdir()
    for i in range(3):
        (tmp_path / f"images/frame_{i:06d}.jpg").write_bytes(b"x")
    tried = []

    def fake_run(cmd, on_line=None, **_):
        tried.append(str(cmd[cmd.index("--model") + 1]))
        return (1, ["out of memory"]) if "birefnet" in tried[-1] else (0, ["Wrote 3 masks"])
    monkeypatch.setattr(run_scan, "run", fake_run)
    monkeypatch.setenv("MASK_MODEL", "/m/birefnet-general-lite.onnx")
    monkeypatch.setenv("MASK_MODEL_FALLBACK", "/m/isnet-general-use.onnx")
    ahead = run_scan.MasksAhead(tmp_path)
    ahead.thread.join(5)
    assert ahead.result[0] == 0 and len(tried) == 2
    assert (tmp_path / "mask_network.txt").read_text() == "isnet-general-use"
