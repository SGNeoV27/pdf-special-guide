// Menu commands for the document on screen. The menu sends them; the visible
// viewer acts on them. This keeps the menu free of viewer details.

export type ViewerCommand =
  | "zoom-in"
  | "zoom-out"
  | "fit-width"
  | "fit-page"
  | "actual-size"
  | "rotate-left"
  | "rotate-right"
  | "layout-continuous"
  | "layout-single"
  | "layout-two"
  | "toggle-sidebar"
  | "find"
  | "select-all"
  | "copy"
  | "first-page"
  | "last-page"
  | "pages-rotate-left"
  | "pages-rotate-right"
  | "pages-delete"
  | "pages-insert-blank"
  | "pages-insert-file"
  | "pages-extract"
  | "edit-mode"
  | "insert-image"
  | "move-image"
  | "add-text";

const EVENT = "footes-viewer-command";

export function sendViewerCommand(command: ViewerCommand) {
  window.dispatchEvent(new CustomEvent<ViewerCommand>(EVENT, { detail: command }));
}

export function onViewerCommand(handler: (command: ViewerCommand) => void): () => void {
  const listener = (e: Event) => handler((e as CustomEvent<ViewerCommand>).detail);
  window.addEventListener(EVENT, listener);
  return () => window.removeEventListener(EVENT, listener);
}
