"use client";

import { Download, FileJson, FolderDown } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CopyRows } from "@/components/CopyRows";
import { Arrow, RobloxMark } from "@/components/Glyphs";
import type { ScanJob, ScanResult } from "@/lib/api";
import { bytes, dimensions, int, sizeCm } from "@/lib/format";
import { metricList } from "@/lib/metrics";
import { recordJson, saveFile } from "@/lib/record";
import { RobloxExport } from "./RobloxExport";
import styles from "./ResultPanel.module.css";

interface Props {
  className?: string;
  result: ScanResult;
  job: ScanJob;
  onScanAnother: () => void;
}

export function ResultPanel({ className = "", result, job, onScanAnother }: Props) {
  const [exportOpen, setExportOpen] = useState(false);
  const m = result.metrics;
  const size = dimensions(m);
  const file = `${result.name}.glb`;

  const metrics = metricList(m, job.scan?.measured);

  return (
    <section className={`panel ${styles.panel} ${className}`} aria-labelledby="result-h">
      <div className={styles.head}>
        <h2 id="result-h" tabIndex={-1}>{file}</h2>
        <p className={`${styles.summary} mono`}>
          {int(m.triangles)} triangles · {sizeCm(size)} · {bytes(result.glbBytes)}
        </p>
      </div>

      <div className={styles.actions}>
        <a className="btn btn--primary" href={result.glbUrl} download={file}>
          <Download size={18} aria-hidden="true" />
          Download GLB
        </a>
        <button
          type="button"
          className="btn btn--secondary"
          aria-expanded={exportOpen}
          aria-controls="roblox-export"
          onClick={() => setExportOpen((o) => !o)}
        >
          <RobloxMark size={16} />
          Export to Roblox
        </button>
      </div>

      {job.scan?.zip && (
        <div className={styles.folder}>
          <p>Every step of this scan is saved, with pictures before and after.</p>
          <div className={styles.folderActions}>
            <Link className="btn btn--secondary" href={`/results/object/?id=${job.id}`}>
              Open its folder
              <Arrow />
            </Link>
            <a className="btn btn--secondary" href={job.scan.zip.url} download>
              <FolderDown size={16} aria-hidden="true" />
              Download all, {bytes(job.scan.zip.bytes)}
            </a>
          </div>
        </div>
      )}

      {exportOpen && <RobloxExport id="roblox-export" jobId={job.id} fileName={file} />}

      <div className={styles.record}>
        <div className={styles.recordHead}>
          <h3>Scan record</h3>
          <div className={styles.recordActions}>
            <button
              type="button"
              className="btn btn--secondary"
              onClick={() => saveFile(`${result.name}-stats.json`, recordJson(result), "application/json")}
            >
              <FileJson size={16} aria-hidden="true" />
              Save JSON
            </button>
            {job.scan && <CopyRows scans={[job.scan]} label="Copy sheet row" />}
          </div>
        </div>
        <dl className={styles.metrics}>
          {metrics.map((x) => (
            <div key={x.label}>
              <dt>{x.label}</dt>
              <dd className="mono">{x.value}</dd>
              {x.sub && <dd className={styles.sub}>{x.sub}</dd>}
            </div>
          ))}
        </dl>
      </div>

      <div className={styles.another}>
        <button type="button" className="btn btn--secondary" onClick={onScanAnother}>
          Scan another object
          <Arrow />
        </button>
        <Link className="btn btn--secondary" href="/results/">
          All results
          <Arrow />
        </Link>
      </div>
    </section>
  );
}
