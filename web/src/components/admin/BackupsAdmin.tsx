import { useState } from "react";
import { Cloud, DatabaseBackup, Download, HardDrive, RotateCcw, Trash2 } from "lucide-react";
import { adminApi } from "../../api";
import type { BackupFile } from "../../types";
import type { AdminTools } from "./AdminView";
import { formatBytes, formatWhen, plural, useLoad } from "./common";

type Where = "local" | "remote";

const TABLE_NAMES: Record<string, string> = {
  music_actions: "music plays, likes and skips",
  command_usage: "command uses",
  quotes: "quotes",
};

/** Admins can back up, download and restore; only the owner deletes backups. */
export function BackupsAdmin({ tools, isOwner }: { tools: AdminTools; isOwner: boolean }) {
  const status = useLoad(() => adminApi.backups(), []);
  const [remote, setRemote] = useState<BackupFile[] | null>(null);
  const [remoteError, setRemoteError] = useState<string | null>(null);
  const [remoteLoading, setRemoteLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [busyName, setBusyName] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRemote = async () => {
    setRemoteLoading(true);
    setRemoteError(null);
    try {
      setRemote(await adminApi.remoteBackups());
    } catch (e) {
      setRemoteError(e instanceof Error ? e.message : "Couldn't list the remote.");
    } finally {
      setRemoteLoading(false);
    }
  };

  const runNow = async () => {
    setRunning(true);
    setError(null);
    try {
      const r = await adminApi.runBackup();
      if (r.ok) tools.done(r.message);
      else setError(r.message);
      status.reload();
      if (remote) loadRemote();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The backup failed.");
    } finally {
      setRunning(false);
    }
  };

  /** Checks the backup first (it must open and hold the stats), then asks. */
  const restore = async (file: BackupFile, where: Where) => {
    setBusyName(file.name);
    setError(null);
    let counts: Record<string, number>;
    try {
      counts = (await adminApi.checkBackup(file.name, where)).counts;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't check that backup.");
      return;
    } finally {
      setBusyName(null);
    }
    tools.confirm({
      title: "Restore this backup?",
      danger: true,
      body: (
        <>
          <p>
            The stats go back to how they were on <strong>{formatWhen(file.time)}</strong>. Everything recorded since
            then is replaced. A backup of the stats as they are now is made first, so you can undo this by restoring it.
          </p>
          <p className="muted">This backup holds:</p>
          <ul className="admin-counts">
            {Object.entries(counts).filter(([table]) => !table.startsWith("trash_")).map(([table, n]) => <li key={table}>{plural(n, "row")} of {TABLE_NAMES[table] ?? table}</li>)}
          </ul>
        </>
      ),
      confirmLabel: "Restore",
      typed: "restore",
      onConfirm: async () => {
        const r = await adminApi.restoreBackup(file.name, where);
        status.reload();
        tools.done(`Restored ${file.name}. The stats before it were saved as ${r.safety}.`);
      },
    });
  };

  const remove = (file: BackupFile, where: Where) => tools.confirm({
    title: "Delete this backup?",
    danger: true,
    body: <p>{file.name} is deleted {where === "remote" ? "from the remote" : "from the bot's machine"}. This can't be undone.</p>,
    confirmLabel: "Delete",
    onConfirm: async () => {
      await adminApi.deleteBackup(file.name, where);
      if (where === "remote") setRemote((list) => list?.filter((f) => f.name !== file.name) ?? null);
      else status.reload();
      tools.done(`Deleted ${file.name}.`);
    },
  });

  const s = status.data;
  const row = (file: BackupFile, where: Where) => (
    <li key={file.name}>
      <div className="admin-list-main">
        <span>{formatWhen(file.time)}</span>
        <span className="muted admin-play-meta mono">{file.name} · {formatBytes(file.size)}</span>
      </div>
      {where === "local" && (
        <a className="icon-btn small" href={adminApi.downloadUrl(file.name)} download title="Download" aria-label={`Download ${file.name}`}>
          <Download />
        </a>
      )}
      <button type="button" className="btn ghost small" disabled={busyName !== null} onClick={() => restore(file, where)}>
        <RotateCcw size={14} aria-hidden="true" /> {busyName === file.name ? "Checking…" : "Restore"}
      </button>
      {isOwner && (
        <button type="button" className="icon-btn small" title="Delete" aria-label={`Delete ${file.name}`} onClick={() => remove(file, where)}>
          <Trash2 />
        </button>
      )}
    </li>
  );

  return (
    <div className="admin-stack">
      <section className="panel">
        <div className="panel-head">
          <h2><DatabaseBackup size={18} aria-hidden="true" /> Backups</h2>
          <button type="button" className="btn primary small" disabled={running} onClick={runNow}>
            {running ? "Backing up…" : "Back up now"}
          </button>
        </div>
        {status.error && <p className="error">{status.error}</p>}
        {error && <p className="error">{error}</p>}
        {s && (
          <dl className="admin-facts">
            <div><dt>Schedule</dt><dd>{s.enabled ? `Every ${plural(s.interval_hours, "hour")}` : "Off"}</dd></div>
            {s.enabled && s.next_run && <div><dt>Next</dt><dd>{formatWhen(s.next_run)}</dd></div>}
            <div><dt>Last</dt><dd>{s.last ? <><span className={s.last.ok ? "" : "error-text"}>{s.last.message}</span> <span className="muted">({formatWhen(s.last.time)})</span></> : <span className="muted">None since the bot started</span>}</dd></div>
            <div><dt>Kept here</dt><dd>The newest {s.keep}</dd></div>
            <div><dt>Remote</dt><dd>{s.remote ? <><span className="mono">{s.remote}</span> <span className="muted">(kept {s.remote_keep_days} days)</span></> : <span className="muted">None</span>}
              {s.remote && !s.rclone && <span className="error-text"> · rclone isn't installed</span>}</dd></div>
          </dl>
        )}
        <p className="muted admin-lead">{isOwner ? "Change the schedule under Settings." : "Only the owner can change the schedule or delete backups."}</p>
      </section>

      <section className="panel">
        <div className="panel-head"><h2><HardDrive size={18} aria-hidden="true" /> On the bot's machine</h2></div>
        {status.loading && !s ? <p className="muted">Loading…</p> : !s?.local.length ? <p className="muted">No backups yet.</p> : (
          <ul className="admin-list">{s.local.map((f) => row(f, "local"))}</ul>
        )}
      </section>

      {s?.remote && (
        <section className="panel">
          <div className="panel-head">
            <h2><Cloud size={18} aria-hidden="true" /> On the remote</h2>
            <button type="button" className="btn ghost small" disabled={remoteLoading || !s.rclone} onClick={loadRemote}>
              {remoteLoading ? "Loading…" : remote ? "Refresh" : "Show"}
            </button>
          </div>
          {remoteError && <p className="error">{remoteError}</p>}
          {remote === null ? <p className="muted">Listing the remote takes a few seconds.</p>
            : !remote.length ? <p className="muted">No backups there.</p>
            : <ul className="admin-list">{remote.map((f) => row(f, "remote"))}</ul>}
        </section>
      )}
    </div>
  );
}
