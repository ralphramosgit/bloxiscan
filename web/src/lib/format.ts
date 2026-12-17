import { METRES_PER_STUD } from "./config";

const nf = new Intl.NumberFormat("en-US");

export const int = (n: number) => nf.format(Math.round(n));

export const fixed = (n: number, digits: number) =>
  n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const percent = (f: number) => `${Math.round(f * 100)}%`;

export function bytes(n: number) {
  if (n >= 1e9) return `${fixed(n / 1e9, 1)} GB`;
  if (n >= 1e6) return `${fixed(n / 1e6, n >= 1e8 ? 0 : 1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}

/** 66.4 -> "1:06" */
export function clock(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** A video's length, rounded as players show it: 65.87 -> "1:06" */
export const duration = (seconds: number) => clock(Math.round(seconds));

/** [0.1559, 0.12, 0.1271] -> "15.6 × 12.0 × 12.7 cm", the unit held to its number */
export const sizeCm = (m: readonly number[]) => `${m.map((v) => fixed(v * 100, 1)).join(" × ")}\u00a0cm`;

/** Width, height, depth as a ruler measures them (see ScanMetrics.footprintM). */
export const dimensions = (m: { sizeM: [number, number, number]; footprintM?: [number, number] }) =>
  m.footprintM ? [m.footprintM[0], m.sizeM[1], m.footprintM[1]] : m.sizeM;

/** 0.025 -> "+2.5%" */
export const signedPercent = (f: number) => `${f < 0 ? "−" : "+"}${fixed(Math.abs(f) * 100, 1)}%`;

export const sizeStuds = (m: readonly number[]) =>
  `${m.map((v) => fixed(v / METRES_PER_STUD, 2)).join(" × ")}\u00a0studs`;

export const cmFromInches = (inches: number) => inches * 2.54;
