import { describe, expect, it } from "vitest";
import { clampPage, rotate, zoomLabel } from "./zoom";

describe("viewer helpers", () => {
  it("labels presets by name and other zooms as percentages", () => {
    expect(zoomLabel("page-width", 1.37)).toBe("Fit width");
    expect(zoomLabel("1.5", 1.5)).toBe("150%");
  });

  it("keeps typed page numbers inside the document", () => {
    expect(clampPage("7", 12, 1)).toBe(7);
    expect(clampPage("99", 12, 1)).toBe(12);
    expect(clampPage("0", 12, 3)).toBe(1);
    expect(clampPage("abc", 12, 3)).toBe(3);
  });

  it("rotates in quarter turns", () => {
    expect(rotate(0, 90)).toBe(90);
    expect(rotate(270, 90)).toBe(0);
    expect(rotate(0, -90)).toBe(270);
  });
});
