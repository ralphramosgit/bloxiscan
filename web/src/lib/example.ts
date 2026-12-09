import type { ScanMetrics } from "./api/types";

/**
 * The plush toy scan: data/plush_toy.mov run through the pipeline into out/plush_toy.
 * Numbers from out/plush_toy/stats.json and the COLMAP log in notes/plush_toy_notes.txt.
 * Shown as the example on the dashboard and replayed by the mock backend.
 */
export const EXAMPLE = {
  name: "plush_toy",
  video: {
    /** H.264 copy of data/plush_toy.mov at 540 × 960, sound removed */
    src: "/example/plush_toy.mp4",
    poster: "/example/plush_toy-poster.jpg",
    fileName: "plush_toy.mov",
    bytes: 72_880_707,
    duration: 65.87,
    width: 1080,
    height: 1920,
  },
  glb: { url: "/example/plush_toy.glb", bytes: 1_217_472 },
  metrics: {
    triangles: 20_000,
    trianglesBeforeSimplify: 93_760,
    watertight: true,
    holesFilled: 0,
    sizeM: [0.1559, 0.12, 0.1271],
    scale: { mode: "height", factor: 0.09948, referenceM: 0.12 },
    texture: { size: 1024, seenFraction: 0.8505 },
    frames: { video: 1976, sampled: 396, kept: 193 },
    cameras: { registered: 193, total: 193, points: 73_744, reprojectionErrorPx: 0.698 },
    carve: { views: 193, grid: [134, 160, 107], voxels: 488_434 },
    meshSeconds: 24.8,
  } satisfies ScanMetrics as ScanMetrics,
};
