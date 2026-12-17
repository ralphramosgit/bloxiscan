"use client";

import { Check, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Arrow } from "@/components/Glyphs";
import type { StageStatus } from "@/lib/api";
import { bytes, clock, fixed } from "@/lib/format";
import { STAGES, stageLabel } from "@/lib/stages";
import type { Phase } from "@/lib/useScan";
import styles from "./ScanProgress.module.css";

type ActivePhase = Extract<Phase, { kind: "uploading" | "processing" | "failed" }>;

interface Props {
  className?: string;
  phase: ActivePhase;
  startedAt: number | null;
  onCancel: () => void;
  onRetry: () => void;
}

function useElapsed(startedAt: number | null, running: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  return startedAt ? (now - startedAt) / 1000 : 0;
}

function StageGlyph({ state }: { state: StageStatus["state"] }) {
  if (state === "done") return <Check size={14} strokeWidth={2.5} className={styles.glyphDone} aria-hidden="true" />;
  if (state === "failed") return <X size={14} strokeWidth={2.5} className={styles.glyphFailed} aria-hidden="true" />;
  return <span className={state === "running" ? styles.spinner : styles.waiting} aria-hidden="true" />;
}

const STATE_WORD: Record<StageStatus["state"], string> = {
  waiting: "waiting",
  running: "running",
  done: "done",
  failed: "failed",
};

export function ScanProgress({ className = "", phase, startedAt, onCancel, onRetry }: Props) {
  const running = phase.kind !== "failed";
  const elapsed = useElapsed(startedAt, running);

  const reported = phase.kind === "processing" ? phase.job.stages : phase.kind === "failed" ? phase.job?.stages : undefined;
  const stages: StageStatus[] = STAGES.map(({ id }) => reported?.find((s) => s.id === id) ?? { id, state: "waiting" });
  const doneCount = stages.filter((s) => s.state === "done").length;
  const current = stages.find((s) => s.state === "running" || s.state === "failed");

  let title = "Uploading the video";
  let meta = "";
  let fraction = 0;
  if (phase.kind === "uploading") {
    fraction = phase.total ? phase.loaded / phase.total : 0;
    meta = `${Math.round(fraction * 100)}% · ${bytes(phase.loaded)} of ${bytes(phase.total)}`;
  } else if (phase.kind === "processing") {
    title = "Building the mesh";
    fraction = (doneCount + (current?.progress ?? 0)) / STAGES.length;
    meta = `Step ${Math.min(doneCount + 1, STAGES.length)} of ${STAGES.length} · ${clock(elapsed)}`;
  } else {
    title = "The scan stopped";
    meta = current ? `At step ${STAGES.findIndex((s) => s.id === current.id) + 1}: ${stageLabel(current.id)}` : "Before processing began";
  }

  return (
    <section className={`panel ${styles.panel} ${className}`} aria-labelledby="progress-h" data-kind={phase.kind}>
      <div className={styles.head}>
        <h2 id="progress-h" tabIndex={-1}>{title}</h2>
        <p className={`${styles.meta} mono`}>{meta}</p>
      </div>

      {phase.kind !== "failed" && (
        <div
          className={styles.track}
          role="progressbar"
          aria-labelledby="progress-h"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(fraction * 100)}
        >
          <span className={styles.fill} style={{ transform: `scaleX(${fraction})` }} />
        </div>
      )}

      {phase.kind === "failed" && (
        <div className={styles.error} role="alert">
          <p>{phase.message}</p>
        </div>
      )}

      <ol className={styles.stages} aria-label="Pipeline steps">
        {stages.map((s) => (
          <li key={s.id} data-state={s.state}>
            <StageGlyph state={s.state} />
            <div className={styles.stageText}>
              <span className={styles.stageLabel}>
                {stageLabel(s.id)}
                <span className="visually-hidden">, {STATE_WORD[s.state]}</span>
              </span>
              {s.detail && <span className={styles.detail}>{s.detail}</span>}
            </div>
            <span className={`${styles.seconds} mono`}>
              {s.state === "done" || s.state === "failed"
                ? `${fixed(s.seconds ?? 0, 1)} s`
                : s.state === "running" && s.progress !== undefined
                  ? `${Math.round(s.progress * 100)}%`
                  : ""}
            </span>
          </li>
        ))}
      </ol>

      <div className={styles.foot}>
        {phase.kind === "failed" ? (
          <>
            <button type="button" className="btn btn--primary" onClick={onRetry}>
              Choose another video
              <Arrow />
            </button>
            {phase.job && (
              <Link className="btn btn--secondary" href={`/results/object/?id=${phase.job.id}`}>
                See the steps it got through
                <Arrow />
              </Link>
            )}
          </>
        ) : (
          <button type="button" className="btn btn--secondary" onClick={onCancel}>
            Cancel scan
          </button>
        )}
      </div>
    </section>
  );
}
