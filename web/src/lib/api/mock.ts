/**
 * A backend stand-in that runs in the browser. It replays the plush toy scan (lib/example.ts)
 * on a short timeline, so every screen can be built and checked before the AWS backend exists.
 */
import { EXAMPLE, EXAMPLE_STEPS } from "../example";
import { STAGES } from "../stages";
import { ApiError } from "./types";
import type { CreateScanArgs, ScanApi, ScanJob, ScanOptions, ScanSummary, StageId, StageStatus } from "./types";

/** What each stage reports when it finishes, from the recorded run. */
const DETAILS: Record<StageId, string> = {
  frames: "193 of 396 sampled frames kept",
  cameras: "193 of 193 frames placed, 73,744 points",
  masks: "193 outlines traced",
  isolate: "Table under 41% of points, 14,793 left on the object",
  mesh: "488,434 voxels carved, 93,760 triangles",
  simplify: "20,000 triangles, watertight",
  texture: "1024 × 1024, 85% of the surface seen",
  export: "1.2 MB",
};

/** Mock timeline in ms; the real pipeline takes minutes. */
const DURATIONS: Record<StageId, number> = {
  frames: 1800,
  cameras: 3200,
  masks: 1400,
  isolate: 700,
  mesh: 1800,
  simplify: 1100,
  texture: 1600,
  export: 500,
};

interface MockJob {
  startedAt: number;
  options: ScanOptions;
  cancelled: boolean;
}

const jobs = new Map<string, MockJob>();

const wait = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });

function stagesAt(elapsedMs: number, failAt?: StageId): { stages: StageStatus[]; finished: boolean } {
  let t = elapsedMs;
  let finished = true;
  const stages = STAGES.map(({ id }): StageStatus => {
    const d = DURATIONS[id];
    if (!finished) return { id, state: "waiting" };
    if (failAt === id) {
      finished = false;
      return { id, state: "failed", seconds: d / 1000 };
    }
    if (t >= d) {
      t -= d;
      return { id, state: "done", seconds: d / 1000, detail: DETAILS[id] };
    }
    finished = false;
    const s = { id, state: "running" as const, progress: t / d, seconds: t / 1000 };
    t = 0;
    return s;
  });
  return { stages, finished };
}

function resultFor(options: ScanOptions) {
  return {
    name: options.name || EXAMPLE.name,
    glbUrl: EXAMPLE.glb.url,
    glbBytes: EXAMPLE.glb.bytes,
    metrics: EXAMPLE.metrics,
  };
}

const SECONDS = Object.values(DURATIONS).reduce((a, b) => a + b, 0) / 1000;

/** A finished scan's row in the results table. */
const summaryFor = (id: string, name: string, createdAt: number, options?: ScanOptions): ScanSummary => ({
  id,
  name,
  status: "done",
  createdAt,
  seconds: SECONDS,
  metrics: EXAMPLE.metrics,
  measured: options?.measured,
  thumbUrl: "/example/steps/thumb.jpg",
});

export const mockApi: ScanApi = {
  mode: "mock",
  pollMs: 400,

  async createScan({ file, options, onUploadProgress, signal }: CreateScanArgs) {
    const total = file.size || 1;
    const ms = Math.min(4000, Math.max(1500, total / 60_000));
    const steps = 30;
    for (let i = 1; i <= steps; i++) {
      await wait(ms / steps, signal);
      onUploadProgress(Math.round((total * i) / steps), total);
    }
    const id = `mock-${Date.now().toString(36)}`;
    jobs.set(id, { startedAt: Date.now(), options, cancelled: false });
    return id;
  },

  async getScan(jobId) {
    const job = jobs.get(jobId);
    if (!job) {
      // a folder opened from the Results page
      const scan = (await this.listScans()).scans.find((s) => s.id === jobId);
      if (!scan) throw new ApiError("Scan not found", 404);
      const stages = stagesAt(scan.metrics ? Infinity : DURATIONS.frames + 1000, "masks").stages;
      if (scan.error) return { id: jobId, status: "failed", stages, error: scan.error, scan, steps: EXAMPLE_STEPS.slice(0, 5) };
      const result = { name: scan.name, glbUrl: EXAMPLE.glb.url, glbBytes: EXAMPLE.glb.bytes, metrics: EXAMPLE.metrics };
      return { id: jobId, status: "done", stages, result, scan, steps: EXAMPLE_STEPS };
    }
    const { stages, finished } = stagesAt(Date.now() - job.startedAt);
    if (job.cancelled) return { id: jobId, status: "cancelled", stages };
    if (!finished) return { id: jobId, status: "processing", stages };
    const result = resultFor(job.options);
    const scan = summaryFor(jobId, result.name, Math.floor(job.startedAt / 1000), job.options);
    return { id: jobId, status: "done", stages, result, scan, steps: EXAMPLE_STEPS };
  },

  async cancelScan(jobId) {
    const job = jobs.get(jobId);
    if (job) job.cancelled = true;
  },

  async listScans() {
    const now = Math.floor(Date.now() / 1000);
    const ran = [...jobs].filter(([, j]) => !j.cancelled && stagesAt(Date.now() - j.startedAt).finished);
    return {
      scans: [
        summaryFor("mock-example-1", EXAMPLE.name, now - 90_000),
        summaryFor("mock-example-2", EXAMPLE.name, now - 7200),
        {
          id: "mock-example-failed",
          name: "example_failed_scan",
          status: "failed",
          createdAt: now - 3600,
          seconds: 41.2,
          error: {
            stage: "masks",
            message:
              "The object was found in only 31 of 98 frames. Film it on a plain table with nothing else around it, then upload the new video.",
          },
        },
        ...ran.map(([id, j]) => summaryFor(id, resultFor(j.options).name, Math.floor(j.startedAt / 1000), j.options)),
      ],
      today: { used: 2, limit: 30, resetsAt: now + 6 * 3600 },
    };
  },

  async robloxClientId() {
    return null;
  },

  async exportToRoblox() {
    throw new ApiError("Uploading to Roblox needs the scan backend.");
  },
};

/**
 * A fixed job for each screen, so a screen can be opened directly while designing:
 * /?preview=processing, /?preview=done, /?preview=failed. Mock mode only.
 */
export function previewJob(kind: "processing" | "done" | "failed", options: ScanOptions): ScanJob {
  if (kind === "done") {
    const scan = summaryFor("mock-example-2", options.name, Math.floor(Date.now() / 1000), options);
    return { id: "mock-example-2", status: "done", stages: stagesAt(Infinity).stages, result: resultFor(options), scan };
  }
  if (kind === "failed") {
    return {
      id: "preview",
      status: "failed",
      stages: stagesAt(DURATIONS.frames + 1000, "cameras").stages,
      error: {
        stage: "cameras",
        message:
          "COLMAP placed 41 of 190 frames, too few to build a shape. Film a slower circle with the whole object in view, then upload the new video.",
      },
    };
  }
  const elapsed = DURATIONS.frames + DURATIONS.cameras + DURATIONS.masks + DURATIONS.isolate * 0.5;
  return { id: "preview", status: "processing", stages: stagesAt(elapsed).stages };
}
