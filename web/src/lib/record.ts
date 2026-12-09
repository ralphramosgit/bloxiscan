import type { ScanResult } from "./api/types";

/** One flat row per scan, for a results spreadsheet. */
export function recordRow(r: ScanResult): Record<string, string | number | boolean> {
  const m = r.metrics;
  return {
    name: r.name,
    triangles: m.triangles,
    triangles_before_simplify: m.trianglesBeforeSimplify,
    watertight: m.watertight,
    holes_filled: m.holesFilled,
    size_x_m: m.sizeM[0],
    size_y_m: m.sizeM[1],
    size_z_m: m.sizeM[2],
    scale_mode: m.scale.mode,
    scale_reference_m: m.scale.referenceM,
    scale_factor: m.scale.factor,
    texture_px: m.texture.size,
    texture_seen: m.texture.seenFraction,
    frames_video: m.frames.video,
    frames_sampled: m.frames.sampled,
    frames_kept: m.frames.kept,
    cameras_registered: m.cameras.registered,
    cameras_total: m.cameras.total,
    sparse_points: m.cameras.points,
    reprojection_error_px: m.cameras.reprojectionErrorPx,
    carve_voxels: m.carve?.voxels ?? "",
    mesh_seconds: m.meshSeconds,
    glb_bytes: r.glbBytes,
  };
}

const cell = (v: string | number | boolean) => {
  const s = String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** Header line and value line. */
export function recordCsv(r: ScanResult) {
  const row = recordRow(r);
  return `${Object.keys(row).join(",")}\n${Object.values(row).map(cell).join(",")}\n`;
}

export function recordJson(r: ScanResult) {
  return JSON.stringify({ name: r.name, glbBytes: r.glbBytes, ...r.metrics }, null, 2);
}
