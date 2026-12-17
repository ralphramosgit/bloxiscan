"use client";

import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";
import { Arrow } from "@/components/Glyphs";
import type { ScanOptions } from "@/lib/api";
import { DEFAULT_HEIGHT_CM, MARKER_HREF, MAX_TRIANGLES } from "@/lib/config";
import { int } from "@/lib/format";
import { nameFromFile, readDraft, type Draft, type DraftErrors } from "./draft";
import { VideoPicker } from "./VideoPicker";
import styles from "./ScanForm.module.css";

interface Props {
  className?: string;
  draft: Draft;
  onChange: (update: (d: Draft) => Draft) => void;
  onStart: (file: File, options: ScanOptions, scaleText: string) => void;
}

const FIELD_ORDER: (keyof DraftErrors)[] = ["file", "height", "markerSide", "measured", "triangles"];
const FIELD_ID: Record<keyof DraftErrors, string> = {
  file: "video-file",
  height: "height",
  markerSide: "marker-side",
  measured: "width",
  triangles: "triangles",
};

export function ScanForm({ className = "", draft, onChange, onStart }: Props) {
  const [errors, setErrors] = useState<DraftErrors>({});
  const [meshOpen, setMeshOpen] = useState(false);
  // the status line counts the fields still wrong after a submit, and empties as they are fixed
  const open = FIELD_ORDER.filter((k) => errors[k]).length;
  const status =
    open === 0 ? "" : open === 1 ? "One field needs a fix before the scan can start." : `${open} fields need a fix before the scan can start.`;
  const form = useRef<HTMLFormElement>(null);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => onChange((d) => ({ ...d, [key]: value }));
  const clearError = (key: keyof DraftErrors) => errors[key] && setErrors((e) => ({ ...e, [key]: undefined }));

  function submit(e: FormEvent) {
    e.preventDefault();
    const read = readDraft(draft);
    if ("errors" in read) {
      setErrors(read.errors);
      const failed = FIELD_ORDER.filter((k) => read.errors[k]);
      if (read.errors.triangles) setMeshOpen(true);
      requestAnimationFrame(() => form.current?.querySelector<HTMLElement>(`#${FIELD_ID[failed[0]]}`)?.focus());
      return;
    }
    setErrors({});
    onStart(draft.file!, read.options, read.scaleText);
  }

  return (
    <form ref={form} className={`panel ${styles.form} ${className}`} noValidate onSubmit={submit} aria-labelledby="scan-h">
      <h2 id="scan-h" tabIndex={-1}>New scan</h2>

      <VideoPicker
        file={draft.file}
        meta={draft.meta}
        error={errors.file}
        onPick={(file, meta) => {
          onChange((d) => ({ ...d, file, meta, name: d.name || nameFromFile(file.name) }));
          clearError("file");
        }}
        onClear={() => onChange((d) => ({ ...d, file: null, meta: null }))}
        onError={(message) => setErrors((e) => ({ ...e, file: message }))}
      />

      <div className="field">
        <label className="label" htmlFor="object-name">
          Object name
        </label>
        <input
          id="object-name"
          className="input"
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={draft.name}
          onChange={(e) => set("name", e.target.value)}
          aria-describedby="object-name-hint"
        />
        <p className="hint" id="object-name-hint">
          Names the download: {draft.name.trim() ? nameFromFile(draft.name) : "object"}.glb
        </p>
      </div>

      <fieldset className={styles.group}>
        <legend className="label">Real size</legend>
        <div className="segmented">
          {(
            [
              ["height", "Height"],
              ["marker", "Marker"],
              ["default", "Not sure"],
            ] as const
          ).map(([value, label]) => (
            <label key={value}>
              <input
                type="radio"
                name="scale-mode"
                value={value}
                checked={draft.scaleMode === value}
                onChange={() => set("scaleMode", value)}
              />
              <span>{label}</span>
            </label>
          ))}
        </div>

        {draft.scaleMode === "height" && (
          <div className={styles.sizeRow}>
            <div className="field">
              <label className="label" htmlFor="height">
                Height
              </label>
              <input
                id="height"
                className="input"
                type="text"
                inputMode="decimal"
                value={draft.height}
                onChange={(e) => {
                  set("height", e.target.value);
                  clearError("height");
                }}
                aria-invalid={errors.height ? true : undefined}
                aria-describedby={errors.height ? "height-error" : "height-hint"}
              />
            </div>
            <div className="field">
              <label className="label" htmlFor="height-unit">
                Unit
              </label>
              <select
                id="height-unit"
                className="select"
                value={draft.heightUnit}
                onChange={(e) => set("heightUnit", e.target.value as Draft["heightUnit"])}
              >
                <option value="cm">cm</option>
                <option value="in">in</option>
              </select>
            </div>
            {errors.height ? (
              <p className={`field-error ${styles.full}`} id="height-error">
                {errors.height}
              </p>
            ) : (
              <p className={`hint ${styles.full}`} id="height-hint">
                From the table to the top of the object.
              </p>
            )}
          </div>
        )}

        {draft.scaleMode === "marker" && (
          <div className={styles.sizeRow}>
            <div className="field">
              <label className="label" htmlFor="marker-side">
                Marker side, cm
              </label>
              <input
                id="marker-side"
                className="input"
                type="text"
                inputMode="decimal"
                value={draft.markerSide}
                onChange={(e) => {
                  set("markerSide", e.target.value);
                  clearError("markerSide");
                }}
                aria-invalid={errors.markerSide ? true : undefined}
                aria-describedby={errors.markerSide ? "marker-error" : "marker-hint"}
              />
            </div>
            {errors.markerSide ? (
              <p className={`field-error ${styles.full}`} id="marker-error">
                {errors.markerSide}
              </p>
            ) : (
              <p className={`hint ${styles.full}`} id="marker-hint">
                The black square&rsquo;s side as printed; check it with a ruler.{" "}
                <a className="link" href={MARKER_HREF} download>
                  Download the marker
                </a>
              </p>
            )}
          </div>
        )}

        {draft.scaleMode !== "default" && (
          <div className={styles.measured}>
            {(
              [
                ["width", "Width"],
                ["depth", "Depth"],
              ] as const
            ).map(([key, label]) => (
              <div className="field" key={key}>
                <label className="label" htmlFor={key}>
                  {label}, {draft.heightUnit} <span className={styles.optional}>(optional)</span>
                </label>
                <input
                  id={key}
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={draft[key]}
                  onChange={(e) => {
                    set(key, e.target.value);
                    clearError("measured");
                  }}
                  aria-invalid={errors.measured ? true : undefined}
                  aria-describedby={errors.measured ? "measured-error" : "measured-hint"}
                />
              </div>
            ))}
            {errors.measured ? (
              <p className={`field-error ${styles.full}`} id="measured-error">
                {errors.measured}
              </p>
            ) : (
              <p className={`hint ${styles.full}`} id="measured-hint">
                Only used to work out how far off the model is. Round object: write the diameter twice.
              </p>
            )}
          </div>
        )}

        {draft.scaleMode === "default" && (
          <p className={styles.note}>
            The model is scaled to {DEFAULT_HEIGHT_CM} cm tall. Resize it in Roblox Studio afterwards.
          </p>
        )}
      </fieldset>

      <details
        className={styles.more}
        open={meshOpen}
        onToggle={(e) => setMeshOpen((e.currentTarget as HTMLDetailsElement).open)}
      >
        <summary>
          <span className="label">Mesh settings</span>
          <span className={`${styles.summaryValues} mono`}>
            {Number(draft.triangles) ? int(Number(draft.triangles)) : draft.triangles} triangles · {draft.textureSize} px texture
          </span>
          <ChevronDown size={16} aria-hidden="true" className={styles.chevron} />
        </summary>
        <div className={styles.meshRow}>
          <div className="field">
            <label className="label" htmlFor="triangles">
              Triangle limit
            </label>
            <input
              id="triangles"
              className="input"
              type="number"
              inputMode="numeric"
              min={1000}
              max={MAX_TRIANGLES}
              step={1000}
              value={draft.triangles}
              onChange={(e) => {
                set("triangles", e.target.value);
                clearError("triangles");
              }}
              aria-invalid={errors.triangles ? true : undefined}
              aria-describedby={errors.triangles ? "triangles-error" : "triangles-hint"}
            />
            {errors.triangles ? (
              <p className="field-error" id="triangles-error">
                {errors.triangles}
              </p>
            ) : (
              <p className="hint" id="triangles-hint">
                Roblox allows {int(MAX_TRIANGLES)} per mesh.
              </p>
            )}
          </div>
          <div className="field">
            <label className="label" htmlFor="texture-size">
              Texture
            </label>
            <select
              id="texture-size"
              className="select"
              value={draft.textureSize}
              onChange={(e) => set("textureSize", e.target.value as Draft["textureSize"])}
              aria-describedby="texture-hint"
            >
              <option value="1024">1024 × 1024</option>
              <option value="512">512 × 512</option>
            </select>
            <p className="hint" id="texture-hint">
              Roblox shrinks larger textures to 1024.
            </p>
          </div>
        </div>
      </details>

      <div className={styles.submit}>
        <button type="submit" className="btn btn--primary">
          Start scan
          <Arrow />
        </button>
        <p className={styles.status} role="status">
          {status}
        </p>
        <p className={`hint ${styles.public}`}>
          Scans are public: the numbers, frames and pictures go on the{" "}
          <Link className="link" href="/results/">
            Results page
          </Link>
          , where anyone can download them.
        </p>
      </div>
    </form>
  );
}
