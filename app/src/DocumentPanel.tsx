import { FormEvent, useState } from "react";
import type { Tab } from "./tabs";
import type { DocumentInfo, EditState } from "./engine";

/** Why this document's text can't be edited, or null if it can. */
export function editBlockedReason(info: DocumentInfo): string | null {
  if (info.scanned) return "This PDF is a scan (pictures of pages), so it has no text to edit.";
  if (!info.can_modify) return "This file's security settings don't allow editing.";
  return null;
}

export function changeBlockedReason(info: DocumentInfo): string | null {
  return info.can_modify ? null : "This file's security settings don't allow changes.";
}
import { Viewer } from "./Viewer";

/** What one tab shows: the pages, or why they can't be shown yet. */
export function DocumentPanel({
  tab,
  active,
  onPassword,
  onEdited,
}: {
  tab: Tab;
  active: boolean;
  onPassword: (password: string) => void;
  onEdited: (state: EditState) => void;
}) {
  if (tab.loading) return <p className="hint">Opening {tab.name}…</p>;
  if (tab.locked) return <PasswordForm key={tab.key} tab={tab} onSubmit={onPassword} />;
  if (tab.error || !tab.info)
    return (
      <div className="notice error-notice">
        <strong>{tab.name} could not be opened.</strong>
        <p>{tab.error ?? "Unknown problem."}</p>
      </div>
    );

  const info = tab.info;
  return (
    <div className="document">
      {info.repaired && (
        <p className="notice slim">This file was damaged. It has been repaired for viewing; your original is unchanged.</p>
      )}
      {info.doc_id && (
        <Viewer
          docId={info.doc_id}
          password={tab.password}
          active={active}
          revision={tab.revision ?? 0}
          editBlocked={editBlockedReason(info)}
          changeBlocked={changeBlockedReason(info)}
          onEdited={onEdited}
        />
      )}
    </div>
  );
}

function PasswordForm({ tab, onSubmit }: { tab: Tab; onSubmit: (password: string) => void }) {
  const [password, setPassword] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    if (password) onSubmit(password);
  }
  return (
    <form className="password" onSubmit={submit}>
      <strong>{tab.name} is protected.</strong>
      <p>Enter its password to open it. The password is only used on this PC and is not saved.</p>
      <input
        type="password"
        autoFocus
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        aria-label="Password"
      />
      <button type="submit" disabled={!password}>
        Open
      </button>
      {tab.error && <p className="error">{tab.error}</p>}
    </form>
  );
}
