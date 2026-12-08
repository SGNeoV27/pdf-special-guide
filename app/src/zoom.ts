// Zoom choices shown in the toolbar. Kept apart from React so it can be tested.

export const ZOOM_PRESETS = [
  { value: "page-width", label: "Fit width" },
  { value: "page-fit", label: "Fit page" },
  { value: "page-actual", label: "Actual size" },
];

export const ZOOM_PERCENTAGES = [25, 50, 75, 100, 125, 150, 200, 300, 400];

export const MIN_SCALE = 0.1;
export const MAX_SCALE = 10;

/** The label for the zoom box: a preset name, or the scale as a percentage. */
export function zoomLabel(scaleValue: string, scale: number): string {
  const preset = ZOOM_PRESETS.find((p) => p.value === scaleValue);
  return preset ? preset.label : `${Math.round(scale * 100)}%`;
}

/** Keep a page number the user typed within the document. */
export function clampPage(input: string, pageCount: number, current: number): number {
  const n = Number.parseInt(input, 10);
  if (!Number.isFinite(n)) return current;
  return Math.min(Math.max(n, 1), Math.max(pageCount, 1));
}

/** Turn the view by 90 degrees either way, staying within 0..270. */
export function rotate(current: number, delta: 90 | -90): number {
  return (((current + delta) % 360) + 360) % 360;
}
