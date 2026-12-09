import type { Metadata } from "next";
import Link from "next/link";
import { Arrow } from "@/components/Glyphs";
import { STAGES } from "@/lib/stages";
import styles from "./page.module.css";

export const metadata: Metadata = {
  title: "How it works",
  description: "The eight stages Bloxiscan runs to turn a phone video into a Roblox-ready GLB.",
};

/*
 * Placeholder. Each stage below gets its own write-up later: what it does, the maths, a figure
 * from a real scan. The outline and the source files are here so the sections have a home.
 */
export default function HowItWorks() {
  return (
    <div className="wrap">
      <header className={styles.head} data-enter>
        <h1>How Bloxiscan builds a mesh</h1>
        <p className={styles.lead}>
          Eight stages take a phone video to a textured GLB under 20,000 triangles. The write-up for each stage is in
          progress.
        </p>
      </header>

      <ol className={styles.outline}>
        {STAGES.map((s, i) => (
          <li key={s.id} id={s.id} className={`panel ${styles.stage}`}>
            <span className={`${styles.num} mono`} aria-hidden="true">
              {String(i + 1).padStart(2, "0")}
            </span>
            <h2>{s.label}</h2>
            <p className={`${styles.source} mono`}>{s.source}</p>
          </li>
        ))}
      </ol>

      <p className={styles.back}>
        <Link className="btn btn--secondary" href="/">
          Start a scan
          <Arrow />
        </Link>
      </p>
    </div>
  );
}
