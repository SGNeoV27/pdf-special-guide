import { useEffect, useRef, useState } from "react";

export interface MenuItem {
  label: string;
  shortcut?: string;
  disabled?: boolean;
  checked?: boolean;
  run: () => void;
}
export type MenuEntry = MenuItem | "separator";
export interface Menu {
  label: string;
  items: MenuEntry[];
}

/**
 * The app's menu bar. Works with the mouse and the keyboard: Alt or F10 moves
 * into it, arrow keys move around, Enter runs, Escape leaves.
 */
export function Menubar({ menus }: { menus: Menu[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const [focusItem, setFocusItem] = useState(0);
  const barRef = useRef<HTMLDivElement>(null);

  const items = (m: number) => menus[m].items;
  const runnable = (m: number) =>
    items(m)
      .map((it, i) => ({ it, i }))
      .filter((x): x is { it: MenuItem; i: number } => x.it !== "separator" && !x.it.disabled)
      .map((x) => x.i);

  function openMenu(m: number) {
    setOpen(m);
    setFocusItem(runnable(m)[0] ?? -1);
  }

  function close() {
    setOpen(null);
  }

  // Click elsewhere closes the menu.
  useEffect(() => {
    if (open === null) return;
    function onDown(e: MouseEvent) {
      if (!barRef.current?.contains(e.target as Node)) close();
    }
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  // Alt (on its own) or F10 opens the first menu.
  useEffect(() => {
    let altAlone = false;
    function onDown(e: KeyboardEvent) {
      altAlone = e.key === "Alt" && !e.ctrlKey && !e.shiftKey;
      if (e.key === "F10" && !e.shiftKey) {
        e.preventDefault();
        if (open === null) openMenu(0);
        else close();
      }
    }
    function onUp(e: KeyboardEvent) {
      if (e.key === "Alt" && altAlone) {
        e.preventDefault();
        if (open === null) openMenu(0);
        else close();
      }
      altAlone = false;
    }
    window.addEventListener("keydown", onDown);
    window.addEventListener("keyup", onUp);
    return () => {
      window.removeEventListener("keydown", onDown);
      window.removeEventListener("keyup", onUp);
    };
  });

  // Keys while a menu is open.
  useEffect(() => {
    if (open === null) return;
    const m = open;
    function onKey(e: KeyboardEvent) {
      const list = runnable(m);
      const pos = list.indexOf(focusItem);
      if (e.key === "Escape") close();
      else if (e.key === "ArrowRight") openMenu((m + 1) % menus.length);
      else if (e.key === "ArrowLeft") openMenu((m - 1 + menus.length) % menus.length);
      else if (e.key === "ArrowDown") setFocusItem(list[(pos + 1) % list.length] ?? -1);
      else if (e.key === "ArrowUp") setFocusItem(list[(pos - 1 + list.length) % list.length] ?? -1);
      else if (e.key === "Enter" || e.key === " ") {
        const item = items(m)[focusItem];
        if (item && item !== "separator" && !item.disabled) {
          close();
          item.run();
        }
      } else return;
      e.preventDefault();
      e.stopPropagation();
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  return (
    <div className="menubar" role="menubar" ref={barRef}>
      {menus.map((menu, m) => (
        <div key={menu.label} className="menu">
          <button
            role="menuitem"
            aria-haspopup="menu"
            aria-expanded={open === m}
            className={open === m ? "open" : ""}
            onMouseDown={(e) => {
              e.preventDefault();
              if (open === m) close();
              else openMenu(m);
            }}
            onMouseEnter={() => open !== null && open !== m && openMenu(m)}
          >
            {menu.label}
          </button>
          {open === m && (
            <ul className="menu-list" role="menu" aria-label={menu.label}>
              {menu.items.map((item, i) =>
                item === "separator" ? (
                  <li key={i} role="separator" className="menu-sep" />
                ) : (
                  <li
                    key={i}
                    role={item.checked === undefined ? "menuitem" : "menuitemradio"}
                    aria-checked={item.checked}
                    aria-disabled={item.disabled}
                    className={`menu-item ${i === focusItem ? "focus" : ""} ${item.disabled ? "disabled" : ""}`}
                    onMouseEnter={() => !item.disabled && setFocusItem(i)}
                    onMouseUp={() => {
                      if (item.disabled) return;
                      close();
                      item.run();
                    }}
                  >
                    <span className="menu-check">{item.checked ? "✓" : ""}</span>
                    <span className="menu-label">{item.label}</span>
                    <span className="menu-shortcut">{item.shortcut ?? ""}</span>
                  </li>
                ),
              )}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}
