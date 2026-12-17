import Link from "next/link";
import { Mark } from "./Glyphs";
import styles from "./SiteFooter.module.css";

export function SiteFooter() {
  return (
    <footer className={styles.footer}>
      <div className={`wrap ${styles.row}`}>
        <Link href="/" className={styles.name}>
          <Mark size={16} />
          Bloxiscan
        </Link>
        <nav aria-label="Footer" className={styles.links}>
          <Link className="link" href="/">
            Scan
          </Link>
          <Link className="link" href="/results/">
            Results
          </Link>
          <Link className="link" href="/how-it-works/">
            How it works
          </Link>
        </nav>
        <p className={styles.legal}>Product names and logos are trademarks of their owners.</p>
      </div>
    </footer>
  );
}
