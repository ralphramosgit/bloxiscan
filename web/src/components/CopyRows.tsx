"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import type { ScanSummary } from "@/lib/api";
import { csvFile, saveFile, sheetRows } from "@/lib/record";

interface Props {
  scans: ScanSummary[];
  label: string;
  /** Draws only the icon; the label is read out. */
  compact?: boolean;
}

/** Copies scans as rows to paste into the results sheet. Saves a CSV when the clipboard is blocked. */
export function CopyRows({ scans, label, compact = false }: Props) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(sheetRows(scans));
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      saveFile("bloxiscan-results.csv", csvFile(scans), "text/csv");
    }
  }

  const Icon = copied ? Check : Copy;
  return (
    <>
      <button
        type="button"
        className={compact ? "icon-btn" : "btn btn--secondary"}
        aria-label={compact ? label : undefined}
        title={compact ? label : undefined}
        onClick={copy}
      >
        <Icon size={16} aria-hidden="true" />
        {!compact && (copied ? "Copied" : label)}
      </button>
      <span className="visually-hidden" role="status">
        {copied ? "Copied to the clipboard." : ""}
      </span>
    </>
  );
}
