"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";
import { Mark } from "./Glyphs";
import styles from "./SiteHeader.module.css";

const NAV = [
  { href: "/", label: "Scan" },
  { href: "/results/", label: "Results" },
  { href: "/how-it-works/", label: "How it works" },
];

export function SiteHeader() {
  const path = usePathname();
  const current = (href: string) => (href === "/" ? path === "/" : path?.startsWith(href.replace(/\/$/, "")));

  return (
    <header className={styles.header}>
      <div className={`wrap ${styles.bar}`}>
        <a className="skip-link" href="#top">
          Skip to content
        </a>
        <Link href="/" className={styles.logo}>
          <Mark />
          <span>Bloxiscan</span>
        </Link>
        <nav aria-label="Main" className={styles.nav}>
          {NAV.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={styles.navLink}
              aria-current={current(item.href) ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <p className={`${styles.status} mono`} data-mode={api.mode}>
          <span className={styles.dot} aria-hidden="true" />
          {api.mode === "mock" ? "Mock backend" : "Backend connected"}
        </p>
      </div>
    </header>
  );
}
