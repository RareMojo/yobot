import { useEffect, useState } from "react";
import { ScrollText, ShieldAlert } from "lucide-react";
import { adminApi } from "../../api";
import type { AuditEntry } from "../../types";
import { Toggle } from "../common";
import { formatWhen } from "./common";

/** The owner-only audit log: every admin action and every refused attempt, newest first. */
export function AuditAdmin() {
  const [deniedOnly, setDeniedOnly] = useState(false);
  const [items, setItems] = useState<AuditEntry[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    adminApi.audit(deniedOnly)
      .then((r) => { if (!cancelled) { setItems(r.items); setMore(r.more); setError(null); } })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load the audit log."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [deniedOnly]);

  const loadMore = async () => {
    setLoading(true);
    try {
      const r = await adminApi.audit(deniedOnly, items[items.length - 1]?.id);
      setItems((prev) => [...prev, ...r.items]);
      setMore(r.more);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load more.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="panel">
      <div className="panel-head">
        <h2><ScrollText size={18} aria-hidden="true" /> Audit log</h2>
        <Toggle value={deniedOnly ? "denied" : "all"} onChange={(v) => setDeniedOnly(v === "denied")} label="Show"
                options={[["all", "Everything"], ["denied", "Refused only"]]} />
      </div>
      <p className="muted admin-lead">
        Who changed what on this page, and every attempt that was refused, for a year. Only you can see this.
        It's kept apart from the stats, so restoring a backup doesn't change it.
      </p>
      {error && <p className="error">{error}</p>}
      {!loading && !items.length ? <p className="muted">{deniedOnly ? "Nothing refused." : "Nothing yet."}</p> : (
        <ul className="admin-list audit-list" aria-busy={loading}>
          {items.map((e) => (
            <li key={e.id} className={e.denied ? "denied" : ""}>
              <div className="admin-list-main">
                <span className="audit-head">
                  {e.denied && <span className="chip small danger"><ShieldAlert size={11} aria-hidden="true" /> Refused</span>}
                  <strong>{e.action}</strong>
                  <span className="muted">by {e.user_name}</span>
                </span>
                {e.details && <span className="audit-details">{e.details}</span>}
                <span className="muted admin-play-meta">
                  {formatWhen(e.at)}{e.guild_name ? ` · ${e.guild_name}` : ""} · <span className="mono">{e.user_id}</span>
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {more && (
        <button type="button" className="btn ghost small admin-more" disabled={loading} onClick={loadMore}>
          {loading ? "Loading…" : "Show more"}
        </button>
      )}
    </section>
  );
}
