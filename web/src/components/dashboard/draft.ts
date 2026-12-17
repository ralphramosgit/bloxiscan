import type { ScanOptions } from "@/lib/api";
import { DEFAULT_HEIGHT_CM, MARKER_SIDE_CM, MAX_TRIANGLES } from "@/lib/config";
import { cmFromInches } from "@/lib/format";

export interface VideoMeta {
  duration?: number;
  width?: number;
  height?: number;
  /** A JPEG data URL of one frame, when the browser can decode the video. */
  thumb?: string;
}

export interface Draft {
  file: File | null;
  meta: VideoMeta | null;
  name: string;
  scaleMode: "height" | "marker" | "default";
  height: string;
  heightUnit: "cm" | "in";
  /** Optional ruler sizes in heightUnit, to check the model against. */
  width: string;
  depth: string;
  markerSide: string;
  triangles: string;
  textureSize: "1024" | "512";
}

/** What was sent, kept for the side panel while the scan runs. */
export interface Submitted {
  fileName: string;
  bytes: number;
  meta: VideoMeta | null;
  options: ScanOptions;
  /** The height as the user wrote it, e.g. "5.75 in". */
  scaleText: string;
}

export const emptyDraft: Draft = {
  file: null,
  meta: null,
  name: "",
  scaleMode: "height",
  height: "",
  heightUnit: "cm",
  width: "",
  depth: "",
  markerSide: String(MARKER_SIDE_CM),
  triangles: String(MAX_TRIANGLES),
  textureSize: "1024",
};

/** "Plush Toy (2).MOV" -> "plush_toy_2" */
export function nameFromFile(fileName: string) {
  return (
    fileName
      .replace(/\.[^.]+$/, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48) || "object"
  );
}

export type DraftErrors = Partial<Record<"file" | "height" | "markerSide" | "measured" | "triangles", string>>;

const positive = (s: string) => {
  const n = Number(s.replace(",", "."));
  return Number.isFinite(n) && n > 0 ? n : null;
};

/** Checks the draft; returns the options to send, or the errors to show. */
export function readDraft(d: Draft): { options: ScanOptions; scaleText: string } | { errors: DraftErrors } {
  const errors: DraftErrors = {};
  if (!d.file) errors.file = "Choose a video of the object to scan.";

  let scale: ScanOptions["scale"] = { mode: "default", heightM: DEFAULT_HEIGHT_CM / 100 };
  let scaleText = `Default height, ${DEFAULT_HEIGHT_CM} cm`;
  if (d.scaleMode === "height") {
    const h = positive(d.height);
    if (!h) errors.height = `Write the object's height in ${d.heightUnit === "cm" ? "centimetres, for example 14.5" : "inches, for example 5.75"}.`;
    else {
      const cm = d.heightUnit === "in" ? cmFromInches(h) : h;
      scale = { mode: "height", heightM: cm / 100 };
      scaleText = `Height, ${h} ${d.heightUnit}`;
    }
  } else if (d.scaleMode === "marker") {
    const side = positive(d.markerSide);
    if (!side) errors.markerSide = "Write the marker's side in centimetres, for example 10.";
    else {
      scale = { mode: "marker", markerSideM: side / 100 };
      scaleText = `Marker, ${side} cm side`;
    }
  }

  let measured: ScanOptions["measured"];
  if (d.scaleMode !== "default" && (d.width.trim() || d.depth.trim())) {
    const [w, p] = [positive(d.width), positive(d.depth)];
    if (!w || !p) errors.measured = "Write both the width and the depth, or leave both empty.";
    else {
      const metres = (n: number) => (d.heightUnit === "in" ? cmFromInches(n) : n) / 100;
      measured = { widthM: metres(w), depthM: metres(p) };
    }
  }

  const tri = Number(d.triangles);
  if (!Number.isInteger(tri) || tri < 1000 || tri > MAX_TRIANGLES) {
    errors.triangles = "Write a whole number from 1,000 to 20,000.";
  }

  if (Object.keys(errors).length) return { errors };
  return {
    options: {
      name: d.name.trim() ? nameFromFile(d.name) : nameFromFile(d.file!.name),
      scale,
      triangleBudget: tri,
      textureSize: d.textureSize === "512" ? 512 : 1024,
      ...(measured && { measured }),
    },
    scaleText,
  };
}
