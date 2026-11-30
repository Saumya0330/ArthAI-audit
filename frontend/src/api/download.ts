/**
 * Downloads and uploads (FRONTEND_PLAN §6.1). Downloads need the identity header, so they are
 * fetched as a Blob and saved through a temporary <a download>. Uploads use XHR for progress.
 */
import { API_BASE, authHeaders, handleAuthFailure, rawFetch } from "./client";
import { ApiError, normaliseError } from "./errors";

function filenameFrom(res: Response, fallback: string): string {
  const cd = res.headers.get("Content-Disposition") || "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd);
  if (star) return decodeURIComponent(star[1]);
  const plain = /filename="?([^";]+)"?/i.exec(cd);
  return plain ? plain[1] : fallback;
}

export async function downloadFile(path: string, fallbackName = "download"): Promise<void> {
  const res = await rawFetch(path);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filenameFrom(res, fallbackName);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Opens a file (HTML or PDF) in a new browser tab. The tab is opened during the click, before the
 * fetch, so the pop-up blocker allows it; if it is blocked anyway the file is downloaded instead.
 */
export async function openFile(path: string, fallbackName = "download"): Promise<void> {
  const win = window.open("", "_blank");
  if (!win) return downloadFile(path, fallbackName);
  try {
    const res = await rawFetch(path);
    const url = URL.createObjectURL(await res.blob());
    win.location.href = url;
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) {
    win.close();
    throw e;
  }
}

/** Build a query string, skipping empty values. */
export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export interface UploadOptions {
  fields?: Record<string, string | undefined>;
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
}

/** Multipart upload with progress (field name `file`). Resolves with the parsed JSON body. */
export function uploadFile<T>(path: string, file: File, opts: UploadOptions = {}): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    for (const [k, v] of Object.entries(authHeaders())) xhr.setRequestHeader(k, v);
    const form = new FormData();
    form.append("file", file);
    for (const [k, v] of Object.entries(opts.fields ?? {})) if (v !== undefined && v !== "") form.append(k, v);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) opts.onProgress?.(e.loaded / e.total);
    };
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        body = xhr.responseText;
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else {
        const err = normaliseError(xhr.status, body);
        handleAuthFailure(err);
        reject(err);
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Upload failed: the connection was lost."));
    xhr.onabort = () => reject(new ApiError(0, "Upload cancelled."));
    opts.signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(form);
  });
}
