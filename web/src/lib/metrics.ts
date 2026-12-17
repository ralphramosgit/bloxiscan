import type { Measured, ScanMetrics } from "./api/types";
import { dimensions, fixed, int, percent, signedPercent, sizeCm, sizeStuds } from "./format";

/** How far the model's width and depth are from the ruler's, as fractions. Shorter side first, like footprintM. */
export function sizeErrors(m: ScanMetrics | undefined, real: Measured | undefined) {
  if (!m?.footprintM || !real) return null;
  const [short, long] = [real.widthM, real.depthM].sort((a, b) => a - b);
  return { width: m.footprintM[0] / short - 1, depth: m.footprintM[1] / long - 1 };
}

/** Every number of one finished scan, for the result panel and the object's folder. */
export function metricList(m: ScanMetrics, measured?: Measured): { label: string; value: string; sub?: string }[] {
  const size = dimensions(m);
  const errors = sizeErrors(m, measured);
  const reference = fixed(m.scale.referenceM * 100, m.scale.mode === "default" ? 0 : 1);
  const scaleFrom =
    m.scale.mode === "marker"
      ? `from a ${reference} cm marker`
      : m.scale.mode === "height"
        ? `from a ${reference} cm height`
        : `default ${reference} cm height`;

  return [
    { label: "Width × height × depth", value: sizeCm(size), sub: sizeStuds(size) },
    ...(errors
      ? [{ label: "Width, depth error", value: `${signedPercent(errors.width)}, ${signedPercent(errors.depth)}`, sub: "against your ruler" }]
      : []),
    ...(m.score
      ? [
          {
            label: "Outline error",
            value: `${fixed(m.score.outlineMm, 2)} mm`,
            sub: `${percent(m.score.iou)} overlap in ${m.score.frames} held-back frames`,
          },
          { label: "Color match", value: `${fixed(m.score.psnrDb, 1)} dB`, sub: "PSNR, higher is better" },
        ]
      : []),
    { label: "Triangles", value: int(m.triangles), sub: `from ${int(m.trianglesBeforeSimplify)}` },
    {
      label: "Watertight",
      value: m.watertight ? "Yes" : "No",
      sub: m.holesFilled ? `${m.holesFilled} holes filled` : "no holes filled",
    },
    { label: "Frames kept", value: `${int(m.frames.kept)} of ${int(m.frames.sampled)}`, sub: `${int(m.frames.video)} in the video` },
    {
      label: "Cameras placed",
      value: `${int(m.cameras.registered)} of ${int(m.cameras.total)}`,
      sub: `${int(m.cameras.points)} points`,
    },
    { label: "Reprojection error", value: `${fixed(m.cameras.reprojectionErrorPx, 2)} px`, sub: "mean over all points" },
    ...(m.carve
      ? [{ label: "Carve grid", value: m.carve.grid.join(" × "), sub: `${int(m.carve.voxels)} voxels kept` }]
      : []),
    { label: "Texture", value: `${m.texture.size} px`, sub: `${percent(m.texture.seenFraction)} of the surface seen` },
    { label: "Scale factor", value: fixed(m.scale.factor, 4), sub: scaleFrom },
    { label: "Mesh build", value: `${fixed(m.meshSeconds, 1)} s`, sub: "point cloud to GLB" },
  ];
}
