"""Score a finished model against frames that were kept out of the carving (own implementation).

A scanned household object has no laser scan to compare with, but the video itself can be the
test: hold some frames back, build the model from the rest, then draw the model from the
held-back cameras and compare.
  outline   the model's outline vs the traced outline: overlap (IoU) and how far apart the two
            edges are, in mm on the object = mismatched area / outline length
  colour    the textured model vs the photo, inside the object: PSNR
The outlines come from the mask network, so these scores can't show a mistake the network made
in the held-back frames too. COLMAP placed the cameras with every frame, the held-back ones too.
"""
import cv2
import numpy as np
import open3d as o3d

HOLD_EVERY = 8


def hold_back(names, every=HOLD_EVERY):
    """Evenly spread names to keep out of the carving. None when too few would be left."""
    held = sorted(names)[every // 2::every]
    return held if len(names) - len(held) >= 20 else []


def to_cameras(V, M):
    """Model vertices (metres) -> the cameras' frame. M: stats.json's model_to_cameras."""
    return np.asarray(V, float) @ np.asarray(M)[:3, :3].T + np.asarray(M)[:3, 3]


def outline_score(Vc, F, im, cam, truth, mm_per_unit):
    """(IoU, edge error in mm) of one view. Vc: vertices in the cameras' frame; truth: bool mask."""
    x = np.c_[Vc, np.ones(len(Vc))] @ im.P(cam).T
    px = np.round((x[:, :2] / x[:, 2:] - 0.5) * 16).astype(np.int32)
    drawn = np.zeros(truth.shape, np.uint8)
    for tri in px[F]:
        cv2.fillConvexPoly(drawn, tri, 1, lineType=cv2.LINE_8, shift=4)
    drawn = drawn > 0
    iou = (drawn & truth).sum() / max((drawn | truth).sum(), 1)
    outline, _ = cv2.findContours(truth.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    length = max(sum(cv2.arcLength(c, True) for c in outline), 1.0)
    mm_per_px = float(np.median(x[:, 2])) / cam.K[0, 0] * mm_per_unit
    return float(iou), float((drawn ^ truth).sum() / length * mm_per_px)


def outline_scores(V, F, M, views, average=np.median):
    """IoU and edge error (mm) over views: (image, camera, mask) with mask a bool array.

    The median, so that one held-back frame with a badly traced outline doesn't decide the score.
    """
    Vc = to_cameras(V, M)
    mm = 1000.0 / np.linalg.norm(np.asarray(M)[:3, 0])          # one unit of the cameras' frame
    s = np.array([outline_score(Vc, F, im, cam, mask, mm) for im, cam, mask in views])
    return float(average(s[:, 0])), float(average(s[:, 1]))


class Drawing:
    """A mesh that can be drawn from any real camera: plain, with its triangles, or textured."""

    def __init__(self, V, F, M, uv=None, texture=None):
        self.V = to_cameras(V, M).astype(np.float32)
        self.F, self.uv, self.texture = np.asarray(F), uv, texture        # texture: BGR image
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(o3d.core.Tensor(self.V), o3d.core.Tensor(self.F.astype(np.uint32)))

    def cast(self, im, K, w, h):
        E = np.eye(4)
        E[:3, :3], E[:3, 3] = im.R, im.tvec
        K = np.array(K, float)
        K[:2, 2] -= 0.5                                         # COLMAP's pixel centres are at +0.5
        hit = self.scene.cast_rays(self.scene.create_rays_pinhole(K, E, w, h))
        return hit, np.isfinite(hit["t_hit"].numpy())

    def plain(self, im, K, w, h, edges=False):
        """Grey shading lit from the camera; edges draws the triangles' borders."""
        hit, on = self.cast(im, K, w, h)
        n = hit["primitive_normals"].numpy() @ im.R.T
        light = np.array([0.35, 0.5, -0.8]) / np.linalg.norm([0.35, 0.5, -0.8])
        lit = np.clip(np.abs(n @ light), 0, 1)
        out = np.full((h, w, 3), 255, np.uint8)
        tone = (70 + 165 * lit)[..., None] * np.array([1.0, 0.985, 0.96])
        out[on] = np.clip(tone[on], 0, 255).astype(np.uint8)
        if edges:
            t = np.where(on, hit["primitive_ids"].numpy().astype(np.int64), -1)
            border = np.zeros_like(on)
            border[:, 1:] |= t[:, 1:] != t[:, :-1]
            border[1:] |= t[1:] != t[:-1]
            out[border & on] = (150, 90, 20)
        return out

    def textured(self, im, K, w, h):
        """-> (BGR picture on white, where the model is)."""
        hit, on = self.cast(im, K, w, h)
        tri = hit["primitive_ids"].numpy()[on]
        b = hit["primitive_uvs"].numpy()[on]
        st = (self.uv[self.F[tri]] * np.c_[1 - b.sum(1), b][:, :, None]).sum(1)
        size = self.texture.shape[0]
        mx, my = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
        mx[on], my[on] = st[:, 0] * (size - 1), (1 - st[:, 1]) * (size - 1)
        out = cv2.remap(self.texture, mx, my, cv2.INTER_LINEAR)
        out[~on] = 255
        return out, on


def psnr(photo, drawn, where):
    err = np.mean((photo[where].astype(np.float32) - drawn[where].astype(np.float32)) ** 2)
    return float(10 * np.log10(255 ** 2 / max(err, 1e-9)))


def footprint(V):
    """(width, depth) of the tightest rectangle around the model seen from above, shorter first."""
    _, sides, _ = cv2.minAreaRect(np.asarray(V)[:, [0, 2]].astype(np.float32))
    return sorted(float(s) for s in sides)
