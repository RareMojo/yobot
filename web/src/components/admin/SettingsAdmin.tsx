import { useState } from "react";
import { Power, Save, X } from "lucide-react";
import { adminApi } from "../../api";
import type { Setting, SettingValue } from "../../types";
import type { AdminTools } from "./AdminView";
import { useLoad } from "./common";
import { RestartButton } from "./RestartButton";

type Draft = string | boolean | string[];
const ID_RE = /^\d{15,21}$/;

/** A setting's value as the form holds it: numbers as text, ID lists as arrays. */
const toDraft = (s: Setting): Draft =>
  s.kind === "bool" ? !!s.value : Array.isArray(s.value) ? s.value.map(String) : String(s.value ?? "");

function fromDraft(s: Setting, draft: Draft): SettingValue {
  if (s.kind.startsWith("int:")) return Number(draft);
  return draft;
}

const same = (a: Draft, b: Draft) => JSON.stringify(a) === JSON.stringify(b);

/** Every setting in config.json (owner only). */
export function SettingsAdmin({ tools }: { tools: AdminTools }) {
  const settings = useLoad(() => adminApi.settings(), []);
  const [edits, setEdits] = useState<Record<string, Draft>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [restartNeeded, setRestartNeeded] = useState(false);

  const all = settings.data?.groups.flatMap((g) => g.items) ?? [];
  const changed = all.filter((s) => s.key in edits && !same(edits[s.key], toDraft(s)));

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const r = await adminApi.saveSettings(Object.fromEntries(changed.map((s) => [s.key, fromDraft(s, edits[s.key])])));
      setEdits({});
      settings.reload();
      if (r.restart_needed.length) setRestartNeeded(true);
      const labels = (keys: string[]) => keys.map((k) => all.find((s) => s.key === k)?.label ?? k).join(", ");
      tools.done(!r.changed.length ? "Nothing changed."
        : `Saved ${labels(r.changed)}.${r.restart_needed.length ? ` ${labels(r.restart_needed)} ${r.restart_needed.length === 1 ? "takes" : "take"} effect after a restart.` : ""}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="admin-stack">
      {settings.error && <p className="error">{settings.error}</p>}
      {settings.loading && !settings.data && <p className="muted">Loading…</p>}
      {settings.data?.groups.map((group) => (
        <section key={group.title} className="panel">
          <div className="panel-head"><h2>{group.title}</h2></div>
          <div className="settings">
            {group.items.map((s) => (
              <Field key={s.key} setting={s} value={edits[s.key] ?? toDraft(s)}
                     onChange={(v) => setEdits((e) => ({ ...e, [s.key]: v }))} />
            ))}
          </div>
        </section>
      ))}
      {settings.data && Object.keys(settings.data.other).length > 0 && (
        <section className="panel">
          <div className="panel-head"><h2>Other</h2></div>
          <p className="muted admin-lead">In configs/config.json but not editable here.</p>
          <dl className="admin-facts">
            {Object.entries(settings.data.other).map(([k, v]) => (
              <div key={k}><dt className="mono">{k}</dt><dd className="mono">{JSON.stringify(v)}</dd></div>
            ))}
          </dl>
        </section>
      )}
      <section className="panel">
        <div className="panel-head"><h2><Power size={18} aria-hidden="true" /> Restart</h2></div>
        <p className="muted admin-lead">
          {restartNeeded ? "Some saved settings wait for a restart." : "Settings marked “After restart” take effect the next time the bot starts."}
        </p>
        <RestartButton tools={tools} primary={restartNeeded} />
      </section>

      {changed.length > 0 && (
        <div className="admin-savebar" role="region" aria-label="Unsaved settings">
          <span>{changed.length === 1 ? "1 unsaved change" : `${changed.length} unsaved changes`}</span>
          {error && <span className="error-text">{error}</span>}
          <div className="spacer" />
          <button type="button" className="btn ghost small" disabled={saving} onClick={() => { setEdits({}); setError(null); }}>Discard</button>
          <button type="button" className="btn primary small" disabled={saving} onClick={save}>
            <Save size={15} aria-hidden="true" /> {saving ? "Saving…" : "Save"}
          </button>
        </div>
      )}
    </div>
  );
}

function Field({ setting: s, value, onChange }: { setting: Setting; value: Draft; onChange: (v: Draft) => void }) {
  const id = `setting-${s.key}`;
  let input: React.ReactNode;
  if (s.locked) {
    input = <span className="setting-readonly mono">{String(value)}</span>;
  } else if (s.kind === "bool") {
    input = (
      <label className="switch">
        <input id={id} type="checkbox" checked={value as boolean} onChange={(e) => onChange(e.target.checked)} />
        <span>{value ? "On" : "Off"}</span>
      </label>
    );
  } else if (s.kind.startsWith("choice:")) {
    input = (
      <select id={id} className="input" value={value as string} onChange={(e) => onChange(e.target.value)}>
        {s.kind.slice(7).split("|").map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  } else if (s.kind.startsWith("int:")) {
    const [min, max] = s.kind.split(":").slice(1).map(Number);
    input = <input id={id} type="number" className="input narrow" min={min} max={max} step={1} value={value as string}
                   onChange={(e) => onChange(e.target.value)} />;
  } else if (s.kind === "ids") {
    input = <IdList id={id} ids={value as string[]} names={s.names} onChange={onChange}
                    noun={s.key === "music_channel_ids" ? "channel" : "server"} />;
  } else {
    input = <input id={id} className="input" value={value as string} maxLength={200} spellCheck={false}
                   onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <div className="setting">
      <div className="setting-label">
        <label htmlFor={id}>{s.label}</label>
        <span className={`chip small ${s.locked ? "" : s.applies === "live" ? "live" : "accent"}`}>
          {s.locked ? "Read-only" : s.applies === "live" ? "Live" : "After restart"}
        </span>
      </div>
      {input}
      <p className="muted setting-help">{s.help}</p>
    </div>
  );
}

/** A list of Discord IDs as chips: type or paste an ID and press Enter to add it, × to remove one. */
function IdList({ id, ids, names, noun, onChange }: {
  id: string; ids: string[]; names: Record<string, string>; noun: string; onChange: (ids: string[]) => void;
}) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const add = () => {
    const parts = text.split(/[\s,]+/).filter(Boolean);
    if (!parts.length) return;
    const bad = parts.find((p) => !ID_RE.test(p));
    if (bad) {
      setError(`“${bad}” isn't a Discord ID: copy it with Developer Mode on (right-click → Copy ID).`);
      return;
    }
    const fresh = parts.filter((p) => !ids.includes(p));
    if (!fresh.length) {
      setError(`That ${noun} is already in the list.`);
      return;
    }
    onChange([...ids, ...fresh]);
    setText("");
    setError(null);
  };

  return (
    <div className="idlist">
      {ids.length > 0 && (
        <ul className="idlist-chips">
          {ids.map((i) => (
            <li key={i} className="chip">
              <span title={names[i] ? i : `YoBot can't see this ${noun} (yet)`}>
                {names[i] ?? <>{noun === "server" ? "Server" : "Channel"} <span className="mono">{i}</span></>}
              </span>
              <button type="button" aria-label={`Remove ${names[i] ?? i}`} title="Remove"
                      onClick={() => { onChange(ids.filter((x) => x !== i)); setError(null); }}><X size={13} /></button>
            </li>
          ))}
        </ul>
      )}
      <div className="idlist-add">
        <input id={id} className="input mono" value={text} inputMode="numeric" spellCheck={false} maxLength={400}
               placeholder={`Paste a ${noun} ID and press Enter`}
               onChange={(e) => { setText(e.target.value); setError(null); }}
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
        <button type="button" className="btn ghost small" disabled={!text.trim()} onClick={add}>Add</button>
      </div>
      {error && <p className="error-text setting-help">{error}</p>}
    </div>
  );
}
