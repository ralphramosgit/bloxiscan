"use client";

import { useEffect, useRef, useState } from "react";
import { RobloxMark, RobloxStudioMark } from "@/components/Glyphs";
import { api, type RobloxUpload } from "@/lib/api";
import { signInWithRoblox } from "@/lib/roblox";
import styles from "./RobloxExport.module.css";

type UploadState =
  | { kind: "idle" }
  | { kind: "signing-in" }
  | { kind: "sending" }
  | { kind: "sent"; upload: RobloxUpload }
  | { kind: "error"; message: string };

/** The Roblox app's client ID: undefined while it loads, null when uploads aren't set up. */
type ClientId = string | null | undefined;

export function RobloxExport({ id, jobId, fileName }: { id: string; jobId: string; fileName: string }) {
  const [state, setState] = useState<UploadState>({ kind: "idle" });
  const [clientId, setClientId] = useState<ClientId>(api.mode === "http" ? undefined : null);
  const running = useRef<AbortController | null>(null);

  // fetched before the click: the sign-in window must open at once or the browser blocks it
  useEffect(() => {
    if (api.mode !== "http") return;
    const ctrl = new AbortController();
    api.robloxClientId(ctrl.signal).then(setClientId, () => {
      if (!ctrl.signal.aborted) setClientId(null);
    });
    return () => ctrl.abort();
  }, []);

  useEffect(() => () => running.current?.abort(), []);

  async function upload() {
    if (!clientId) return;
    running.current?.abort();
    const ctrl = new AbortController();
    running.current = ctrl;
    setState({ kind: "signing-in" });
    try {
      const grant = await signInWithRoblox(clientId, ctrl.signal);
      setState({ kind: "sending" });
      const sent = await api.exportToRoblox(jobId, grant, ctrl.signal);
      setState({ kind: "sent", upload: sent });
    } catch (e) {
      if (ctrl.signal.aborted) return;
      setState({ kind: "error", message: e instanceof Error ? e.message : String(e) });
    }
  }

  function cancel() {
    running.current?.abort();
    setState({ kind: "idle" });
  }

  const busy = state.kind === "signing-in" || state.kind === "sending";

  return (
    <div id={id} className={styles.export}>
      <div className={styles.route}>
        <h3>
          <RobloxMark />
          Upload to Roblox Studio
        </h3>
        {state.kind === "sent" ? (
          <Sent upload={state.upload} onAgain={() => setState({ kind: "idle" })} />
        ) : (
          <>
            <p className={styles.body}>
              Sign in with your Roblox account and the model goes into your inventory, ready to use in Studio. You sign in
              on Roblox&rsquo;s own page, so Bloxiscan never sees your password.
            </p>
            <div className={styles.action}>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn--primary"
                  disabled={!clientId || busy}
                  onClick={upload}
                  aria-describedby={clientId === null ? "roblox-unavailable" : undefined}
                >
                  {state.kind === "sending" ? "Uploading to Roblox" : "Upload to Roblox Studio"}
                </button>
                {state.kind === "signing-in" && (
                  <button type="button" className="btn btn--secondary" onClick={cancel}>
                    Cancel
                  </button>
                )}
              </div>
              <p className="hint" role="status">
                {state.kind === "signing-in" && "Sign in and allow the upload in the Roblox window."}
                {state.kind === "sending" && "Sending the model. This usually takes a few seconds."}
              </p>
              {clientId === null && (
                <p className="hint" id="roblox-unavailable">
                  {api.mode === "http"
                    ? "Uploading isn\u2019t available right now. Import the file yourself with the steps below."
                    : "Needs the scan backend: set NEXT_PUBLIC_API_URL and rebuild."}
                </p>
              )}
              {state.kind === "error" && (
                <p className="field-error" role="alert">
                  {state.message}
                </p>
              )}
            </div>
          </>
        )}
      </div>

      <div className={styles.route}>
        <h3>
          <RobloxStudioMark />
          Or import the file yourself
        </h3>
        <ol className={styles.steps}>
          <li>Download {fileName}.</li>
          <li>In Roblox Studio, choose Import 3D and pick the file.</li>
          <li>Set the file&rsquo;s units to metres, then import it as a MeshPart.</li>
        </ol>
      </div>
    </div>
  );
}

function Sent({ upload, onAgain }: { upload: RobloxUpload; onAgain: () => void }) {
  const rejected = upload.moderation === "Rejected";
  return (
    <>
      <p className={styles.body} role="status">
        {rejected ? "Roblox\u2019s review rejected this model" : "It\u2019s in your Roblox inventory"}, as asset{" "}
        <span className="mono">{upload.assetId}</span>.
      </p>
      {!rejected && (
        <ol className={styles.steps}>
          <li>Open Roblox Studio, signed in to the same account.</li>
          <li>In the Toolbox, choose Inventory, then My Packages.</li>
          <li>
            Click the model to add it to your place.
            {upload.moderation !== "Approved" && " Roblox may take a few minutes to review it first."}
          </li>
        </ol>
      )}
      <div className={styles.links}>
        <div className="btn-row">
          <a className="btn btn--secondary" href={upload.url} target="_blank" rel="noreferrer">
            Open it in Creator Hub
          </a>
          <button type="button" className="btn btn--secondary" onClick={onAgain}>
            Upload again
          </button>
        </div>
      </div>
    </>
  );
}
