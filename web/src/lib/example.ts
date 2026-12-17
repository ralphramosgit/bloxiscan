import type { ScanMetrics, StepPicture } from "./api/types";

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
    footprintM: [0.131, 0.145],
    scale: { mode: "height", factor: 0.09948, referenceM: 0.12 },
    texture: { size: 1024, seenFraction: 0.8505 },
    frames: { video: 1976, sampled: 396, kept: 193 },
    cameras: { registered: 193, total: 193, points: 73_744, reprojectionErrorPx: 0.698 },
    carve: { views: 193, grid: [134, 160, 107], voxels: 488_434 },
    meshSeconds: 24.8,
  } satisfies ScanMetrics as ScanMetrics,
};

/**
 * Step pictures for the mock backend: a 70-frame run of data/plush_toy.mov through the AWS worker's
 * code (backend/worker/run_scan.py --local), drawn by bloxiscan/steps.py. Its counts differ from
 * EXAMPLE.metrics, which are the 193-frame run.
 */
export const EXAMPLE_STEPS: StepPicture[] = [
  {
    id: "sharp_frames",
    title: "Sharp frames",
    caption:
      "142 frames were sampled from the video and 70 kept. Each frame is scored by the variance of its Laplacian, which is high when edges are crisp. The sharper frame of each pair stays.",
    url: "/example/steps/01_sharp_frames.jpg",
  },
  {
    id: "features",
    title: "Features",
    caption:
      "COLMAP looks for SIFT features: spots it can recognize again from another angle. A circle's size is the feature's scale. The frames have 2,870 each on average.",
    url: "/example/steps/02_features.jpg",
  },
  {
    id: "matches",
    title: "Matches",
    caption:
      "Features are paired up by how they look, which gets some wrong. RANSAC then keeps the pairs that one camera movement can explain: 664 of 715 here. 338 pairs of frames were linked this way. A sample of the lines is drawn.",
    url: "/example/steps/03_matches.jpg",
  },
  {
    id: "cameras",
    title: "Camera positions",
    caption:
      "Structure from motion works out where the phone was for each of the 69 frames and, from the same matches, where 11,325 points of the scene are. Blue is the path of the phone.",
    url: "/example/steps/04_cameras.jpg",
  },
  {
    id: "outlines",
    title: "Outlines",
    caption:
      "A segmentation network (IS-Net) marks the object in 69 frames, shown in green. Everything after this step trusts these outlines: a hole or thin part they miss is gone for good.",
    url: "/example/steps/05_outlines.jpg",
  },
  {
    id: "table_removed",
    title: "Table removed",
    caption:
      "RANSAC finds the flat surface that most points lie on (27% of them): the table. Points on or below it are removed, which leaves 6,575. They show where the object stands, and the table shows which way is up; the shape itself comes from the outlines in the next step.",
    url: "/example/steps/06_table_removed.jpg",
  },
  {
    id: "carving",
    title: "Carving",
    caption:
      "Space carving starts from a solid block of voxels and cuts away every voxel that falls outside the outlines. More outlines cut closer to the real shape. The full run used 60 outlines on a 160 x 139 x 107 grid and kept 497,371 voxels. Dents that no outline shows stay filled.",
    url: "/example/steps/07_carving.jpg",
  },
  {
    id: "triangles",
    title: "Fewer triangles",
    caption:
      "Quadric edge collapse removes the triangles that change the shape least, from 104,084 down to 20,000, so Roblox accepts the model (its limit is 20,000). The mesh is closed, with no holes.",
    url: "/example/steps/08_triangles.jpg",
  },
  {
    id: "texture",
    title: "Texture",
    caption:
      "Every spot on the model takes its color from the frames that see it, mostly the ones looking straight at it. The 60 frames used cover 84% of the surface; the rest, usually the bottom, copies its neighbours.",
    url: "/example/steps/09_texture.jpg",
  },
  {
    id: "result",
    title: "Photo and model",
    caption:
      "The finished model next to video frames that were held back from building it. Typically its outline overlaps the real one by 94.3% and is 1.4 mm off.",
    url: "/example/steps/10_result.jpg",
  },
];
