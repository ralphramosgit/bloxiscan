import type { StageId } from "./api/types";

export interface StageInfo {
  id: StageId;
  /** What the user sees while it runs. */
  label: string;
  /** Where it lives in the pipeline, for the info page. */
  source: string;
}

/** The pipeline in order. The backend reports these ids. */
export const STAGES: readonly StageInfo[] = [
  { id: "frames", label: "Picking sharp frames", source: "scripts/extract_frames.py, bloxiscan/blur.py" },
  { id: "cameras", label: "Solving camera positions", source: "COLMAP, bloxiscan/colmap_io.py" },
  { id: "masks", label: "Tracing the object's outline", source: "scripts/make_masks.swift" },
  { id: "isolate", label: "Cutting it off the table", source: "bloxiscan/geometry.py, bloxiscan/isolate.py" },
  { id: "mesh", label: "Carving the shape", source: "bloxiscan/carve.py, Poisson reconstruction" },
  { id: "simplify", label: "Reducing to the triangle limit", source: "bloxiscan/qem.py, bloxiscan/meshops.py" },
  { id: "texture", label: "Painting the texture", source: "bloxiscan/texture.py" },
  { id: "export", label: "Saving the model and pictures", source: "scripts/make_mesh.py, bloxiscan/steps.py" },
];

export const stageLabel = (id: StageId) => STAGES.find((s) => s.id === id)?.label ?? id;
