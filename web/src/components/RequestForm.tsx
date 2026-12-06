import { useState } from "react";
import type { Action, PlayerState } from "../types";
import { SPEED_NAMES } from "../format";

interface Props {
  state: PlayerState;
  act: (action: Action, body?: object) => Promise<boolean>;
}

export function RequestForm({ state, act }: Props) {
  const [query, setQuery] = useState("");
  const [speed, setSpeed] = useState(1);
  const [busy, setBusy] = useState(false);
  const allowed = (state.can_control || state.can_start) && state.has_music_channel;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim() || busy) return;
    setBusy(true);
    if (await act("play", { query: query.trim(), speed })) setQuery("");
    setBusy(false);
  };

  return (
    <section className="card request">
      <h3>Request a song</h3>
      <form onSubmit={submit}>
        <input type="text" placeholder="Song name or YouTube URL" value={query} maxLength={300}
               disabled={!allowed} onChange={(e) => setQuery(e.target.value)} aria-label="Song name or URL" />
        <div className="segmented" role="radiogroup" aria-label="Speed">
          {state.speeds.map((s) => (
            <button key={s} type="button" role="radio" aria-checked={speed === s}
                    className={speed === s ? "active" : ""} disabled={!allowed} onClick={() => setSpeed(s)}>
              {SPEED_NAMES[s] ?? `${s}×`}
            </button>
          ))}
        </div>
        <button type="submit" className="primary" disabled={!allowed || busy || !query.trim()}>
          {busy ? "Adding…" : state.now_playing || state.loading ? "Add to queue" : "Play"}
        </button>
      </form>
      <VoiceChannels state={state} />
    </section>
  );
}

/** Where the bot is or will go; only your own channel is available (like /play in Discord). */
function VoiceChannels({ state }: { state: PlayerState }) {
  const { bot_channel: botCh, user_channel: userCh } = state;
  let hint: string;
  if (!state.has_music_channel) hint = "This server has no music text channel set up for the bot.";
  else if (botCh && state.can_control) hint = `You're listening with YoBot in 🔊 ${botCh.name}.`;
  else if (botCh) hint = `YoBot is in 🔊 ${botCh.name}. Join that channel in Discord to request songs and use the controls.`;
  else if (userCh) hint = `YoBot will join you in 🔊 ${userCh.name}.`;
  else hint = "Join a voice channel in Discord, and YoBot will join you there.";

  return (
    <div className="voice">
      <p className="muted">{hint}</p>
      {!botCh && state.voice_channels.length > 0 && (
        <ul className="channel-list" aria-label="Voice channels">
          {state.voice_channels.map((c) => {
            const mine = c.id === userCh?.id;
            return (
              <li key={c.id} className={mine ? "mine" : "unavailable"}
                  title={mine ? "You're here: YoBot will join this channel" : "Only your own channel is available"}>
                🔊 {c.name}{mine && <span className="badge">you</span>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
