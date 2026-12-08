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

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
