import { useEffect, useState } from "react";
import { Globe, History as HistoryIcon, Search, Trash2, Undo2 } from "lucide-react";
import { adminApi } from "../../api";
import type { AdminPlay, PlayFilters } from "../../types";
import { Avatar } from "../common";
import type { AdminTools } from "./AdminView";
import { dayStart, formatWhen, plural, useLoad } from "./common";

const NO_FILTERS = { q: "", user: "", from: "", until: "" };
const MAX_IDS = 500; // the server takes at most this many ids per delete

export function HistoryAdmin({ guildId, tools }: { guildId: string; tools: AdminTools }) {
  const trash = useLoad(() => adminApi.trash(guildId), [guildId]);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [restored, setRestored] = useState(0);
  return (
    <div className="admin-stack">
      <PlaysPanel guildId={guildId} tools={tools} onDeleted={trash.reload} version={restored} />
      <section className="panel">
        <div className="panel-head"><h2><Undo2 size={18} aria-hidden="true" /> Recently deleted</h2></div>
        <p className="muted admin-lead">Deleted plays, with the likes and skips made while they played, stay here for 7 days.</p>
        {(trash.error || restoreError) && <p className="error">{trash.error || restoreError}</p>}
        {trash.loading && !trash.data ? <p className="muted">Loading…</p> : !trash.data?.length ? <p className="muted">Nothing deleted lately.</p> : (
          <ul className="admin-list">
            {trash.data.map((b) => (
              <li key={b.id}>
                <span className="admin-list-main">{b.description}</span>
                <span className="muted admin-list-meta">
                  {plural(b.plays, "play")}{b.rows > b.plays ? ` + ${plural(b.rows - b.plays, "like/skip")}` : ""} · {formatWhen(b.deleted_at)}
                </span>
                <button type="button" className="btn ghost small" onClick={async () => {
                  setRestoreError(null);
                  try {
                    const r = await adminApi.restoreTrash(guildId, b.id);
                    trash.reload();
                    setRestored((n) => n + 1);
                    tools.done(`Restored ${plural(r.rows, "row")}.`);
                  } catch (e) {
                    setRestoreError(e instanceof Error ? e.message : "Couldn't restore.");
                  }
                }}>Restore</button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function PlaysPanel({ guildId, tools, onDeleted, version }: {
  guildId: string; tools: AdminTools; onDeleted: () => void; version: number;
}) {
  const people = useLoad(() => adminApi.people(guildId), [guildId]);
  const [draft, setDraft] = useState(NO_FILTERS);
  const [applied, setApplied] = useState(NO_FILTERS);
  const filters: PlayFilters = {
    q: applied.q.trim(), user: applied.user, start: dayStart(applied.from), end: dayStart(applied.until, true),
  };
  const filtered = !!(filters.q || filters.user || filters.start || filters.end);

  const [items, setItems] = useState<AdminPlay[]>([]);
  const [more, setMore] = useState(false);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [tick, setTick] = useState(0);
  const key = JSON.stringify(filters);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setSelected(new Set());
    adminApi.plays(guildId, JSON.parse(key))
      .then((r) => { if (!cancelled) { setItems(r.items); setMore(r.more); setTotal(r.total); setError(null); } })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load the plays."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [guildId, key, tick, version]);

  const loadMore = async () => {
    setLoading(true);
    try {
      const r = await adminApi.plays(guildId, filters, items[items.length - 1]?.id);
      setItems((prev) => [...prev, ...r.items]);
      setMore(r.more);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load more.");
    } finally {
      setLoading(false);
    }
  };

  const refresh = () => { setTick((t) => t + 1); onDeleted(); };
  const deleted = (r: { plays: number; rows: number }) => {
    refresh();
    const extra = r.rows - r.plays;
    tools.done(`Deleted ${plural(r.plays, "play")}${extra > 0 ? ` and ${plural(extra, "like/skip")}` : ""}. Undo it under Recently deleted.`);
  };

  const deleteIds = (ids: number[], what: string) => tools.confirm({
    title: `Delete ${what}?`,
    danger: true,
    body: <p>The likes and skips made while {ids.length === 1 ? "it" : "they"} played go too. You can restore them for 7 days.</p>,
    confirmLabel: "Delete",
    onConfirm: async () => deleted(await adminApi.deletePlays(guildId, ids)),
  });

  const deleteAll = () => tools.confirm({
    title: `Delete ${filtered ? "all " : ""}${plural(total, "play")}${filtered ? " that match" : ""}?`,
    danger: true,
    body: (
      <p>
        {filtered ? "Every play matching the filters" : "Every play in this server's history"}, with the likes and skips
        made while they played. You can restore them for 7 days.
      </p>
    ),
    confirmLabel: `Delete ${plural(total, "play")}`,
    typed: !filtered || total > 100 ? `delete ${total}` : undefined,
    onConfirm: async () => deleted(await adminApi.deleteMatching(guildId, filters, total)),
  });

  const toggle = (id: number) => setSelected((s) => {
    const next = new Set(s);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const allShown = items.length > 0 && items.every((p) => selected.has(p.id));
  const apply = (e?: React.FormEvent) => { e?.preventDefault(); setApplied(draft); };

  return (
    <section className="panel">
      <div className="panel-head">
        <h2><HistoryIcon size={18} aria-hidden="true" /> Plays</h2>
        <span className="muted">{loading && !items.length ? "" : `${total.toLocaleString()} ${filtered ? (total === 1 ? "match" : "matches") : (total === 1 ? "play" : "plays")}`}</span>
      </div>
      <form className="admin-form admin-filters" onSubmit={apply}>
        <label className="field grow"><span className="field-label">Title</span>
          <span className="input with-icon"><Search size={15} aria-hidden="true" />
            <input value={draft.q} onChange={(e) => setDraft({ ...draft, q: e.target.value })} placeholder="Words in the title" maxLength={200} />
          </span>
        </label>
        <label className="field"><span className="field-label">Requested by</span>
          <select className="input" value={draft.user} onChange={(e) => setDraft({ ...draft, user: e.target.value })}>
            <option value="">Anyone</option>
            {people.data?.filter((p) => p.id && p.music).map((p) => <option key={p.id} value={p.id!}>{p.name}</option>)}
          </select>
        </label>
        <label className="field"><span className="field-label">From</span>
          <input type="date" className="input" value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
        </label>
        <label className="field"><span className="field-label">Through</span>
          <input type="date" className="input" value={draft.until} onChange={(e) => setDraft({ ...draft, until: e.target.value })} />
        </label>
        <div className="admin-actions">
          <button type="submit" className="btn primary small">Filter</button>
          {(filtered || JSON.stringify(draft) !== JSON.stringify(NO_FILTERS)) && (
            <button type="button" className="btn ghost small" onClick={() => { setDraft(NO_FILTERS); setApplied(NO_FILTERS); }}>Clear</button>
          )}
        </div>
      </form>

      <div className="admin-actions admin-bulk">
        <label className="admin-check-all">
          <input type="checkbox" checked={allShown} disabled={!items.length}
                 onChange={() => setSelected(allShown ? new Set() : new Set(items.slice(0, MAX_IDS).map((p) => p.id)))} /> Select shown
        </label>
        <button type="button" className="btn ghost small" disabled={!selected.size}
                onClick={() => deleteIds([...selected], plural(selected.size, "selected play"))}>
          <Trash2 size={15} aria-hidden="true" /> Delete selected{selected.size ? ` (${selected.size})` : ""}
        </button>
        <button type="button" className="btn danger small" disabled={!total || loading} onClick={deleteAll}>
          <Trash2 size={15} aria-hidden="true" /> Delete all {total ? total.toLocaleString() : ""}
        </button>
      </div>

      {error && <p className="error">{error}</p>}
      {!loading && !items.length ? <p className="muted">{filtered ? "No plays match." : "No plays yet."}</p> : (
        <ul className="admin-list admin-plays" aria-busy={loading}>
          {items.map((p) => (
            <li key={p.id} className={selected.has(p.id) ? "selected" : ""}>
              <input type="checkbox" checked={selected.has(p.id)} aria-label={`Select ${p.title}`}
                     disabled={!selected.has(p.id) && selected.size >= MAX_IDS} onChange={() => toggle(p.id)} />
              <div className="admin-list-main">
                <a href={p.url} target="_blank" rel="noreferrer" className="admin-play-title">{p.title}</a>
                <span className="muted admin-play-meta">
                  <Avatar person={p.requester} size={16} /> {p.requester.name} · {formatWhen(p.played_at)}
                  {p.source === "web" && <span className="chip small" title="Played in the browser"><Globe size={11} aria-hidden="true" /> Web</span>}
                </span>
              </div>
              <button type="button" className="icon-btn small" title="Delete this play" aria-label={`Delete ${p.title}`}
                      onClick={() => deleteIds([p.id], "this play")}><Trash2 /></button>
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
