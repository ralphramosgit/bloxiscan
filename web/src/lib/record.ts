import type { ScanResult, ScanSummary } from "./api/types";
import { dimensions } from "./format";
import { sizeErrors } from "./metrics";

/** Unix seconds -> "2026-12-16 23:04", local time; spreadsheets read it as a date. */
export function stamp(seconds: number) {
  const d = new Date(seconds * 1000);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
}

const round = (n: number, digits: number) => Number(n.toFixed(digits));
const cm = (metres: number) => round(metres * 100, 2);

type Column = [name: string, read: (s: ScanSummary) => string | number | undefined];

/** The first columns: the same as the "Scans" tab of results/bloxiscan_results.xlsx, so copied rows can be pasted into it. */
const SHEET: Column[] = [
  ["Scan ID", (s) => s.id.slice(0, 8)],
  ["Date", (s) => stamp(s.createdAt)],
  ["Object", (s) => s.name],
  ["Result", (s) => (s.status === "done" ? "Done" : "Failed")],
  ["Frames sampled", (s) => s.metrics?.frames.sampled],
  ["Frames kept", (s) => s.metrics?.frames.kept],
  ["Cameras placed", (s) => s.metrics?.cameras.registered],
  ["Reprojection error (px)", (s) => s.metrics?.cameras.reprojectionErrorPx],
  ["3D points", (s) => s.metrics?.cameras.points],
  ["Height (cm)", (s) => s.metrics && cm(dimensions(s.metrics)[1])],
  ["Width (cm)", (s) => s.metrics && cm(dimensions(s.metrics)[0])],
  ["Depth (cm)", (s) => s.metrics && cm(dimensions(s.metrics)[2])],
  ["Triangles before", (s) => s.metrics?.trianglesBeforeSimplify],
  ["Triangles after", (s) => s.metrics?.triangles],
  ["Watertight", (s) => s.metrics && (s.metrics.watertight ? "Yes" : "No")],
  ["Texture seen", (s) => s.metrics && round(s.metrics.texture.seenFraction, 3)],
  ["Size set from", (s) => s.metrics && `${s.metrics.scale.mode} ${cm(s.metrics.scale.referenceM)} cm`],
  ["Time (s)", (s) => s.seconds],
  ["Error", (s) => s.error?.message],
];

const percentOf = (f: number | undefined) => (f === undefined ? undefined : round(f * 100, 1));

/** What the CSV file has on top. */
const MORE: Column[] = [
  ["Measured width (cm)", (s) => s.measured && cm(Math.min(s.measured.widthM, s.measured.depthM))],
  ["Measured depth (cm)", (s) => s.measured && cm(Math.max(s.measured.widthM, s.measured.depthM))],
  ["Width error (%)", (s) => percentOf(sizeErrors(s.metrics, s.measured)?.width)],
  ["Depth error (%)", (s) => percentOf(sizeErrors(s.metrics, s.measured)?.depth)],
  ["Outline error (mm)", (s) => s.metrics?.score?.outlineMm],
  ["Outline overlap (%)", (s) => percentOf(s.metrics?.score?.iou)],
  ["Color match PSNR (dB)", (s) => s.metrics?.score?.psnrDb],
  ["Held-back frames", (s) => s.metrics?.score?.frames],
  ["Outlines carved with", (s) => s.metrics?.carve?.views],
  ["Voxels kept", (s) => s.metrics?.carve?.voxels],
];

const values = (s: ScanSummary, columns: Column[]) => columns.map(([, read]) => String(read(s) ?? ""));

/** Rows to paste into the sheet: tabs between cells, no header. */
export const sheetRows = (scans: ScanSummary[]) =>
  scans.map((s) => values(s, SHEET).map((v) => v.replace(/\s+/g, " ")).join("\t")).join("\n");

const cell = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);

/** Every number of every scan as a CSV file, with a header. */
export function csvFile(scans: ScanSummary[]) {
  const columns = [...SHEET, ...MORE];
  return [columns.map(([name]) => name), ...scans.map((s) => values(s, columns))].map((row) => row.map(cell).join(",")).join("\n") + "\n";
}

export function recordJson(r: ScanResult) {
  return JSON.stringify({ name: r.name, glbBytes: r.glbBytes, ...r.metrics }, null, 2);
}

export function saveFile(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
