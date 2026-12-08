import { describe, expect, it } from "vitest";
import { docxName, formatSize } from "./engine";

describe("formatSize", () => {
  it("uses bytes, KB and MB", () => {
    expect(formatSize(512)).toBe("512 bytes");
    expect(formatSize(2048)).toBe("2 KB");
    expect(formatSize(5 * 1024 * 1024)).toBe("5.0 MB");
  });
});

describe("docxName", () => {
  it("swaps the extension", () => {
    expect(docxName("C:\\x\\Report.PDF")).toBe("C:\\x\\Report.docx");
    expect(docxName("C:\\x\\Report")).toBe("C:\\x\\Report.docx");
  });
});
