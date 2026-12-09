/**
 * The client for the AWS backend. Endpoints (all JSON, relative to NEXT_PUBLIC_API_URL):
 *
 *   POST /scans                  { name, fileName, contentType, bytes, options }
 *                                -> { jobId, uploadUrl, uploadHeaders? }   uploadUrl: an S3 presigned PUT
 *   PUT  <uploadUrl>             the video bytes, straight to S3
 *   POST /scans/:id/start        -> 202, queues the pipeline
 *   GET  /scans/:id              -> ScanJob (types.ts)
 *   POST /scans/:id/cancel       -> 204
 *   POST /scans/:id/roblox       -> RobloxUpload, via Roblox Open Cloud
 *
 * The frontend is a static export, so the API must allow CORS from its origin and the S3
 * bucket must allow PUT from it.
 */
import { ApiError } from "./types";
import type { CreateScanArgs, RobloxUpload, ScanApi, ScanJob } from "./types";

async function call<T>(base: string, path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${base}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init.headers },
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.message === "string") message = body.message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, res.status);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

/** fetch() cannot report upload progress; XMLHttpRequest can. */
function put(url: string, file: File, headers: Record<string, string>, args: CreateScanArgs) {
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) args.onUploadProgress(e.loaded, e.total);
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ApiError(`Upload failed: ${xhr.status}`, xhr.status));
    xhr.onerror = () => reject(new ApiError("Upload failed: the connection dropped"));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    args.signal.addEventListener("abort", () => xhr.abort());
    xhr.send(file);
  });
}

export function createHttpApi(base: string): ScanApi {
  return {
    mode: "http",
    pollMs: 2000,

    async createScan(args) {
      const { file, options, signal } = args;
      const contentType = file.type || "video/quicktime";
      const { jobId, uploadUrl, uploadHeaders } = await call<{
        jobId: string;
        uploadUrl: string;
        uploadHeaders?: Record<string, string>;
      }>(base, "/scans", {
        method: "POST",
        signal,
        body: JSON.stringify({ name: options.name, fileName: file.name, contentType, bytes: file.size, options }),
      });
      await put(uploadUrl, file, { "Content-Type": contentType, ...uploadHeaders }, args);
      await call(base, `/scans/${jobId}/start`, { method: "POST", signal });
      return jobId;
    },

    getScan: (jobId, signal) => call<ScanJob>(base, `/scans/${jobId}`, { signal }),

    async cancelScan(jobId) {
      await call(base, `/scans/${jobId}/cancel`, { method: "POST" });
    },

    exportToRoblox: (jobId) => call<RobloxUpload>(base, `/scans/${jobId}/roblox`, { method: "POST" }),
  };
}
