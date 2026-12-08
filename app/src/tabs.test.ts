import { describe, expect, it } from "vitest";
import { addTab, closeTab, copyName, emptyTabs, fileName, moveTab, updateTab } from "./tabs";

describe("tabs", () => {
  it("opens a tab per file and switches to a file already open", () => {
    let s = addTab(emptyTabs, "C:\\Docs\\A.pdf");
    s = addTab(s, "C:\\Docs\\B.pdf");
    expect(s.tabs.map((t) => t.name)).toEqual(["A.pdf", "B.pdf"]);
    s = addTab(s, "c:/docs/a.PDF");
    expect(s.tabs).toHaveLength(2);
    expect(s.active).toBe(s.tabs[0].key);
  });

  it("moves to the neighbour when the active tab closes", () => {
    let s = ["a", "b", "c"].reduce((acc, n) => addTab(acc, `C:\\${n}.pdf`), emptyTabs);
    s = { ...s, active: s.tabs[1].key };
    s = closeTab(s, s.tabs[1].key);
    expect(s.tabs.map((t) => t.name)).toEqual(["a.pdf", "c.pdf"]);
    expect(s.active).toBe(s.tabs[1].key);
    s = closeTab(s, s.tabs[1].key);
    expect(s.active).toBe(s.tabs[0].key);
    s = closeTab(s, s.tabs[0].key);
    expect(s).toEqual({ tabs: [], active: null });
  });

  it("keeps the active tab when another closes", () => {
    let s = addTab(addTab(emptyTabs, "C:\\a.pdf"), "C:\\b.pdf");
    s = closeTab(s, s.tabs[0].key);
    expect(s.active).toBe(s.tabs[0].key);
  });

  it("updates one tab only", () => {
    let s = addTab(addTab(emptyTabs, "C:\\a.pdf"), "C:\\b.pdf");
    s = updateTab(s, s.tabs[0].key, { loading: false, locked: true });
    expect(s.tabs[0].locked).toBe(true);
    expect(s.tabs[1].locked).toBeUndefined();
  });

  it("takes the file name from either kind of path", () => {
    expect(fileName("C:\\x\\y\\Report.pdf")).toBe("Report.pdf");
    expect(fileName("/home/x/Report.pdf")).toBe("Report.pdf");
  });
});

describe("save as", () => {
  it("moves the tab to the new file in place", () => {
    let s = addTab(addTab(emptyTabs, "C:\\a.pdf"), "C:\\b.pdf");
    s = moveTab(s, s.tabs[0].key, "D:\\New.pdf");
    expect(s.tabs.map((t) => t.name)).toEqual(["New.pdf", "b.pdf"]);
  });

  it("closes another tab showing the file that was replaced", () => {
    let s = addTab(addTab(emptyTabs, "C:\\a.pdf"), "C:\\b.pdf");
    s = { ...s, active: s.tabs[0].key };
    s = moveTab(s, s.tabs[0].key, "C:\\B.pdf");
    expect(s.tabs.map((t) => t.name)).toEqual(["B.pdf"]);
    expect(s.active).toBe(s.tabs[0].key);
  });

  it("suggests a copy name", () => {
    expect(copyName("C:\\x\\Report.pdf")).toBe("C:\\x\\Report (copy).pdf");
    expect(copyName("C:\\x\\Report.PDF")).toBe("C:\\x\\Report (copy).pdf");
  });
});
