import { useEffect, useState } from "react";
import {
  Heart, Pause, Play, Rabbit, RotateCcw, SkipForward, Square, Turtle, Volume1, Volume2, VolumeX,
} from "lucide-react";
import type { Action, NowPlaying, PlayerState } from "../types";
import { formatTime, SPEED_NAMES } from "../format";
import { Avatar } from "./common";

interface Props {
  state: PlayerState;
  receivedAt: number;
  act: (action: Action, body?: object) => Promise<boolean>;
}

/** Song position now: the server's position plus the time since, at the playback speed. */
function usePosition(info: NowPlaying | null, receivedAt: number): number {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (!info || info.paused) return;
    const id = window.setInterval(() => setNow(performance.now()), 250);
    return () => window.clearInterval(id);
  }, [info]);
  if (!info) return 0;
  const elapsed = info.paused ? 0 : Math.max(0, (now - receivedAt) / 1000) * info.speed;
  const position = info.position + elapsed;
  return info.duration ? Math.min(position, info.duration) : position;
}

export function Player({ state, receivedAt, act }: Props) {
  const np = state.now_playing;
  const position = usePosition(np, receivedAt);
  const enabled = state.can_control;
  const playing = enabled && np !== null;
  const speeds = state.speeds;
  const speed = np?.speed ?? 1;
  const percent = np?.duration ? (position / np.duration) * 100 : 0;

  let status: React.ReactNode;
  if (np?.paused) status = <span className="chip">Paused</span>;
  else if (np) status = <span className="chip live"><Equalizer /> Now playing</span>;
  else if (state.loading) status = <span className="chip">Starting…</span>;
  else status = <span className="chip">Idle</span>;

  return (
    <section className="player" aria-label="Now playing">
      {np?.thumbnail && <div className="backdrop" style={{ backgroundImage: `url("${np.thumbnail}")` }} aria-hidden="true" />}
      <div className="player-grid">
        <div className="art-wrap">
          {np?.thumbnail ? (
            <img className="art" src={np.thumbnail} alt="" referrerPolicy="no-referrer" />
          ) : (
            <div className="art art-empty"><img src="/yobot.png" alt="" /></div>
          )}
        </div>

        <div className="player-body">
          <div className="chips">
            {status}
            {np && speed !== 1 && <span className="chip accent">{SPEED_NAMES[speed]} · {speed}×</span>}
          </div>
          <h1 className="np-title">
            {np ? (
              np.url ? <a href={np.url} target="_blank" rel="noreferrer noopener">{np.title}</a> : np.title
            ) : state.loading ? "Getting the next song ready" : "Nothing playing"}
          </h1>
          <p className="np-sub">
            {np?.requester ? (
              <><Avatar person={{ name: np.requester, avatar: np.requester_avatar }} size={22} /> Requested by {np.requester}</>
            ) : state.loading ? "Looking it up on YouTube…" : "Request a song below and YoBot will start playing."}
          </p>

          <div className="timeline">
            <div className="track" role="progressbar" aria-label="Song progress" aria-valuemin={0}
                 aria-valuemax={np?.duration ?? 0} aria-valuenow={Math.floor(position)}>
              <div className="fill" style={{ width: `${percent}%` }} />
            </div>
            <div className="times">
              <span>{np ? formatTime(position) : "0:00"}</span>
              <span>{np ? formatTime(np.duration) : "0:00"}</span>
            </div>
          </div>

          <div className="transport">
            <div className="transport-main">
              <IconButton label="Play this song again next" disabled={!playing} onClick={() => act("replay")}><RotateCcw /></IconButton>
              {!np || np.paused ? (
                <IconButton label="Resume" primary disabled={!playing} onClick={() => act("resume")}><Play fill="currentColor" /></IconButton>
              ) : (
                <IconButton label="Pause" primary disabled={!playing} onClick={() => act("pause")}><Pause fill="currentColor" /></IconButton>
              )}
              <IconButton label="Skip" disabled={!playing} onClick={() => act("skip")}><SkipForward /></IconButton>
              <IconButton label="Stop and clear the queue" disabled={!enabled || (!np && !state.loading)} onClick={() => act("stop")}><Square /></IconButton>
            </div>
            <div className="transport-side">
              <IconButton label="Slower" disabled={!playing || speed <= speeds[0]} onClick={() => act("speed", { step: -1 })}><Turtle /></IconButton>
              <IconButton label="Faster" disabled={!playing || speed >= speeds[speeds.length - 1]} onClick={() => act("speed", { step: 1 })}><Rabbit /></IconButton>
              <IconButton label="Like this song" disabled={!playing} onClick={() => act("like")} className="like"><Heart /></IconButton>
              <Volume value={state.volume} disabled={!enabled} onCommit={(v) => act("volume", { volume: v })} />
            </div>
          </div>

          {!enabled && state.bot_channel && (
            <p className="hint">Join <strong>{state.bot_channel.name}</strong> in Discord to use the controls.</p>
          )}
        </div>
      </div>
    </section>
  );
}

function Equalizer() {
  return <span className="eq" aria-hidden="true"><i /><i /><i /></span>;
}

function IconButton(props: {
  label: string; primary?: boolean; disabled?: boolean; className?: string; onClick: () => void; children: React.ReactNode;
}) {
  return (
    <button type="button" className={`icon-btn${props.primary ? " primary" : ""} ${props.className ?? ""}`}
            title={props.label} aria-label={props.label} disabled={props.disabled} onClick={props.onClick}>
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
  const Icon = shown === 0 ? VolumeX : shown < 40 ? Volume1 : Volume2;
  return (
    <label className="volume" title={`Volume ${shown}`}>
      <Icon size={18} aria-hidden="true" />
      <input type="range" min={0} max={100} value={shown} disabled={disabled} aria-label="Volume"
             style={{ "--pct": `${shown}%` } as React.CSSProperties}
             onChange={(e) => setDraft(Number(e.target.value))}
             onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
      <span className="volume-value">{shown}</span>
    </label>
  );
}
