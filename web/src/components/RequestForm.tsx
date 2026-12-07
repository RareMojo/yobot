import { useState } from "react";
import { Headphones, Search } from "lucide-react";
import type { Action, PlayerState } from "../types";
import { SPEED_NAMES } from "../format";
import { Toggle } from "./common";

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

  const options = state.speeds.map((s) => [String(s), SPEED_NAMES[s] ?? `${s}×`] as [string, string]);
  return (
    <section className="panel request">
      <h2>Request a song</h2>
      <form onSubmit={submit}>
        <div className="search">
          <Search size={18} aria-hidden="true" />
          <input id="song-query" type="text" placeholder="Search YouTube or paste a link" value={query} maxLength={300}
                 disabled={!allowed} onChange={(e) => setQuery(e.target.value)} aria-label="Song name or URL" />
        </div>
        <div className="request-row">
          <Toggle value={String(speed)} onChange={(v) => setSpeed(Number(v))} options={options} label="Speed" />
          <button type="submit" className="btn primary" disabled={!allowed || busy || !query.trim()}>
            {busy ? "Adding…" : state.now_playing || state.loading ? "Add to queue" : "Play"}
          </button>
        </div>
      </form>
      <VoiceHint state={state} />
    </section>
  );
}

/** Where the bot is or will go; only your own channel is available (like /play in Discord). */
function VoiceHint({ state }: { state: PlayerState }) {
  const { bot_channel: botCh, user_channel: userCh } = state;
  let text: React.ReactNode;
  if (state.browser === "own") text = "Plays here in your browser, just for you";
  else if (state.browser === "along") text = "Listening along to Discord. Go back to your player to request songs here.";
  else if (!state.has_music_channel) text = "This server has no music text channel set up for YoBot.";
  else if (botCh && state.can_control) text = <>Listening together in <strong>{botCh.name}</strong></>;
  else if (botCh) text = <>YoBot is in <strong>{botCh.name}</strong>. Join it in Discord to request songs.</>;
  else if (userCh) text = <>YoBot will join you in <strong>{userCh.name}</strong></>;
  else text = "Join a voice channel in Discord and YoBot will join you there.";
  return (
    <p className={`voice-hint${(botCh && state.can_control) || state.browser === "own" ? " ok" : ""}`}>
      <Headphones size={16} aria-hidden="true" /> <span>{text}</span>
    </p>
  );
}
