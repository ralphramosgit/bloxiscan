"use client";

import { Check, Copy, Download, FileJson } from "lucide-react";
import { useState } from "react";
import { Arrow, RobloxMark } from "@/components/Glyphs";
import type { ScanResult } from "@/lib/api";
import { bytes, fixed, int, percent, sizeCm, sizeStuds } from "@/lib/format";
import { recordCsv, recordJson } from "@/lib/record";
import { RobloxExport } from "./RobloxExport";
import styles from "./ResultPanel.module.css";

interface Props {
  className?: string;
  result: ScanResult;
  jobId: string;
  onScanAnother: () => void;
}

function saveFile(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ResultPanel({ className = "", result, jobId, onScanAnother }: Props) {
  const [exportOpen, setExportOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const m = result.metrics;
  const file = `${result.name}.glb`;

  const scaleFrom =
    m.scale.mode === "marker"
      ? `from a ${fixed(m.scale.referenceM * 100, 1)} cm marker`
      : m.scale.mode === "height"
        ? `from a ${fixed(m.scale.referenceM * 100, 1)} cm height`
        : `default ${fixed(m.scale.referenceM * 100, 0)} cm height`;

  const metrics: { label: string; value: string; sub?: string }[] = [
    { label: "Triangles", value: int(m.triangles), sub: `from ${int(m.trianglesBeforeSimplify)}` },
    {
      label: "Watertight",
      value: m.watertight ? "Yes" : "No",
      sub: m.holesFilled ? `${m.holesFilled} holes filled` : "no holes filled",
    },
    { label: "Size", value: sizeCm(m.sizeM), sub: sizeStuds(m.sizeM) },
    { label: "Scale factor", value: fixed(m.scale.factor, 4), sub: scaleFrom },
    { label: "Texture", value: `${m.texture.size} px`, sub: `${percent(m.texture.seenFraction)} of the surface seen` },
    { label: "Frames kept", value: `${int(m.frames.kept)} of ${int(m.frames.sampled)}`, sub: `${int(m.frames.video)} in the video` },
    {
      label: "Cameras placed",
      value: `${int(m.cameras.registered)} of ${int(m.cameras.total)}`,
      sub: `${int(m.cameras.points)} points`,
    },
    { label: "Reprojection error", value: `${fixed(m.cameras.reprojectionErrorPx, 2)} px`, sub: "mean over all points" },
    ...(m.carve
      ? [{ label: "Carve grid", value: m.carve.grid.join(" × "), sub: `${int(m.carve.voxels)} voxels kept` }]
      : []),
    { label: "Mesh build", value: `${fixed(m.meshSeconds, 1)} s`, sub: "point cloud to GLB" },
  ];

  async function copyCsv() {
    const csv = recordCsv(result);
    try {
      await navigator.clipboard.writeText(csv);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      saveFile(`${result.name}-record.csv`, csv, "text/csv");
    }
  }

  return (
    <section className={`panel ${styles.panel} ${className}`} aria-labelledby="result-h">
      <div className={styles.head}>
        <h2 id="result-h" tabIndex={-1}>{file}</h2>
        <p className={`${styles.summary} mono`}>
          {int(m.triangles)} triangles · {sizeCm(m.sizeM)} · {bytes(result.glbBytes)}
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

      {exportOpen && <RobloxExport id="roblox-export" jobId={jobId} fileName={file} />}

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
            <button type="button" className="btn btn--secondary" onClick={copyCsv}>
              {copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
              {copied ? "Copied" : "Copy CSV row"}
            </button>
            <span className="visually-hidden" role="status">
              {copied ? "CSV row copied to the clipboard." : ""}
            </span>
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
      </div>
    </section>
  );
}
