import { Film } from "lucide-react";
import { bytes, duration, int } from "@/lib/format";
import type { Submitted } from "./draft";
import styles from "./ScanDetails.module.css";

/** What was sent: shown beside the progress so the user knows which scan is running. */
export function ScanDetails({ className = "", submitted }: { className?: string; submitted: Submitted }) {
  const { meta, options } = submitted;
  const rows: [string, string][] = [
    ["Video", submitted.fileName],
    ...(meta?.duration ? [["Length", duration(meta.duration)] as [string, string]] : []),
    ...(meta?.width && meta.height ? [["Resolution", `${meta.width} × ${meta.height}`] as [string, string]] : []),
    ["File size", bytes(submitted.bytes)],
    ["Real size", submitted.scaleText],
    ["Triangle limit", int(options.triangleBudget)],
    ["Texture", `${options.textureSize} × ${options.textureSize}`],
  ];
  const portrait = meta?.width && meta.height ? meta.height > meta.width : true;

  return (
    <section className={`panel ${styles.panel} ${className}`} aria-labelledby="details-h">
      <h2 id="details-h" className={styles.title}>
        {options.name}
      </h2>
      <div className={styles.body} data-portrait={portrait}>
        <div className={styles.thumb}>
          {meta?.thumb ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={meta.thumb} alt={`A frame from ${submitted.fileName}`} />
          ) : (
            <Film size={24} aria-hidden="true" />
          )}
        </div>
        <dl className={styles.rows}>
          {rows.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd className="mono">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
