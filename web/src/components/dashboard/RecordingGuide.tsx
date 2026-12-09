import { MARKER_HREF, MARKER_SIDE_CM } from "@/lib/config";
import styles from "./RecordingGuide.module.css";

/** Four frames from the plush toy video in out/plush_toy, about 60 degrees apart. */
const FRAMES = [
  { src: "/guide/orbit-0.jpg", angle: 0, alt: "The plush toy from the front, whole in frame on a table" },
  { src: "/guide/orbit-1.jpg", angle: 62, alt: "The same toy a sixth of the way round" },
  { src: "/guide/orbit-2.jpg", angle: 123, alt: "The toy's left side" },
  { src: "/guide/orbit-3.jpg", angle: 185, alt: "The toy from behind" },
];

const STEPS = [
  {
    title: "Set it on a plain table",
    body: "Leave a hand's width of clear table around it. Bloxiscan finds the tabletop and cuts the object off it.",
  },
  {
    title: "Walk one full circle",
    body: "Keep the phone at the object's height, pointed at it, with the whole object in frame. About a minute is enough.",
  },
  {
    title: "Move slowly, in good light",
    body: "Blurred frames are thrown out, so slow steps and daylight leave more frames to build from.",
  },
  {
    title: "Skip glass and chrome",
    body: "See-through and mirrored surfaces show the room instead of themselves, and the camera solve loses track.",
  },
];

/** Where the camera stood: a dot on a ring, seen from above. */
function OrbitDot({ angle }: { angle: number }) {
  // 0 degrees is the front, at the bottom of the ring; the walk goes clockwise
  const a = (angle * Math.PI) / 180;
  const x = (12 - 8 * Math.sin(a)).toFixed(2);
  const y = (12 + 8 * Math.cos(a)).toFixed(2);
  return (
    <svg className={styles.orbit} viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" strokeOpacity=".55" strokeDasharray="2 2" />
      <rect x="10" y="10" width="4" height="4" fill="currentColor" />
      <circle cx={x} cy={y} r="2.6" fill="currentColor" />
    </svg>
  );
}

export function RecordingGuide({ className = "" }: { className?: string }) {
  return (
    <section className={`panel ${styles.guide} ${className}`} aria-labelledby="guide-h">
      <h2 id="guide-h">How to film the object</h2>

      <ul className={styles.frames} data-orbit>
        {FRAMES.map((f) => (
          <li key={f.src}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={f.src} alt={f.alt} width={360} height={640} loading="eager" />
            <OrbitDot angle={f.angle} />
          </li>
        ))}
      </ul>

      <ol className={styles.steps}>
        {STEPS.map((s, i) => (
          <li key={s.title}>
            <span className={`${styles.num} mono`} aria-hidden="true">
              {i + 1}
            </span>
            <div>
              <h3>{s.title}</h3>
              <p>{s.body}</p>
            </div>
          </li>
        ))}
        <li>
          <span className={`${styles.num} mono`} aria-hidden="true">
            {STEPS.length + 1}
          </span>
          <div>
            <h3>Note its real size</h3>
            <p>
              Measure the height, or stand the printed {MARKER_SIDE_CM} cm marker next to it, so the model comes out
              true to size.{" "}
              <a className="link" href={MARKER_HREF} download>
                Download the marker
              </a>
            </p>
          </div>
        </li>
      </ol>
    </section>
  );
}
