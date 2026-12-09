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
  /** No real text on the pages: pictures of pages only. */
  scanned?: boolean;
  /** Set when the engine is holding the document open. */
  doc_id?: string;
  /** Made from pictures here: not saved as a PDF yet, so Save asks for a name. */
  from_pictures?: boolean;
}

/** Picture files Open accepts; each opens as a new PDF. */
export const PICTURE_EXTENSIONS = ["jpg", "jpeg", "jfif", "png", "bmp", "gif", "tif", "tiff", "webp", "jxr", "jp2", "psd", "pnm", "heic"];
export const picturesToPdf = (paths: string[], name: string) =>
  request<DocumentInfo>("document.from_pictures", { paths, name });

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

export type ConvertMethod = "pdf2docx" | "word";

export interface JobStatus {
  job_id: string;
  state: "running" | "done" | "failed" | "cancelled";
  progress: number;
  message: string;
  result: { path?: string; fonts_changed?: Record<string, string> };
  error: string | null;
}

export const convertOptions = () => request<{ methods: ConvertMethod[] }>("convert.options").then((r) => r.methods);
export const startConvert = (docId: string, path: string, method: ConvertMethod) =>
  request<JobStatus>("convert.start", { doc_id: docId, path, method, overwrite: true });
export const jobStatus = (jobId: string) => request<JobStatus>("job.status", { job_id: jobId });
export const cancelJob = (jobId: string) => request<JobStatus>("job.cancel", { job_id: jobId });

/** "C:\\x\\Report.pdf" -> "C:\\x\\Report.docx" */
export function docxName(pdfPath: string): string {
  return pdfPath.replace(/\.pdf$/i, "") + ".docx";
}

export interface EditState {
  can_undo: boolean;
  can_redo: boolean;
  unsaved: boolean;
  page_count: number;
}

export interface LineInfo {
  found: boolean;
  text: string;
  bbox: number[];
  pdf_rect: number[];
  size: number;
  font?: string;
  bold: boolean;
  color: string;
}

export interface EditResult extends EditState {
  status: "ok" | "reflowed" | "unchanged" | "overflow" | "not_found" | "no_text_layer" | "permission_denied";
  warnings?: string[];
  fonts?: string[];
}

export interface ParagraphInfo extends LineInfo {
  lines: number;
}

export const paragraphAt = (docId: string, page: number, x: number, y: number) =>
  request<ParagraphInfo>("edit.paragraph_at", { doc_id: docId, page, x, y });
export const replaceParagraph = (docId: string, page: number, bbox: number[], oldText: string, newText: string) =>
  request<EditResult>("edit.replace_paragraph", { doc_id: docId, page, bbox, old: oldText, new: newText });

export const lineAt = (docId: string, page: number, x: number, y: number) =>
  request<LineInfo>("edit.line_at", { doc_id: docId, page, x, y });
export const replaceLine = (docId: string, page: number, bbox: number[], oldText: string, newText: string) =>
  request<EditResult>("edit.replace_line", { doc_id: docId, page, bbox, old: oldText, new: newText });
export const undoEdit = (docId: string) => request<EditState>("edit.undo", { doc_id: docId });
export const redoEdit = (docId: string) => request<EditState>("edit.redo", { doc_id: docId });

export const rotatePages = (docId: string, pages: number[], angle: 90 | -90 | 180) =>
  request<EditState>("pages.rotate", { doc_id: docId, pages, angle });
export const deletePages = (docId: string, pages: number[]) =>
  request<EditState>("pages.delete", { doc_id: docId, pages });
export const movePages = (docId: string, pages: number[], to: number) =>
  request<EditState & { first: number }>("pages.move", { doc_id: docId, pages, to });
export const insertBlankPage = (docId: string, at: number) =>
  request<EditState & { first: number }>("pages.insert_blank", { doc_id: docId, at });
export const insertFilePages = (docId: string, path: string, at: number) =>
  request<EditState & { first: number; count: number }>("pages.insert_file", { doc_id: docId, path, at });
export const extractPages = (docId: string, pages: number[], path: string) =>
  request<{ path: string; name: string; pages: number }>("pages.extract", { doc_id: docId, pages, path, overwrite: true });
/** Put a picture (such as a signature) on a page inside a box in PDF points [x0, y0, x1, y1]. */
export const insertImage = (docId: string, page: number, rect: number[], path: string, clearWhite: boolean, exact = false) =>
  request<EditState & { pdf_rect: number[] }>("images.insert", {
    doc_id: docId,
    page,
    rect,
    path,
    clear_white: clearWhite,
    exact,
  });
export interface PicturePreview {
  png_base64: string;
  width: number;
  height: number;
}
export const previewImage = (path: string, clearWhite: boolean) =>
  request<PicturePreview>("images.preview", { path, clear_white: clearWhite });
export const imageAt = (docId: string, page: number, x: number, y: number) =>
  request<{ found: boolean; reason?: string; pdf_rect?: number[] } & Partial<PicturePreview>>("images.at", {
    doc_id: docId,
    page,
    x,
    y,
  });
export const moveImage = (docId: string, page: number, x: number, y: number, rect: number[]) =>
  request<EditState & { pdf_rect: number[] }>("images.move", { doc_id: docId, page, x, y, rect });
export interface TextStyle {
  font: string;
  size: number;
  color: string;
  bold: boolean;
  /** False when there is no text on the page to copy the look of (for example a scan). */
  matched: boolean;
}
export const textStyleAt = (docId: string, page: number, x: number, y: number) =>
  request<TextStyle>("text.style_at", { doc_id: docId, page, x, y });
export const addText = (docId: string, page: number, x: number, y: number, text: string, size: number, bold: boolean) =>
  request<EditResult & { pdf_rect?: number[] }>("text.add", { doc_id: docId, page, x, y, text, size, bold });
export const textBlockAt = (docId: string, page: number, x: number, y: number) =>
  request<{ found: boolean; pdf_rect?: number[]; text?: string }>("text.block_at", { doc_id: docId, page, x, y });
export const moveText = (docId: string, page: number, x: number, y: number, dx: number, dy: number) =>
  request<EditResult>("text.move", { doc_id: docId, page, x, y, dx, dy });
