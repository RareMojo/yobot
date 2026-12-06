import { useEffect, useState } from "react";
import type { Action, PlayerState } from "../types";

interface Props {
  state: PlayerState;
  act: (action: Action, body?: object) => Promise<boolean>;
}

export function Controls({ state, act }: Props) {
  const np = state.now_playing;
  const enabled = state.can_control;
  const playing = enabled && np !== null;
  const speeds = state.speeds;
  const speed = np?.speed ?? 1;

  return (
    <section className="card controls">
      <div className="buttons">
        <IconButton label="Replay this song next" disabled={!playing} onClick={() => act("replay")}>⏮</IconButton>
        {np?.paused ? (
          <IconButton label="Resume" big disabled={!playing} onClick={() => act("resume")}>▶</IconButton>
        ) : (
          <IconButton label="Pause" big disabled={!playing} onClick={() => act("pause")}>⏸</IconButton>
        )}
        <IconButton label="Stop and clear the queue" disabled={!enabled || (!np && !state.loading)} onClick={() => act("stop")}>⏹</IconButton>
        <IconButton label="Skip" disabled={!playing} onClick={() => act("skip")}>⏭</IconButton>
        <span className="divider" aria-hidden="true" />
        <IconButton label="Slower" disabled={!playing || speed <= speeds[0]} onClick={() => act("speed", { step: -1 })}>🐢</IconButton>
        <IconButton label="Faster" disabled={!playing || speed >= speeds[speeds.length - 1]} onClick={() => act("speed", { step: 1 })}>🐇</IconButton>
        <IconButton label="Like" disabled={!playing} onClick={() => act("like")}>❤</IconButton>
      </div>
      <Volume value={state.volume} disabled={!enabled} onCommit={(v) => act("volume", { volume: v })} />
    </section>
  );
}

function IconButton(props: { label: string; big?: boolean; disabled?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" className={`icon-btn${props.big ? " big" : ""}`} title={props.label}
            aria-label={props.label} disabled={props.disabled} onClick={props.onClick}>
      {props.children}
    </button>
  );
}

/** Shows the live volume, but only sends a change when the user lets go of the slider. */
function Volume({ value, disabled, onCommit }: { value: number; disabled: boolean; onCommit: (v: number) => void }) {
  const [draft, setDraft] = useState<number | null>(null);
  useEffect(() => setDraft(null), [value]);
  const shown = draft ?? value;
  const commit = () => {
    if (draft !== null && draft !== value) onCommit(draft);
  };
  return (
    <label className="volume">
      <span aria-hidden="true">{shown === 0 ? "🔇" : shown < 40 ? "🔉" : "🔊"}</span>
      <input type="range" min={0} max={100} value={shown} disabled={disabled} aria-label="Volume"
             onChange={(e) => setDraft(Number(e.target.value))}
             onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
      <span className="volume-value">{shown}</span>
    </label>
  );
}
