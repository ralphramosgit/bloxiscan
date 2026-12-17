"use client";

import { ArrowLeft, Download, FolderDown, RotateCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ModelPreview } from "@/components/dashboard/ModelPreview";
import { api, type ScanJob, type ScanSummary } from "@/lib/api";
import { bytes } from "@/lib/format";
import { metricList } from "@/lib/metrics";
import { stamp } from "@/lib/record";
import { stageLabel } from "@/lib/stages";
import styles from "./ObjectFolder.module.css";

/** Everything kept from one scan. The other scans of the same object are one click away. */
export function ObjectFolder() {
  const id = useSearchParams().get("id") ?? "";
  const [job, setJob] = useState<ScanJob | null>(null);
  const [others, setOthers] = useState<ScanSummary[]>([]);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .getScan(id, ctrl.signal)
      .then((j) => {
        setJob(j);
        setFailed(!j.scan);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setFailed(true);
      });
    // the history is an extra: the folder works without it
    api
      .listScans(ctrl.signal)
      .then((l) => setOthers([...l.scans].reverse()))
      .catch(() => {});
    return () => ctrl.abort();
  }, [id, attempt]);

  const back = (
    <Link className={`btn btn--secondary ${styles.back}`} href="/results/">
      <ArrowLeft size={16} aria-hidden="true" />
      All results
    </Link>
  );

  if (failed) {
    return (
      <div className={styles.page}>
        {back}
        <section className={`panel ${styles.message}`} role="alert">
          <p>This scan didn&rsquo;t load. It may have been removed, or the connection dropped.</p>
          <button type="button" className="btn btn--secondary" onClick={() => setAttempt((n) => n + 1)}>
            <RotateCw size={16} aria-hidden="true" />
            Try again
          </button>
        </section>
      </div>
    );
  }
  const scan = job?.id === id || api.mode === "mock" ? job?.scan : undefined;
  if (!job || !scan) {
    return (
      <div className={styles.page}>
        {back}
        <p className={`panel ${styles.message}`} role="status">
          Opening the folder
        </p>
      </div>
    );
  }

  const history = others.filter((s) => s.name === scan.name);
  const steps = job.steps ?? [];

  return (
    <div className={styles.page}>
      {back}
      <header className={styles.head}>
        <div>
          <h1>{scan.name}</h1>
          <p className={`${styles.when} mono`}>
            {stamp(scan.createdAt)} · {Math.round(scan.seconds)} s
          </p>
        </div>
        <div className={styles.actions}>
          {scan.zip && (
            <a className="btn btn--primary" href={scan.zip.url} download>
              <FolderDown size={18} aria-hidden="true" />
              Download all ({bytes(scan.zip.bytes)})
            </a>
          )}
          {job.result && (
            <a className="btn btn--secondary" href={job.result.glbUrl} download>
              <Download size={16} aria-hidden="true" />
              Model only
            </a>
          )}
        </div>
      </header>

      {history.length > 1 && (
        <nav className={styles.history} aria-label={`All scans of ${scan.name}`}>
          <span>{history.length} scans of this object</span>
          <ul>
            {history.map((s) => (
              <li key={s.id}>
                <Link
                  href={`/results/object/?id=${s.id}`}
                  className="mono"
                  aria-current={s.id === scan.id ? "page" : undefined}
                  data-failed={s.status === "failed" || undefined}
                >
                  {stamp(s.createdAt)}
                  {s.status === "failed" && ", failed"}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}

      {scan.error && (
        <p className={styles.error}>
          <strong>Failed{scan.error.stage ? ` at “${stageLabel(scan.error.stage)}”` : ""}.</strong> {scan.error.message}
        </p>
      )}

      {job.result && scan.metrics && (
        <div className={styles.overview}>
          <ModelPreview key={scan.id} src={job.result.glbUrl} name={scan.name} fill />
          <section className={`panel ${styles.numbers}`} aria-labelledby="numbers-h">
            <h2 id="numbers-h">Numbers</h2>
            <dl>
              {metricList(scan.metrics, scan.measured).map((x) => (
                <div key={x.label}>
                  <dt>{x.label}</dt>
                  <dd className="mono">{x.value}</dd>
                  {x.sub && <dd className={styles.sub}>{x.sub}</dd>}
                </div>
              ))}
            </dl>
          </section>
        </div>
      )}

      <section className={styles.steps} aria-labelledby="steps-h">
        <h2 id="steps-h">Step by step</h2>
        {steps.length === 0 && (
          <p className={styles.empty}>
            {scan.status === "failed"
              ? "No step pictures yet. They take a few seconds after a scan fails; reload the page."
              : "This scan ran before step pictures were saved. Scan the object again to get them."}
          </p>
        )}
        <ol>
          {steps.map((s, i) => (
            <li key={s.id} id={s.id} className={`panel ${styles.step}`}>
              <div className={styles.stepText}>
                <h3>
                  <span className="mono">{i + 1}</span>
                  {s.title}
                </h3>
                <p>{s.caption}</p>
              </div>
              <a href={s.url} target="_blank" rel="noreferrer" className={styles.picture} aria-label={`Open the ${s.title.toLowerCase()} picture full size`}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={s.url} alt={`${s.title}, before and after`} loading="lazy" />
              </a>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
