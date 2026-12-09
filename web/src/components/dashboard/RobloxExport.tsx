"use client";

import { useState } from "react";
import { RobloxMark, RobloxStudioMark } from "@/components/Glyphs";
import { api, type RobloxUpload } from "@/lib/api";
import styles from "./RobloxExport.module.css";

type UploadState =
  | { kind: "idle" }
  | { kind: "sending" }
  | { kind: "sent"; upload: RobloxUpload }
  | { kind: "error"; message: string };

export function RobloxExport({ id, jobId, fileName }: { id: string; jobId: string; fileName: string }) {
  const [state, setState] = useState<UploadState>({ kind: "idle" });
  const connected = api.mode === "http";

  async function upload() {
    setState({ kind: "sending" });
    try {
      setState({ kind: "sent", upload: await api.exportToRoblox(jobId) });
    } catch (e) {
      setState({ kind: "error", message: e instanceof Error ? e.message : String(e) });
    }
  }

  return (
    <div id={id} className={styles.export}>
      <div className={styles.route}>
        <h3>
          <RobloxStudioMark />
          Import in Roblox Studio
        </h3>
        <ol className={styles.steps}>
          <li>Download {fileName}.</li>
          <li>In Roblox Studio, choose Import 3D and pick the file.</li>
          <li>Set the file&rsquo;s units to metres, then import it as a MeshPart.</li>
        </ol>
      </div>

      <div className={styles.route}>
        <h3>
          <RobloxMark />
          Upload to your Roblox account
        </h3>
        <p className={styles.body}>Sends the mesh to Roblox through Open Cloud, as a model in your inventory.</p>
        {state.kind === "sent" ? (
          <p className={styles.body} role="status">
            Uploaded as asset <span className="mono">{state.upload.assetId}</span>.{" "}
            <a className="link" href={state.upload.url} target="_blank" rel="noreferrer">
              Open it in Creator Hub
            </a>
          </p>
        ) : (
          <div className={styles.action}>
            <button
              type="button"
              className="btn btn--secondary"
              disabled={!connected || state.kind === "sending"}
              onClick={upload}
              aria-describedby={connected ? undefined : "roblox-needs-backend"}
            >
              {state.kind === "sending" ? "Uploading to Roblox" : "Upload to Roblox"}
            </button>
            {!connected && (
              <p className="hint" id="roblox-needs-backend">
                Needs the scan backend: set NEXT_PUBLIC_API_URL and rebuild.
              </p>
            )}
            {state.kind === "error" && (
              <p className="field-error" role="alert">
                {state.message}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
