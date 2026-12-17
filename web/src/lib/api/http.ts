/**
 * The client for the AWS backend. Endpoints (all JSON, relative to NEXT_PUBLIC_API_URL):
 *
 *   POST /scans                  { name, fileName, contentType, bytes, options }
 *                                -> { jobId, uploadUrl, uploadHeaders? }   uploadUrl: an S3 presigned PUT
 *   PUT  <uploadUrl>             the video bytes, straight to S3
 *   POST /scans/:id/start        -> 202, queues the pipeline
 *   GET  /scans                  -> ScanList: finished and failed scans, for the Results page
 *   GET  /scans/:id              -> ScanJob (types.ts)
 *   POST /scans/:id/cancel       -> 204
 *   GET  /roblox/config          -> { clientId }, null until the Roblox app is set up
 *   POST /scans/:id/roblox       { code, codeVerifier } -> RobloxUpload, or 202 { uploadId } while
 *                                Roblox works on it; then { uploadId } until it is done
 *
 * The frontend is a static export, so the API must allow CORS from its origin and the S3
 * bucket must allow PUT from it.
 */
import { ApiError } from "./types";
import type { CreateScanArgs, RobloxUpload, ScanApi, ScanJob, ScanList } from "./types";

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

    listScans: (signal) => call<ScanList>(base, "/scans", { signal }),

    async robloxClientId(signal) {
      return (await call<{ clientId: string | null }>(base, "/roblox/config", { signal })).clientId;
    },

    async exportToRoblox(jobId, grant, signal) {
      type Reply = ({ status: "done" } & RobloxUpload) | { status: "processing"; uploadId: string };
      const send = (body: object) =>
        call<Reply>(base, `/scans/${jobId}/roblox`, { method: "POST", body: JSON.stringify(body), signal });
      const giveUp = Date.now() + 3 * 60_000;
      let reply = await send(grant);
      while (reply.status === "processing") {
        if (Date.now() > giveUp) {
          throw new ApiError("Roblox is taking longer than usual. Check your inventory in a few minutes before trying again.");
        }
        await new Promise((r) => setTimeout(r, 1500));
        reply = await send({ uploadId: reply.uploadId });
      }
      return reply;
    },
  };
}
