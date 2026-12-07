import { useCallback, useEffect, useRef, useState } from "react";
import { TriangleAlert } from "lucide-react";

/** What a confirm dialog asks. `typed`: text the owner must type to enable the button. */
export interface ConfirmSpec {
  title: string;
  body: React.ReactNode;
  confirmLabel: string;
  danger?: boolean;
  typed?: string;
  onConfirm: () => Promise<void>;
}

export function Confirm({ spec, onClose }: { spec: ConfirmSpec; onClose: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = useRef<HTMLInputElement & HTMLButtonElement>(null);

  useEffect(() => {
    first.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const ready = !spec.typed || text.trim() === spec.typed;
  const go = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await spec.onConfirm();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="confirm-title">
        <h2 id="confirm-title" className="modal-title">
          {spec.danger && <TriangleAlert size={20} aria-hidden="true" />} {spec.title}
        </h2>
        <div className="modal-body">{spec.body}</div>
        {spec.typed && (
          <label className="field">
            <span className="field-label">Type <code>{spec.typed}</code> to confirm</span>
            <input ref={first} className="input" value={text} onChange={(e) => setText(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter") go(); }} autoComplete="off" spellCheck={false} />
          </label>
        )}
        {error && <p className="error">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose} disabled={busy}>Cancel</button>
          <button ref={spec.typed ? undefined : first} type="button" className={`btn ${spec.danger ? "danger" : "primary"}`}
                  disabled={!ready || busy} onClick={go}>
            {busy ? "Working…" : spec.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Loads data with `fn` whenever `deps` change; `reload()` fetches again. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(fn, deps);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    load()
      .then((d) => { if (!cancelled) { setData(d); setError(null); } })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load this."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [load, tick]);
  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}

/** A local calendar day (YYYY-MM-DD from a date input) as the UTC instant it starts, or the next day's start. */
export function dayStart(day: string, next = false): string {
  if (!day) return "";
  const d = new Date(`${day}T00:00:00`);
  if (next) d.setDate(d.getDate() + 1);
  return d.toISOString();
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatWhen(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function plural(n: number, word: string): string {
  return `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
}
