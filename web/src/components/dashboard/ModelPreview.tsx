"use client";

import type { ModelViewerElement } from "@google/model-viewer";
import { Pause, Play, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import styles from "./ModelPreview.module.css";

const ORBIT = "35deg 72deg 108%";

interface Props {
  className?: string;
  src: string;
  name: string;
  /** Load the viewer only when it nears the screen (the example below the fold). */
  lazy?: boolean;
  /** Take the height of the grid row instead of its own. */
  fill?: boolean;
}

/** A GLB on a turntable: drag to turn, scroll or pinch to zoom. */
export function ModelPreview({ className = "", src, name, lazy = false, fill = false }: Props) {
  const stage = useRef<HTMLElement>(null);
  const viewer = useRef<ModelViewerElement>(null);
  const [ready, setReady] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [progress, setProgress] = useState(0);
  const [failed, setFailed] = useState(false);
  // renders only on the client after hydration in practice; the guard keeps the static HTML safe
  const [rotating, setRotating] = useState(
    () => typeof window === "undefined" || !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );

  // model-viewer touches window on import, so it loads in the browser only, and lazily when asked
  useEffect(() => {
    const load = () => import("@google/model-viewer").then(() => setReady(true), () => setFailed(true));
    if (!lazy || !stage.current) {
      load();
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          io.disconnect();
          load();
        }
      },
      { rootMargin: "300px" },
    );
    io.observe(stage.current);
    return () => io.disconnect();
  }, [lazy]);

  useEffect(() => {
    const el = viewer.current;
    if (!ready || !el) return;
    const onLoad = () => setLoaded(true);
    const onProgress = (e: Event) => setProgress((e as CustomEvent<{ totalProgress: number }>).detail.totalProgress);
    const onError = () => setFailed(true);
    el.addEventListener("load", onLoad);
    el.addEventListener("progress", onProgress);
    el.addEventListener("error", onError);
    return () => {
      el.removeEventListener("load", onLoad);
      el.removeEventListener("progress", onProgress);
      el.removeEventListener("error", onError);
    };
  }, [ready, src]);

  const resetView = () => {
    const el = viewer.current;
    if (!el) return;
    el.cameraOrbit = ORBIT;
    el.cameraTarget = "auto auto auto";
    el.fieldOfView = "auto";
    el.resetTurntableRotation(0);
    el.jumpCameraToGoal();
  };

  return (
    <section
      ref={stage}
      className={`${styles.stage} ${className}`}
      data-fill={fill || undefined}
      aria-label={`3D preview of ${name}.glb`}
    >
      {ready && (
        <model-viewer
          ref={viewer}
          className={styles.viewer}
          src={src}
          alt={`${name}, the scanned object as a textured 3D model`}
          loading="eager"
          camera-controls
          auto-rotate={rotating}
          auto-rotate-delay="0"
          rotation-per-second="18deg"
          camera-orbit={ORBIT}
          interaction-prompt="none"
          touch-action="pan-y"
          shadow-intensity="1"
          shadow-softness="0.9"
          exposure="1.05"
          environment-image="neutral"
          tone-mapping="neutral"
        >
          <div slot="progress-bar" />
        </model-viewer>
      )}

      {!loaded && (
        <div className={styles.loading} role="status">
          {failed ? (
            <p>The model could not be shown here. The download still works.</p>
          ) : (
            <>
              <p>Loading the model</p>
              <span className={styles.bar}>
                <span style={{ transform: `scaleX(${progress})` }} />
              </span>
            </>
          )}
        </div>
      )}

      {loaded && (
        <div className={styles.controls}>
          <button
            type="button"
            className="icon-btn"
            aria-pressed={!rotating}
            aria-label={rotating ? "Pause the turntable" : "Start the turntable"}
            onClick={() => setRotating((r) => !r)}
          >
            {rotating ? <Pause size={18} aria-hidden="true" /> : <Play size={18} aria-hidden="true" />}
          </button>
          <button type="button" className="icon-btn" aria-label="Reset the view" onClick={resetView}>
            <RotateCcw size={18} aria-hidden="true" />
          </button>
        </div>
      )}
    </section>
  );
}
