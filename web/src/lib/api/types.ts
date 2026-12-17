/**
 * The contract between this frontend and the scan backend.
 *
 * The backend runs the Python pipeline in this repo (scripts/extract_frames.py,
 * COLMAP, scripts/make_masks.swift, scripts/make_mesh.py) and reports progress per stage.
 * Field names follow out/<object>/stats.json where they come from it.
 */

/** How the model gets its real-world size. */
export type ScaleInput =
  | { mode: "height"; heightM: number } // make_mesh.py --real-height
  | { mode: "marker"; markerSideM: number } // aruco_scale.py --length
  | { mode: "default"; heightM: number }; // no measurement: a fixed height

export interface ScanOptions {
  /** Used for file names: <name>.glb */
  name: string;
  scale: ScaleInput;
  /** make_mesh.py --target; Roblox accepts at most 20,000 triangles per mesh. */
  triangleBudget: number;
  /** make_mesh.py --texture-size */
  textureSize: 512 | 1024;
}

export type StageId =
  | "frames"
  | "cameras"
  | "masks"
  | "isolate"
  | "mesh"
  | "simplify"
  | "texture"
  | "export";

export type StageState = "waiting" | "running" | "done" | "failed";

export interface StageStatus {
  id: StageId;
  state: StageState;
  /** 0..1 within the stage, when the backend knows it. */
  progress?: number;
  /** Seconds the stage took (done) or has taken so far (running). */
  seconds?: number;
  /** One short line, e.g. "193 of 396 frames kept". */
  detail?: string;
}

export type JobStatus = "queued" | "processing" | "done" | "failed" | "cancelled";

export interface ScanJob {
  id: string;
  status: JobStatus;
  stages: StageStatus[];
  /** Set when status is "done". */
  result?: ScanResult;
  /** Set when status is "failed". */
  error?: { stage?: StageId; message: string };
}

export interface ScanMetrics {
  triangles: number;
  trianglesBeforeSimplify: number;
  watertight: boolean;
  holesFilled: number;
  /** Bounding box in metres, x (width), y (height, up), z (depth). */
  sizeM: [number, number, number];
  scale: {
    mode: ScaleInput["mode"];
    /** COLMAP units -> metres. */
    factor: number;
    /** The measured height or marker side the factor came from. */
    referenceM: number;
  };
  texture: { size: number; seenFraction: number };
  frames: { video: number; sampled: number; kept: number };
  cameras: { registered: number; total: number; points: number; reprojectionErrorPx: number };
  carve?: { views: number; grid: [number, number, number]; voxels: number };
  /** make_mesh.py wall time. */
  meshSeconds: number;
}

export interface ScanResult {
  name: string;
  glbUrl: string;
  glbBytes: number;
  metrics: ScanMetrics;
}

/** What signing in with Roblox gives the site: a one-time code, and the secret half of its PKCE pair. */
export interface RobloxGrant {
  code: string;
  codeVerifier: string;
}

export interface RobloxUpload {
  assetId: string;
  /** Creator Hub page for the asset. */
  url: string;
  /** Roblox checks every upload: "Approved", "Reviewing" or "Rejected", when it says. */
  moderation?: string | null;
}

export interface CreateScanArgs {
  file: File;
  options: ScanOptions;
  onUploadProgress: (loaded: number, total: number) => void;
  signal: AbortSignal;
}

export interface ScanApi {
  /** "mock" replays a recorded scan in the browser; "http" talks to the backend. */
  readonly mode: "mock" | "http";
  /** How often the UI polls getScan, in ms. */
  readonly pollMs: number;
  /** Uploads the video and starts processing. Resolves with the job id. */
  createScan(args: CreateScanArgs): Promise<string>;
  getScan(jobId: string, signal?: AbortSignal): Promise<ScanJob>;
  cancelScan(jobId: string): Promise<void>;
  /** The Roblox app's public client ID, or null while the backend has none. */
  robloxClientId(signal?: AbortSignal): Promise<string | null>;
  /** Uploads the finished GLB to the signed-in visitor's Roblox inventory. */
  exportToRoblox(jobId: string, grant: RobloxGrant, signal?: AbortSignal): Promise<RobloxUpload>;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
