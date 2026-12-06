import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Action, HistoryItem, PlayerState } from "../types";
import { dayHeading, formatTime, speedLabel, timeOfDay } from "../format";
import { Avatar, Toggle } from "./common";

interface Props {
  guildId: string;
  state: PlayerState | null;
  act: (action: Action, body?: object) => Promise<boolean>;
}

export function History({ guildId, state, act }: Props) {
  const [mine, setMine] = useState(false);
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Bumped when the list is reset, so answers to older requests are ignored.
  const generation = useRef(0);

  const load = useCallback(async (before?: number) => {
    const gen = before === undefined ? ++generation.current : generation.current;
    setLoading(true);
    try {
      const page = await api.history(guildId, mine, before);
      if (gen !== generation.current) return;
      setItems((prev) => (before === undefined ? page.items : [...prev, ...page.items]));
      if (before === undefined || page.items.length) setMore(page.more);
      setError(null);
    } catch (e) {
      if (gen === generation.current) setError(e instanceof Error ? e.message : "Couldn't load the history.");
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [guildId, mine]);

  useEffect(() => { load(); }, [load]);

  // When a new song starts, add the newest plays on top without losing the scroll position.
  const current = state?.now_playing?.url ?? null;
  useEffect(() => {
    if (current === null) return;
    const gen = generation.current;
    api.history(guildId, mine).then((page) => {
      if (gen !== generation.current) return;
      setItems((prev) => {
        const top = prev[0]?.id ?? 0;
        return [...page.items.filter((i) => i.id > top), ...prev];
      });
    }).catch(() => {});
  }, [current, guildId, mine]);

  // Infinite scroll: load the next page when the end of the list comes into view.
  const sentinel = useRef<HTMLDivElement>(null);
  const lastId = items[items.length - 1]?.id;
  useEffect(() => {
    const el = sentinel.current;
    if (!el || !more || loading || error) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) load(lastId);
    }, { rootMargin: "400px" });
    observer.observe(el);
    return () => observer.disconnect();
  }, [more, loading, error, lastId, load]);

  const canPlay = !!state && (state.can_control || state.can_start) && state.has_music_channel;
  const playAgain = (item: HistoryItem) => act("play", { query: item.url, speed: item.speed });

  let lastDay = "";
  return (
    <section className="card history">
      <div className="section-head">
        <h3>Play history</h3>
        <Toggle value={mine} onChange={setMine} options={[[false, "Everyone"], [true, "Just me"]]} label="Whose plays" />
      </div>
      {error && <p className="error">{error}</p>}
      {!error && !loading && items.length === 0 && <p className="muted">Nothing has been played yet.</p>}
      <ul className="history-list">
        {items.map((item) => {
          const day = item.played_at ? dayHeading(item.played_at) : "";
          const heading = day !== lastDay ? day : null;
          lastDay = day;
          return (
            <li key={item.id}>
              {heading && <h4 className="day">{heading}</h4>}
              <div className="history-row">
                <span className="when muted">{item.played_at ? timeOfDay(item.played_at) : ""}</span>
                <div className="what">
                  <a href={item.url} target="_blank" rel="noreferrer noopener" className="h-title">{item.title}</a>
                  <span className="muted h-meta">
                    <Avatar person={item.requester} size={18} />
                    {item.requester.name}
                    {item.duration ? ` · ${formatTime(item.duration)}` : ""}
                    {item.speed !== 1 && <span className="badge">{speedLabel(item.speed)}</span>}
                  </span>
                </div>
                <button type="button" className="ghost" disabled={!canPlay} onClick={() => playAgain(item)}
                        title={canPlay ? "Add to the queue at the same speed" : "Join a voice channel (or the bot's) to request songs"}>
                  Play again
                </button>
              </div>
            </li>
          );
        })}
      </ul>
      <div ref={sentinel} aria-hidden="true" />
      {loading && <p className="muted center-small">Loading…</p>}
      {!loading && !more && items.length > 0 && <p className="muted center-small">That's everything.</p>}
      {error && more && (
        <button type="button" className="ghost load-more" onClick={() => load(lastId)}>Try again</button>
      )}
    </section>
  );
}
