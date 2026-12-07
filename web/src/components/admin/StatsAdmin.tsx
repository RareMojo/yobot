import { useState } from "react";
import { CalendarRange, Download, Terminal, Trash2, Users } from "lucide-react";
import { adminApi } from "../../api";
import { Avatar } from "../common";
import type { AdminTools } from "./AdminView";
import { dayStart, plural, useLoad } from "./common";

type Table = "music" | "commands";
type Counts = { music?: number; commands?: number };

export function StatsAdmin({ guildId, tools }: { guildId: string; tools: AdminTools }) {
  return (
    <div className="admin-grid">
      <ExportPanel guildId={guildId} />
      <RangePanel guildId={guildId} tools={tools} />
      <PeoplePanel guildId={guildId} tools={tools} />
      <CommandsPanel guildId={guildId} tools={tools} />
    </div>
  );
}

function ExportPanel({ guildId }: { guildId: string }) {
  return (
    <section className="panel">
      <div className="panel-head"><h2><Download size={18} aria-hidden="true" /> Export</h2></div>
      <p className="muted admin-lead">Every row as a CSV file, for a spreadsheet. Times are UTC.</p>
      <div className="admin-actions">
        <a className="btn ghost small" href={adminApi.exportUrl(guildId, "music")} download>Music plays, likes and skips</a>
        <a className="btn ghost small" href={adminApi.exportUrl(guildId, "commands")} download>Command uses</a>
      </div>
    </section>
  );
}

function RangePanel({ guildId, tools }: { guildId: string; tools: AdminTools }) {
  const [from, setFrom] = useState("");
  const [until, setUntil] = useState("");
  const [tables, setTables] = useState<Table[]>(["music"]);
  const [counts, setCounts] = useState<Counts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const body = () => ({ tables, start: dayStart(from) || null, end: dayStart(until, true) || null });
  const reset = () => { setCounts(null); setError(null); };
  const toggle = (t: Table) => { reset(); setTables((ts) => ts.includes(t) ? ts.filter((x) => x !== t) : [...ts, t]); };

  const count = async () => {
    setBusy(true);
    setError(null);
    try {
      setCounts(await adminApi.countRange(guildId, body()));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't count.");
    } finally {
      setBusy(false);
    }
  };

  const total = (counts?.music ?? 0) + (counts?.commands ?? 0);
  const describe = (c: Counts) => [
    c.music !== undefined && plural(c.music, "music row"),
    c.commands !== undefined && plural(c.commands, "command use"),
  ].filter(Boolean).join(" and ");
  const span = from && until ? `from ${from} through ${until}` : from ? `from ${from} on` : until ? `through ${until}` : "from all time";

  const remove = () => tools.confirm({
    title: "Delete these stats?",
    danger: true,
    body: <p>This deletes {describe(counts!)} {span}. It can't be undone here, so back up first if you might want them back.</p>,
    confirmLabel: "Delete",
    typed: !from && !until ? "delete everything" : undefined,
    onConfirm: async () => {
      const r = await adminApi.deleteRange(guildId, body(), counts!);
      reset();
      tools.done(`Deleted ${describe(r.deleted)}.`);
    },
  });

  return (
    <section className="panel">
      <div className="panel-head"><h2><CalendarRange size={18} aria-hidden="true" /> Reset by date</h2></div>
      <p className="muted admin-lead">Delete everything recorded between two days (your local time). Leave a day empty for no limit.</p>
      <div className="admin-form">
        <label className="field"><span className="field-label">From</span>
          <input type="date" className="input" value={from} max={until || undefined} onChange={(e) => { reset(); setFrom(e.target.value); }} />
        </label>
        <label className="field"><span className="field-label">Through</span>
          <input type="date" className="input" value={until} min={from || undefined} onChange={(e) => { reset(); setUntil(e.target.value); }} />
        </label>
      </div>
      <div className="admin-checks">
        <label><input type="checkbox" checked={tables.includes("music")} onChange={() => toggle("music")} /> Music plays, likes and skips</label>
        <label><input type="checkbox" checked={tables.includes("commands")} onChange={() => toggle("commands")} /> Command uses</label>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="admin-actions">
        <button type="button" className="btn ghost small" disabled={!tables.length || busy} onClick={count}>
          {busy ? "Counting…" : "Count"}
        </button>
        {counts && (
          <>
            <span className="muted">{total ? describe(counts) : "Nothing in that range."}</span>
            {total > 0 && <button type="button" className="btn danger small" onClick={remove}><Trash2 size={15} aria-hidden="true" /> Delete</button>}
          </>
        )}
      </div>
    </section>
  );
}

function PeoplePanel({ guildId, tools }: { guildId: string; tools: AdminTools }) {
  const { data, error, loading, reload } = useLoad(() => adminApi.people(guildId), [guildId]);
  const erase = (id: string, name: string, music: number, commands: number) => tools.confirm({
    title: `Erase ${name}'s data?`,
    danger: true,
    body: (
      <p>
        This deletes {plural(music, "music row")} and {plural(commands, "command use")} by {name} in this
        server, including their plays in the trash. It can't be undone here.
      </p>
    ),
    confirmLabel: "Erase",
    typed: "erase",
    onConfirm: async () => {
      const r = await adminApi.erasePerson(guildId, id);
      reload();
      tools.done(`Erased ${name}: ${plural(r.music, "music row")} and ${plural(r.commands, "command use")}.`);
    },
  });
  return (
    <section className="panel">
      <div className="panel-head"><h2><Users size={18} aria-hidden="true" /> People</h2></div>
      <p className="muted admin-lead">Everyone with stats in this server. Erasing removes all of a person's rows.</p>
      {error && <p className="error">{error}</p>}
      {loading && !data ? <p className="muted">Loading…</p> : data && !data.length ? <p className="muted">No one yet.</p> : (
        <ul className="admin-list">
          {data?.map((p) => (
            <li key={p.id ?? p.name}>
              <Avatar person={p} size={28} />
              <span className="admin-list-main">{p.name}</span>
              <span className="muted admin-list-meta">{plural(p.music, "music row")} · {plural(p.commands, "command")}</span>
              {p.id && (
                <button type="button" className="btn ghost small" onClick={() => erase(p.id!, p.name, p.music, p.commands)}>Erase</button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CommandsPanel({ guildId, tools }: { guildId: string; tools: AdminTools }) {
  const { data, error, loading, reload } = useLoad(() => adminApi.commands(guildId), [guildId]);
  const reset = (name?: string) => tools.confirm({
    title: name ? `Reset /${name}?` : "Reset all command stats?",
    danger: true,
    body: <p>{name ? `This deletes every recorded use of /${name} in this server.` : "This deletes every recorded command use in this server."} It can't be undone here.</p>,
    confirmLabel: "Reset",
    typed: name ? undefined : "reset",
    onConfirm: async () => {
      const r = await adminApi.resetCommands(guildId, name);
      reload();
      tools.done(`Deleted ${plural(r.deleted, "command use")}.`);
    },
  });
  return (
    <section className="panel">
      <div className="panel-head">
        <h2><Terminal size={18} aria-hidden="true" /> Commands</h2>
        {!!data?.length && <button type="button" className="btn ghost small" onClick={() => reset()}>Reset all</button>}
      </div>
      {error && <p className="error">{error}</p>}
      {loading && !data ? <p className="muted">Loading…</p> : data && !data.length ? <p className="muted">No commands recorded.</p> : (
        <ul className="admin-list">
          {data?.map((c) => (
            <li key={c.name}>
              <span className="admin-list-main mono">/{c.name}</span>
              <span className="muted admin-list-meta">{plural(c.count, "use")}</span>
              <button type="button" className="btn ghost small" onClick={() => reset(c.name)}>Reset</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
