import { FormEvent, useState } from "react";
import { formatSize } from "./engine";
import type { Tab } from "./tabs";

/** What one tab shows. Page viewing replaces the details list in the next step. */
export function DocumentPanel({ tab, onPassword }: { tab: Tab; onPassword: (password: string) => void }) {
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
    <div>
      {info.repaired && (
        <p className="notice">This file was damaged. It has been repaired for viewing; your original is unchanged.</p>
      )}
      <dl className="facts">
        <dt>File</dt>
        <dd>{info.path}</dd>
        <dt>Size</dt>
        <dd>{formatSize(info.size_bytes)}</dd>
        <dt>Pages</dt>
        <dd>{info.page_count}</dd>
        {info.title && (
          <>
            <dt>Title</dt>
            <dd>{info.title}</dd>
          </>
        )}
        {info.author && (
          <>
            <dt>Author</dt>
            <dd>{info.author}</dd>
          </>
        )}
        <dt>Editing</dt>
        <dd>{info.can_modify ? "Allowed" : "Not allowed by the file's security settings"}</dd>
      </dl>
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
