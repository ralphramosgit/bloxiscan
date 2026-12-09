import Link from "next/link";
import { Arrow } from "@/components/Glyphs";

export default function NotFound() {
  return (
    <div className="wrap" style={{ paddingBlock: "var(--s-9)", display: "grid", gap: "var(--s-4)", justifyItems: "start" }}>
      <h1>No page at this address</h1>
      <p className="muted">The link may be old. Scans start from the dashboard.</p>
      <Link className="btn btn--primary" href="/">
        Start a scan
        <Arrow />
      </Link>
    </div>
  );
}
