"use client";

import { Film, Upload, Video } from "lucide-react";
import { useRef, useState } from "react";
import { VIDEO_LONG_S, VIDEO_SHORT_S } from "@/lib/config";
import { bytes, duration } from "@/lib/format";
import { isVideo, readVideoMeta } from "@/lib/video";
import type { VideoMeta } from "./draft";
import styles from "./VideoPicker.module.css";

interface Props {
  file: File | null;
  meta: VideoMeta | null;
  error?: string;
  onPick: (file: File, meta: VideoMeta) => void;
  onClear: () => void;
  onError: (message: string) => void;
}

const ACCEPT = "video/*,.mov,.mp4,.m4v";

export function VideoPicker({ file, meta, error, onPick, onClear, onError }: Props) {
  const choose = useRef<HTMLInputElement>(null);
  const record = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [reading, setReading] = useState(false);

  async function take(f: File | undefined) {
    if (!f) return;
    if (!isVideo(f)) {
      onError(`${f.name} is not a video. Choose a MOV or MP4 file.`);
      return;
    }
    setReading(true);
    const m = await readVideoMeta(f);
    setReading(false);
    onPick(f, m);
  }

  const describedBy = ["video-hint", error ? "video-error" : ""].filter(Boolean).join(" ");
  const warning =
    meta?.duration && meta.duration < VIDEO_SHORT_S
      ? `This video is ${duration(meta.duration)} long. Under ${VIDEO_SHORT_S} seconds rarely leaves enough sharp frames; aim for about a minute.`
      : meta?.duration && meta.duration > VIDEO_LONG_S
        ? `This video is ${duration(meta.duration)} long. One slow circle is enough, and a shorter file uploads faster.`
        : null;

  const inputs = (
    <>
      <input
        ref={choose}
        id="video-file"
        type="file"
        accept={ACCEPT}
        className="visually-hidden"
        aria-describedby={describedBy}
        aria-invalid={error ? true : undefined}
        onChange={(e) => {
          take(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <input
        ref={record}
        type="file"
        accept="video/*"
        capture="environment"
        className="visually-hidden"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          take(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </>
  );

  return (
    <div className="field">
      <span className="label" id="video-label">
        Video
      </span>

      {file ? (
        <div className={styles.picked}>
          {inputs}
          <div className={styles.thumb} data-portrait={meta?.height && meta.width ? meta.height > meta.width : undefined}>
            {meta?.thumb ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={meta.thumb} alt={`First second of ${file.name}`} />
            ) : (
              <Film size={24} aria-hidden="true" />
            )}
          </div>
          <div className={styles.info}>
            <p className={styles.fileName}>{file.name}</p>
            <p className={`${styles.facts} mono`} id="video-hint">
              {[
                meta?.duration ? duration(meta.duration) : null,
                meta?.width && meta.height ? `${meta.width} × ${meta.height}` : null,
                bytes(file.size),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <div className={styles.actions}>
              <label htmlFor="video-file" className="btn btn--secondary">
                Replace video
              </label>
              <button type="button" className="btn btn--secondary" onClick={onClear}>
                Remove
              </button>
            </div>
          </div>
        </div>
      ) : (
        <>
          <label
            htmlFor="video-file"
            className={styles.drop}
            data-over={over || undefined}
            data-invalid={error ? true : undefined}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(false);
              take(e.dataTransfer.files?.[0]);
            }}
          >
            {inputs}
            <Upload size={24} aria-hidden="true" className={styles.dropIcon} />
            <span className={styles.dropTitle}>{reading ? "Reading the video" : "Choose or drop a video"}</span>
            <span className="hint" id="video-hint">
              MOV or MP4 from your phone, about a minute long
            </span>
          </label>
          <button type="button" className={`btn btn--secondary ${styles.record}`} onClick={() => record.current?.click()}>
            <Video size={18} aria-hidden="true" />
            Record a video
          </button>
        </>
      )}

      {error && (
        <p className="field-error" id="video-error">
          {error}
        </p>
      )}
      {warning && !error && <p className={styles.warning}>{warning}</p>}
    </div>
  );
}
