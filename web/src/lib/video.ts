import type { VideoMeta } from "@/components/dashboard/draft";

const VIDEO_EXT = /\.(mov|mp4|m4v|webm|avi|mkv|3gp)$/i;

export const isVideo = (f: File) => f.type.startsWith("video/") || VIDEO_EXT.test(f.name);

function once(el: HTMLVideoElement, event: string, ms: number) {
  return new Promise<void>((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    el.addEventListener(event, () => (clearTimeout(t), resolve()), { once: true });
    el.addEventListener("error", () => (clearTimeout(t), reject(new Error("decode"))), { once: true });
  });
}

/**
 * Length, size and one frame of a local video. Browsers that cannot decode the file (HEVC in
 * Firefox, for one) return what they could read, or nothing; the upload still works.
 */
export async function readVideoMeta(file: File): Promise<VideoMeta> {
  const url = URL.createObjectURL(file);
  const v = document.createElement("video");
  v.preload = "metadata";
  v.muted = true;
  v.playsInline = true;
  v.src = url;
  const meta: VideoMeta = {};
  try {
    await once(v, "loadedmetadata", 8000);
    meta.duration = Number.isFinite(v.duration) ? v.duration : undefined;
    meta.width = v.videoWidth || undefined;
    meta.height = v.videoHeight || undefined;

    v.currentTime = Math.min(1, (meta.duration ?? 2) / 2);
    await once(v, "seeked", 8000);
    if (v.videoWidth && v.videoHeight) {
      const scale = Math.min(1, 480 / Math.max(v.videoWidth, v.videoHeight));
      const c = document.createElement("canvas");
      c.width = Math.round(v.videoWidth * scale);
      c.height = Math.round(v.videoHeight * scale);
      c.getContext("2d")?.drawImage(v, 0, 0, c.width, c.height);
      meta.thumb = c.toDataURL("image/jpeg", 0.82);
    }
  } catch {
    /* keep what was read */
  } finally {
    v.removeAttribute("src");
    v.load();
    URL.revokeObjectURL(url);
  }
  return meta;
}
