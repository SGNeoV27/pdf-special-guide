// The list of open tabs. Kept free of React so it can be tested on its own.
import type { DocumentInfo } from "./engine";

export interface Tab {
  /** Stable key for the tab; the file path, compared without case on Windows. */
  key: string;
  path: string;
  name: string;
  info?: DocumentInfo;
  /** Set while the file needs a password before it can be shown. */
  locked?: boolean;
  /** The password the user typed, kept in memory only for the viewer. */
  password?: string;
  error?: string;
  loading?: boolean;
}

export interface TabsState {
  tabs: Tab[];
  active: string | null;
}

export const emptyTabs: TabsState = { tabs: [], active: null };

export function tabKey(path: string): string {
  // Windows file names ignore case and accept either slash.
  return path.replace(/\//g, "\\").toLowerCase();
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

/** Add a tab for a file, or switch to it if it is already open. */
export function addTab(state: TabsState, path: string): TabsState {
  const key = tabKey(path);
  if (state.tabs.some((t) => t.key === key)) return { ...state, active: key };
  return { tabs: [...state.tabs, { key, path, name: fileName(path), loading: true }], active: key };
}

export function updateTab(state: TabsState, key: string, change: Partial<Tab>): TabsState {
  return { ...state, tabs: state.tabs.map((t) => (t.key === key ? { ...t, ...change } : t)) };
}

/** Close a tab; if it was the active one, move to its neighbour like a browser does. */
export function closeTab(state: TabsState, key: string): TabsState {
  const index = state.tabs.findIndex((t) => t.key === key);
  if (index < 0) return state;
  const tabs = state.tabs.filter((t) => t.key !== key);
  let active = state.active;
  if (active === key) {
    const next = tabs[index] ?? tabs[index - 1];
    active = next ? next.key : null;
  }
  return { tabs, active };
}
