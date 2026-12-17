"use client";

import { Download, Folder, FolderDown, RotateCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CopyRows } from "@/components/CopyRows";
import { Arrow } from "@/components/Glyphs";
import { api, type ScanList, type ScanSummary } from "@/lib/api";
import { bytes, dimensions, fixed, int, signedPercent, sizeCm } from "@/lib/format";
import { sizeErrors } from "@/lib/metrics";
import { csvFile, saveFile, stamp } from "@/lib/record";
import { stageLabel } from "@/lib/stages";
import styles from "./Results.module.css";

const COLUMNS = [
  "Object",
  "Files",
  "Width × height × depth",
  "Width, depth error",
  "Outline error, overlap",
  "Color match",
  "Frames kept",
  "Cameras placed",
  "Reprojection error",
  "Triangles",
  "Watertight",
  "Time",
];

const folderOf = (s: ScanSummary) => `/results/object/?id=${s.id}`;

function Thumb({ scan, size }: { scan: ScanSummary; size: number }) {
  return scan.thumbUrl ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img className={styles.thumb} src={scan.thumbUrl} alt="" width={size} height={size} loading="lazy" />
  ) : (
    <span className={styles.thumb} style={{ width: size, height: size }} aria-hidden="true">
      <Folder size={Math.round(size / 3)} />
    </span>
  );
}

function Row({ scan }: { scan: ScanSummary }) {
  const m = scan.metrics;
  const errors = sizeErrors(m, scan.measured);
  const none = <span className={styles.none}>–</span>;
  return (
    <tr>
      <th scope="row">
        <Link href={folderOf(scan)} className={styles.object}>
          <Thumb scan={scan} size={48} />
          <span>
            <span className={styles.name}>{scan.name}</span>
            <span className={`${styles.when} mono`}>{stamp(scan.createdAt)}</span>
          </span>
        </Link>
      </th>
      <td className={styles.files}>
        {scan.zip ? (
          <a className={`btn btn--secondary ${styles.zip}`} href={scan.zip.url} download title={scan.zip.url.split("?")[0].split("/").pop()}>
            <FolderDown size={16} aria-hidden="true" />
            {bytes(scan.zip.bytes)}
            <span className="visually-hidden">, all files of {scan.name}</span>
          </a>
        ) : (
          none
        )}
      </td>
      {m ? (
        <>
          <td>{sizeCm(dimensions(m))}</td>
          <td>{errors ? `${signedPercent(errors.width)}, ${signedPercent(errors.depth)}` : none}</td>
          <td>{m.score ? `${fixed(m.score.outlineMm, 1)} mm, ${fixed(m.score.iou * 100, 0)}%` : none}</td>
          <td>{m.score ? `${fixed(m.score.psnrDb, 1)} dB` : none}</td>
          <td>
            {int(m.frames.kept)} of {int(m.frames.sampled)}
          </td>
          <td>
            {int(m.cameras.registered)} of {int(m.cameras.total)}
          </td>
          <td>{fixed(m.cameras.reprojectionErrorPx, 2)} px</td>
          <td>
            {int(m.trianglesBeforeSimplify)} → {int(m.triangles)}
          </td>
          <td>{m.watertight ? "Yes" : "No"}</td>
          <td>{Math.round(scan.seconds)} s</td>
        </>
      ) : (
        <td colSpan={COLUMNS.length - 2} className={styles.failed}>
          <strong>Failed{scan.error?.stage ? ` at “${stageLabel(scan.error.stage)}”` : ""}.</strong> {scan.error?.message}
        </td>
      )}
    </tr>
  );
}

/** One card per object name; it opens the newest scan, which lists the others. */
function Folders({ scans }: { scans: ScanSummary[] }) {
  const byName = new Map<string, ScanSummary[]>();
  for (const s of scans) byName.set(s.name, [...(byName.get(s.name) ?? []), s]);
  return (
    <section className={styles.folders} aria-labelledby="folders-h">
      <h2 id="folders-h">Object folders</h2>
      <p className={styles.foldersLead}>
        Each folder has pictures before and after every step, the 3D model, the numbers, and a zip of everything.
      </p>
      <ul className={styles.grid}>
        {[...byName].map(([name, all]) => {
          const pictured = all.find((s) => s.thumbUrl) ?? all[0];
          return (
            <li key={name}>
              <Link href={folderOf(all[0])} className={`panel ${styles.card}`}>
                <Thumb scan={pictured} size={80} />
                <span className={styles.cardText}>
                  <span className={styles.cardName}>
                    <Folder size={16} aria-hidden="true" />
                    {name}
                  </span>
                  <span className={styles.cardMeta}>
                    {all.length} {all.length === 1 ? "scan" : "scans"}, last on {stamp(all[0].createdAt).slice(0, 10)}
                  </span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function Results() {
  const [list, setList] = useState<ScanList | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .listScans(ctrl.signal)
      .then((l) => {
        setList(l);
        setError(false);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setError(true);
      });
    return () => ctrl.abort();
  }, [attempt]);

  const scans = list ? [...list.scans].reverse() : [];
  const scored = scans.some((s) => s.metrics?.score);

  return (
    <>
      <header className={styles.head} data-enter>
        <h1>Results</h1>
        <p className={styles.lead}>
          Every object scanned here, with the numbers each step of the pipeline measured. The table fills itself in when a
          scan finishes or fails.
        </p>
      </header>

      <section className={`panel ${styles.panel}`} aria-label="All scans">
        {error && (
          <div className={styles.message} role="alert">
            <p>The results didn&rsquo;t load.</p>
            <button type="button" className="btn btn--secondary" onClick={() => setAttempt((n) => n + 1)}>
              <RotateCw size={16} aria-hidden="true" />
              Try again
            </button>
          </div>
        )}
        {!error && !list && (
          <p className={styles.message} role="status">
            Loading the results
          </p>
        )}
        {!error && list && scans.length === 0 && (
          <div className={styles.message}>
            <p>No scans yet.</p>
            <Link className="btn btn--secondary" href="/">
              Start a scan
              <Arrow />
            </Link>
          </div>
        )}
        {!error && list && scans.length > 0 && (
          <>
            <div className={styles.bar}>
              <p className={styles.count}>
                {list.today.used} of {list.today.limit} scans used today. The count resets at{" "}
                {new Date(list.today.resetsAt * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}.
              </p>
              <div className={styles.actions}>
                <button
                  type="button"
                  className="btn btn--secondary"
                  onClick={() => saveFile("bloxiscan_dataResults.csv", csvFile(list.scans), "text/csv")}
                >
                  <Download size={16} aria-hidden="true" />
                  Download table (CSV)
                </button>
                <CopyRows scans={list.scans} label="Copy for a sheet" />
              </div>
            </div>
            <div className={styles.scroll} tabIndex={0} role="region" aria-label="Scan results table">
              <table className={styles.table}>
                <thead>
                  <tr>
                    {COLUMNS.map((c) => (
                      <th key={c} scope="col">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {scans.map((s) => (
                    <Row key={s.id} scan={s} />
                  ))}
                </tbody>
              </table>
            </div>
            {scored && (
              <p className={styles.note}>
                Outline error, overlap and color match compare the model with real video frames. One outline in
                eight is held back from building the model for this.
              </p>
            )}
          </>
        )}
      </section>

      {!error && scans.length > 0 && <Folders scans={scans} />}
    </>
  );
}
