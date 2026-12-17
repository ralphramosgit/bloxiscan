import { Download } from "lucide-react";
import { EXAMPLE } from "@/lib/example";
import { bytes, dimensions, duration, fixed, int, percent, sizeCm } from "@/lib/format";
import { ModelPreview } from "./ModelPreview";
import styles from "./ExampleScan.module.css";

/** One real scan, start to finish: the phone video and the model it became. */
export function ExampleScan({ className = "" }: { className?: string }) {
  const { video, glb, metrics: m } = EXAMPLE;
  const facts: [string, string][] = [
    ["Video", `${duration(video.duration)}, ${video.width} × ${video.height}`],
    ["Frames kept", `${m.frames.kept} of ${m.frames.sampled}`],
    ["Triangles", int(m.triangles)],
    ["Size", sizeCm(dimensions(m))],
    ["Texture", `${percent(m.texture.seenFraction)} of the surface seen`],
    ["Mesh build", `${fixed(m.meshSeconds, 1)} s`],
  ];

  return (
    <section className={`panel ${styles.example} ${className}`} aria-labelledby="example-h">
      <div className={styles.head}>
        <h2 id="example-h">Example scan: a plush toy</h2>
        <p className={styles.lead}>
          This {duration(video.duration)} phone video of a {fixed(m.scale.referenceM * 100, 0)} cm toy, filmed with the
          steps above, became this model.
        </p>
      </div>

      <div className={styles.grid}>
        <video
          className={styles.video}
          src={video.src}
          poster={video.poster}
          width={540}
          height={960}
          controls
          muted
          playsInline
          preload="none"
          aria-label={`${video.fileName}: one slow circle around the plush toy on a table`}
        />

        <ModelPreview className={styles.model} src={glb.url} name={EXAMPLE.name} lazy fill />

        <div className={styles.facts}>
          <dl>
            {facts.map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd className="mono">{v}</dd>
              </div>
            ))}
          </dl>
          <a className="btn btn--secondary" href={glb.url} download={`${EXAMPLE.name}.glb`}>
            <Download size={16} aria-hidden="true" />
            Download {EXAMPLE.name}.glb
            <span className="visually-hidden">, {bytes(glb.bytes)}</span>
          </a>
        </div>
      </div>
    </section>
  );
}
