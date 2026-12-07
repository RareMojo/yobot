import { useEffect, useRef, useState } from "react";
import {
  Globe, Heart, Pause, Play, Rabbit, RadioTower, RotateCcw, SkipForward, Square, Turtle, Volume1, Volume2, VolumeX,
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

  let status: React.ReactNode;
  if (np?.buffering) status = <span className="chip">Loading…</span>;
  else if (np?.paused) status = <span className="chip">Paused</span>;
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
            {state.browser === "own" && <span className="chip"><Globe size={13} aria-hidden="true" /> In your browser</span>}
            {state.browser === "along" && <span className="chip"><RadioTower size={13} aria-hidden="true" /> Listening along</span>}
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

          <Timeline np={np} position={position} receivedAt={receivedAt}
                    canSeek={playing && !!np?.duration} onSeek={(seconds) => act("seek", { position: seconds })} />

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
              <Volume value={state.volume} disabled={!enabled && !state.browser} onCommit={(v) => act("volume", { volume: v })} />
            </div>
          </div>

          {state.browser === "along" ? (
            <p className="hint">You hear YoBot's Discord music here, in step with it. The volume is just yours.</p>
          ) : !enabled && state.bot_channel && (
            <p className="hint">Join <strong>{state.bot_channel.name}</strong> in Discord to use the controls.</p>
          )}
        </div>
      </div>
    </section>
  );
}

const KEY_STEP = 5;      // seconds an arrow key moves
const KEY_DELAY = 400;   // ms after the last key press before the jump is sent

/**
 * The progress bar. When the user may control the player, it's a slider: click or
 * drag to a spot (a knob and time label show where), or use the arrow keys, and the
 * song jumps there. Until the server confirms, the bar shows the chosen spot.
 */
function Timeline({ np, position, receivedAt, canSeek, onSeek }: {
  np: NowPlaying | null; position: number; receivedAt: number; canSeek: boolean;
  onSeek: (seconds: number) => Promise<boolean>;
}) {
  const duration = np?.duration ?? 0;
  const bar = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);   // time under the pointer
  const [drag, setDrag] = useState<number | null>(null);     // time being dragged to
  const [pending, setPending] = useState<{ at: number; doneAt: number | null } | null>(null);
  const keyTimer = useRef<number | undefined>(undefined);

  // Show the chosen spot until a snapshot from after the jump arrives.
  useEffect(() => {
    if (pending?.doneAt != null && receivedAt >= pending.doneAt) setPending(null);
  }, [receivedAt, pending]);
  useEffect(() => {
    if (!pending) return;
    const id = window.setTimeout(() => setPending(null), 4000);  // never get stuck
    return () => window.clearTimeout(id);
  }, [pending]);
  // A new song or losing control drops any jump in progress.
  useEffect(() => { setPending(null); setDrag(null); }, [np?.url, canSeek]);
  useEffect(() => () => window.clearTimeout(keyTimer.current), []);

  const timeAt = (clientX: number) => {
    const rect = bar.current!.getBoundingClientRect();
    const seconds = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width)) * duration;
    return Math.round(seconds * 10) / 10;
  };
  const seek = async (seconds: number) => {
    setPending({ at: seconds, doneAt: null });
    const ok = await onSeek(seconds);
    setPending(ok ? { at: seconds, doneAt: performance.now() } : null);
  };

  const shown = drag ?? pending?.at ?? position;
  const percent = duration ? Math.min(100, (shown / duration) * 100) : 0;
  const label = (seconds: number) => `${formatTime(seconds)} of ${formatTime(duration)}`;

  const onKeyDown = (e: React.KeyboardEvent) => {
    const step = { ArrowLeft: -KEY_STEP, ArrowDown: -KEY_STEP, ArrowRight: KEY_STEP, ArrowUp: KEY_STEP }[e.key];
    let target: number | null = null;
    if (step !== undefined) target = Math.min(duration, Math.max(0, shown + step));
    else if (e.key === "Home") target = 0;
    if (target === null) return;
    e.preventDefault();
    // Repeated presses move the knob right away but send one jump when they stop.
    setPending({ at: target, doneAt: null });
    window.clearTimeout(keyTimer.current);
    keyTimer.current = window.setTimeout(() => seek(target), KEY_DELAY);
  };

  const tip = drag ?? hover;
  return (
    <div className="timeline">
      {canSeek ? (
        <div ref={bar} className={`scrub${drag !== null ? " dragging" : ""}${pending ? " seeking" : ""}`}
             role="slider" tabIndex={0} aria-label="Jump to a time in the song"
             aria-valuemin={0} aria-valuemax={Math.floor(duration)} aria-valuenow={Math.floor(shown)}
             aria-valuetext={label(shown)}
             onPointerMove={(e) => {
               const t = timeAt(e.clientX);
               if (drag !== null) setDrag(t);
               if (e.pointerType === "mouse") setHover(t);
             }}
             onPointerLeave={() => setHover(null)}
             onPointerDown={(e) => {
               if (e.button !== 0) return;
               e.currentTarget.setPointerCapture(e.pointerId);
               setDrag(timeAt(e.clientX));
             }}
             onPointerUp={(e) => {
               if (drag === null) return;
               const t = timeAt(e.clientX);
               setDrag(null);
               seek(t);
             }}
             onPointerCancel={() => setDrag(null)}
             onKeyDown={onKeyDown}>
          <div className="track"><div className="fill" style={{ width: `${percent}%` }} /></div>
          <div className="knob" style={{ left: `${percent}%` }} aria-hidden="true" />
          {tip !== null && (
            <div className="scrub-tip" style={{ left: `${(tip / duration) * 100}%` }} aria-hidden="true">{formatTime(tip)}</div>
          )}
        </div>
      ) : (
        <div className="track" role="progressbar" aria-label="Song progress" aria-valuemin={0}
             aria-valuemax={duration} aria-valuenow={Math.floor(position)}>
          <div className="fill" style={{ width: `${percent}%` }} />
        </div>
      )}
      <div className="times">
        <span>{np ? formatTime(shown) : "0:00"}</span>
        <span>{np ? formatTime(np.duration) : "0:00"}</span>
      </div>
    </div>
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
