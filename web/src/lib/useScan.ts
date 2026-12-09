"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { ScanJob, ScanOptions, ScanResult } from "./api";

export type Phase =
  | { kind: "idle" }
  | { kind: "uploading"; loaded: number; total: number }
  | { kind: "processing"; job: ScanJob }
  | { kind: "done"; job: ScanJob; result: ScanResult }
  | { kind: "failed"; job?: ScanJob; message: string };

const isAbort = (e: unknown) => e instanceof DOMException && e.name === "AbortError";

/** Upload, then poll the job until it finishes. One scan at a time. */
export function useScan() {
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const abort = useRef<AbortController | null>(null);
  const jobId = useRef<string | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const start = useCallback(async (file: File, options: ScanOptions) => {
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    jobId.current = null;
    setStartedAt(Date.now());
    setPhase({ kind: "uploading", loaded: 0, total: file.size });

    try {
      const id = await api.createScan({
        file,
        options,
        signal: ctrl.signal,
        onUploadProgress: (loaded, total) => setPhase({ kind: "uploading", loaded, total }),
      });
      jobId.current = id;

      while (!ctrl.signal.aborted) {
        const job = await api.getScan(id, ctrl.signal);
        if (job.status === "done" && job.result) {
          setPhase({ kind: "done", job, result: job.result });
          return;
        }
        if (job.status === "failed") {
          setPhase({ kind: "failed", job, message: job.error?.message ?? "The scan stopped without a reason." });
          return;
        }
        if (job.status === "cancelled") {
          setPhase({ kind: "idle" });
          return;
        }
        setPhase({ kind: "processing", job });
        await new Promise((r) => setTimeout(r, api.pollMs));
      }
    } catch (e) {
      if (isAbort(e)) return;
      setPhase({ kind: "failed", message: e instanceof Error ? e.message : String(e) });
    }
  }, []);

  const cancel = useCallback(async () => {
    abort.current?.abort();
    if (jobId.current) await api.cancelScan(jobId.current).catch(() => {});
    jobId.current = null;
    setPhase({ kind: "idle" });
  }, []);

  const reset = useCallback(() => {
    abort.current?.abort();
    jobId.current = null;
    setStartedAt(null);
    setPhase({ kind: "idle" });
  }, []);

  /** Shows a fixed screen while designing (mock mode only). */
  const show = useCallback((p: Phase) => {
    setStartedAt(Date.now() - 42_000);
    jobId.current = p.kind === "done" ? p.job.id : null;
    setPhase(p);
  }, []);

  return { phase, startedAt, start, cancel, reset, show, jobId };
}
