import { useState } from "react";
import { Power, Save } from "lucide-react";
import { adminApi, api } from "../../api";
import type { Setting, SettingValue } from "../../types";
import type { AdminTools } from "./AdminView";
import { useLoad } from "./common";

/** A setting's value as the form holds it: ID lists as comma-separated text. */
const toDraft = (s: Setting): string | boolean =>
  s.kind === "bool" ? !!s.value : Array.isArray(s.value) ? s.value.join(", ") : String(s.value ?? "");

function fromDraft(s: Setting, draft: string | boolean): SettingValue {
  if (s.kind === "bool") return draft as boolean;
  if (s.kind === "ids") return String(draft).split(/[\s,]+/).filter(Boolean);
  if (s.kind.startsWith("int:")) return Number(draft);
  return draft as string;
}

export function SettingsAdmin({ tools }: { tools: AdminTools }) {
  const settings = useLoad(() => adminApi.settings(), []);
  const [edits, setEdits] = useState<Record<string, string | boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [restartNeeded, setRestartNeeded] = useState(false);
  const [restarting, setRestarting] = useState(false);

  const all = settings.data?.groups.flatMap((g) => g.items) ?? [];
  const changed = all.filter((s) => s.key in edits && edits[s.key] !== toDraft(s));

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

  const restart = async () => {
    let playing: string[] = [];
    try {
      playing = (await adminApi.settings()).playing;
    } catch {
      // ask anyway
    }
    tools.confirm({
      title: "Restart YoBot?",
      danger: true,
      body: (
        <>
          {playing.length > 0 && (
            <p><strong>Music is playing in {playing.join(", ")}.</strong> It stops, and the queue is lost.</p>
          )}
          <p>The bot goes offline for a few seconds and starts again. Everyone using this page is logged out, you included.</p>
        </>
      ),
      confirmLabel: "Restart",
      onConfirm: async () => {
        await adminApi.restart();
        setRestarting(true);
        waitForRestart();
      },
    });
  };

  if (restarting) {
    return (
      <div className="panel admin-restarting" aria-busy="true">
        <img src="/yobot.png" alt="" className="boot-logo" />
        <p>Restarting YoBot… This page reloads when it's back.</p>
      </div>
    );
  }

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
        <button type="button" className={`btn small ${restartNeeded ? "primary" : "ghost"}`} onClick={restart}>
          <Power size={15} aria-hidden="true" /> Restart the bot
        </button>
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

function Field({ setting: s, value, onChange }: {
  setting: Setting; value: string | boolean; onChange: (v: string | boolean) => void;
}) {
  const id = `setting-${s.key}`;
  let input: React.ReactNode;
  if (s.kind === "readonly") {
    input = <span className="mono setting-readonly">{String(value)}</span>;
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
  } else {
    input = <input id={id} className={`input${s.kind === "ids" ? " mono" : ""}`} value={value as string} maxLength={s.kind === "ids" ? 1200 : 200}
                   spellCheck={false} onChange={(e) => onChange(e.target.value)} />;
  }
  const names = s.kind === "ids" ? String(value).split(/[\s,]+/).filter(Boolean) : [];
  return (
    <div className="setting">
      <div className="setting-label">
        <label htmlFor={id}>{s.label}</label>
        <span className={`chip small ${s.applies === "live" ? "live" : s.applies === "restart" ? "accent" : ""}`}>
          {s.applies === "live" ? "Live" : s.applies === "restart" ? "After restart" : "Read-only"}
        </span>
      </div>
      {input}
      {names.length > 0 && (
        <div className="chips">
          {names.map((n) => <span key={n} className="chip small">{s.names[n] ?? `Unknown (${n})`}</span>)}
        </div>
      )}
      <p className="muted setting-help">{s.help}</p>
    </div>
  );
}

/** Polls until the bot answers again (after it went away, or after a minute), then reloads to the login. */
function waitForRestart() {
  const started = Date.now();
  let wentAway = false;
  const poll = async () => {
    try {
      await api.me();
    } catch (e) {
      const status = (e as { status?: number }).status;
      // 401: the bot is back (sessions don't survive a restart). Anything else: still down.
      if (status === 401 && (wentAway || Date.now() - started > 4000)) {
        location.reload();
        return;
      }
      if (status !== 401) wentAway = true;
    }
    if (Date.now() - started > 120_000) {
      location.reload();
      return;
    }
    window.setTimeout(poll, 2000);
  };
  window.setTimeout(poll, 2500);
}
