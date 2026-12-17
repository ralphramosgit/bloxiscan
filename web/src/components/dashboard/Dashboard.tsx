"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { previewJob } from "@/lib/api/mock";
import { EXAMPLE } from "@/lib/example";
import { useScan } from "@/lib/useScan";
import { emptyDraft, type Draft, type Submitted } from "./draft";
import { ExampleScan } from "./ExampleScan";
import { ModelPreview } from "./ModelPreview";
import { RecordingGuide } from "./RecordingGuide";
import { ResultPanel } from "./ResultPanel";
import { ScanDetails } from "./ScanDetails";
import { ScanForm } from "./ScanForm";
import { ScanProgress } from "./ScanProgress";
import styles from "./Dashboard.module.css";

/** The plush toy video, shown in the design previews (?preview=...). */
const PREVIEW_SUBMITTED: Submitted = {
  fileName: EXAMPLE.video.fileName,
  bytes: EXAMPLE.video.bytes,
  meta: {
    duration: EXAMPLE.video.duration,
    width: EXAMPLE.video.width,
    height: EXAMPLE.video.height,
    thumb: EXAMPLE.video.poster,
  },
  options: { name: EXAMPLE.name, scale: { mode: "height", heightM: 0.12 }, triangleBudget: 20_000, textureSize: 1024 },
  scaleText: "Height, 12 cm",
};

export function Dashboard() {
  const scan = useScan();
  const { phase, show } = scan;
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [submitted, setSubmitted] = useState<Submitted | null>(null);

  // When the screen swaps, the control that was used goes away: move focus to the new
  // screen's heading so keyboard and screen-reader users land on it.
  const screen = phase.kind === "idle" ? "scan-h" : phase.kind === "done" ? "result-h" : "progress-h";
  const shown = useRef(screen);
  useEffect(() => {
    if (shown.current === screen) return;
    shown.current = screen;
    const heading = document.getElementById(screen);
    if (!heading) return;
    heading.focus({ preventScroll: true });
    // bring it into view when it sits under the sticky header or low on the screen
    // (on a phone the form comes after the guide and the example)
    const headerBottom = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0;
    const top = heading.getBoundingClientRect().top;
    if (top < headerBottom || top > window.innerHeight * 0.6) heading.scrollIntoView({ block: "start" });
  }, [screen]);

  // Mock mode only: open a screen directly with /?preview=uploading|processing|done|failed.
  useEffect(() => {
    if (api.mode !== "mock") return;
    const p = new URLSearchParams(window.location.search).get("preview");
    if (p !== "uploading" && p !== "processing" && p !== "done" && p !== "failed") return;
    // read after hydration on purpose: the static HTML is always the idle screen
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSubmitted(PREVIEW_SUBMITTED);
    if (p === "uploading") {
      show({ kind: "uploading", loaded: 45_191_000, total: PREVIEW_SUBMITTED.bytes });
      return;
    }
    const job = previewJob(p, PREVIEW_SUBMITTED.options);
    if (p === "done" && job.result) show({ kind: "done", job, result: job.result });
    else if (p === "failed") show({ kind: "failed", job, message: job.error!.message });
    else show({ kind: "processing", job });
  }, [show]);

  /**
   * Back to the form. A retry after a failed or cancelled scan is the same object, so its
   * name and height stay; a new object clears them, so a stale height never scales it.
   * The size method, marker side and mesh settings carry over in both cases.
   */
  const startOver = (next: "same-object" | "new-object") => {
    scan.reset();
    setSubmitted(null);
    setDraft((d) =>
      next === "same-object" ? { ...d, file: null, meta: null } : { ...d, file: null, meta: null, name: "", height: "", width: "", depth: "" },
    );
  };

  return (
    <div className={styles.board} data-phase={phase.kind}>
      {phase.kind === "idle" && (
        <>
          <RecordingGuide className={styles.side} />
          <ExampleScan className={styles.wide} />
          <ScanForm
            className={`${styles.main} ${styles.swap}`}
            draft={draft}
            onChange={setDraft}
            onStart={(file, options, scaleText) => {
              setSubmitted({ fileName: file.name, bytes: file.size, meta: draft.meta, options, scaleText });
              scan.start(file, options);
            }}
          />
        </>
      )}

      {(phase.kind === "uploading" || phase.kind === "processing" || phase.kind === "failed") && (
        <>
          <ScanProgress
            className={`${styles.main} ${styles.swap}`}
            phase={phase}
            startedAt={scan.startedAt}
            onCancel={scan.cancel}
            onRetry={() => startOver("same-object")}
          />
          {submitted && <ScanDetails className={styles.side} submitted={submitted} />}
        </>
      )}

      {phase.kind === "done" && (
        <>
          <ModelPreview className={`${styles.main} ${styles.swap}`} src={phase.result.glbUrl} name={phase.result.name} />
          <ResultPanel
            className={`${styles.side} ${styles.swap}`}
            result={phase.result}
            job={phase.job}
            onScanAnother={() => startOver("new-object")}
          />
        </>
      )}
    </div>
  );
}
