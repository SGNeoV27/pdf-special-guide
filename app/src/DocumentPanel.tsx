import { FormEvent, useState } from "react";
import type { Tab } from "./tabs";
import { Viewer } from "./Viewer";

/** What one tab shows: the pages, or why they can't be shown yet. */
export function DocumentPanel({
  tab,
  active,
  onPassword,
}: {
  tab: Tab;
  active: boolean;
  onPassword: (password: string) => void;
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
      {info.doc_id && <Viewer docId={info.doc_id} password={tab.password} active={active} />}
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
