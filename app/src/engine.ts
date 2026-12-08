// Talks to the document engine through the Rust side of the app.
// The interface never touches files itself: it asks the engine.
import { invoke } from "@tauri-apps/api/core";

export interface EngineVersion {
  engine: string;
  python: string;
  pymupdf: string;
  mupdf: string;
  platform: string;
}

export interface DocumentInfo {
  path: string;
  name: string;
  size_bytes: number;
  encrypted: boolean;
  needs_password: boolean;
  page_count?: number;
  title?: string;
  author?: string;
  producer?: string;
  can_modify?: boolean;
  repaired?: boolean;
  /** Set when the engine is holding the document open. */
  doc_id?: string;
}

export interface RecentFile {
  path: string;
  name: string;
  page_count: number | null;
  opened_at: number;
  exists: boolean;
}

/** An error the engine reported, with a message fit to show the user. */
export class EngineError extends Error {
  constructor(public code: string, message: string) {
    super(message);
  }
}

export async function request<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  try {
    return await invoke<T>("engine_request", { method, params });
  } catch (err) {
    const e = err as { code?: string; message?: string } | string;
    if (typeof e === "string") throw new EngineError("engine", e);
    throw new EngineError(e.code ?? "engine", e.message ?? String(err));
  }
}

export const engineVersion = () => request<EngineVersion>("version");

export const documentInfo = (path: string, password?: string) =>
  request<DocumentInfo>("document.info", password ? { path, password } : { path });

export const openDocument = (path: string, password?: string) =>
  request<DocumentInfo>("document.open", password ? { path, password } : { path });

export const closeDocument = (docId: string) => request<{ closed: boolean }>("document.close", { doc_id: docId });

export const saveDocument = (docId: string, path: string, overwrite = false) =>
  request<{ path: string; name: string; size_bytes: number }>("document.save", { doc_id: docId, path, overwrite });

export const recentFiles = () => request<{ files: RecentFile[] }>("recent.list").then((r) => r.files);
export const removeRecent = (path: string) => request("recent.remove", { path });
export const clearRecent = () => request("recent.clear");

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
