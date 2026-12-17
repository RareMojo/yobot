import { useCallback, useEffect, useRef, useState } from "react";
import { Globe, Heart, History as HistoryIcon, Play, Search, X } from "lucide-react";
import { api } from "../api";
import type { Action, HistoryItem, PlayerState } from "../types";
import { dayHeading, formatTime, SPEED_NAMES, timeOfDay, youtubeThumb } from "../format";
import { Avatar, Empty, Thumb, Toggle } from "./common";

interface Props {
  guildId: string;
  state: PlayerState | null;
  act: (action: Action, body?: object) => Promise<boolean>;
  onError: (message: string) => void;
}

const BROWSER_KEY = "yobot.history.browser";

/** Whether browser-player plays are shown; off unless turned on (the choice is remembered). */
function useShowBrowser(): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState(() => {
    try { return localStorage.getItem(BROWSER_KEY) === "1"; } catch { return false; }
  });
  const set = (v: boolean) => {
    setValue(v);
    try { if (v) localStorage.setItem(BROWSER_KEY, "1"); else localStorage.removeItem(BROWSER_KEY); } catch { /* not kept */ }
  };
  return [value, set];
}

export function History({ guildId, state, act, onError }: Props) {
  const [mine, setMine] = useState(false);
  const [browser, setBrowser] = useShowBrowser();
  const [search, setSearch] = useState("");  // what's typed
  const [query, setQuery] = useState("");    // what's searched: follows `search` once typing pauses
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
      const page = await api.history(guildId, mine, browser, query, before);
      if (gen !== generation.current) return;
      setItems((prev) => (before === undefined ? page.items : [...prev, ...page.items]));
      setMore(page.more);
      setError(null);
    } catch (e) {
      if (gen === generation.current) setError(e instanceof Error ? e.message : "Couldn't load the history.");
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [guildId, mine, browser, query]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const next = search.trim();
    const timer = setTimeout(() => setQuery(next), 250);
    return () => clearTimeout(timer);
  }, [search]);

  // When a new song starts, add the newest plays on top without losing the scroll position.
  const current = state?.now_playing?.url ?? null;
  useEffect(() => {
    if (current === null) return;
    const gen = generation.current;
    api.history(guildId, mine, browser, query).then((page) => {
      if (gen !== generation.current) return;
      setItems((prev) => {
        const top = prev[0]?.id ?? 0;
        return [...page.items.filter((i) => i.id > top), ...prev];
      });
    }).catch(() => {});
  }, [current, guildId, mine, browser, query]);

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

  // A like applies to the song, so every row of that song changes together.
  const toggleLike = async (item: HistoryItem) => {
    const flip = (liked: boolean) =>
      setItems((prev) => prev.map((i) => (i.url === item.url ? { ...i, liked } : i)));
    flip(!item.liked);
    try {
      flip((await api.likeHistory(guildId, item.id)).liked);
    } catch (e) {
      flip(item.liked);
      onError(e instanceof Error ? e.message : "Couldn't save the like.");
    }
  };

  const canPlay = !!state && (state.can_control || state.can_start) && state.has_music_channel;
  const playTip = canPlay ? undefined : state?.browser === "along"
    ? "Go back to your player to play songs in the browser"
    : "Join a voice channel (or the bot's) to request songs";

  let lastDay = "";
  return (
    <section className="panel history">
      <div className="panel-head">
        <h2>Play history</h2>
        <div className="panel-tools">
          <button type="button" className={`filter-toggle${browser ? " on" : ""}`} aria-pressed={browser}
                  title={browser ? "Hide songs played in the browser" : "Show songs played in the browser"}
                  onClick={() => setBrowser(!browser)}>
            <Globe size={14} aria-hidden="true" /> Browser plays
          </button>
          <Toggle value={mine} onChange={setMine} options={[[false, "Everyone"], [true, "Just me"]]} label="Whose plays" />
        </div>
      </div>
      <div className="search history-search">
        <Search size={17} aria-hidden="true" />
        <input type="search" placeholder="Search past songs" value={search} maxLength={100}
               aria-label="Search the play history" enterKeyHint="search"
               onChange={(e) => setSearch(e.target.value)}
               onKeyDown={(e) => { if (e.key === "Escape") setSearch(""); }} />
        {search && (
          <button type="button" className="search-clear" title="Clear search" aria-label="Clear search"
                  onClick={() => setSearch("")}>
            <X size={16} />
          </button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {!error && !loading && items.length === 0 && (query
        ? <Empty icon={<Search size={22} />} title={`No songs match “${query}”`}>Try fewer or different words.</Empty>
        : <Empty icon={<HistoryIcon size={22} />} title={mine ? "You haven't requested anything yet" : "Nothing has been played yet"} />
      )}
      <ul className="rows history-rows">
        {items.map((item) => {
          const day = item.played_at ? dayHeading(item.played_at) : "";
          const heading = day !== lastDay ? day : null;
          lastDay = day;
          return (
            <li key={item.id}>
              {heading && <h3 className="day">{heading}</h3>}
              <div className="row">
                <Thumb src={youtubeThumb(item.url)} />
                <div className="row-main">
                  <a className="row-title" href={item.url} target="_blank" rel="noreferrer noopener" title={item.title}>{item.title}</a>
                  <span className="row-meta">
                    <Avatar person={item.requester} size={16} />
                    <span className="row-who">{item.requester.name}</span>
                    <span className="dot" aria-hidden="true" />
                    <span className="nowrap">{item.played_at ? timeOfDay(item.played_at) : ""}</span>
                    {item.duration ? <><span className="dot" aria-hidden="true" /><span className="nowrap">{formatTime(item.duration)}</span></> : null}
                    {item.speed !== 1 && <span className="chip small accent">{SPEED_NAMES[item.speed]} {item.speed}×</span>}
                    {item.source === "web" && (
                      <span className="chip small" title="Played in the browser"><Globe size={11} aria-hidden="true" /> Browser</span>
                    )}
                  </span>
                </div>
                <div className="row-actions">
                  {/* The 1× slot is kept on every row (hidden at normal speed) so the buttons line up. */}
                  <button type="button" className={`act speed${item.speed === 1 ? " slot" : ""}`}
                          disabled={!canPlay || item.speed === 1} aria-hidden={item.speed === 1} tabIndex={item.speed === 1 ? -1 : undefined}
                          title={playTip ?? "Play again at normal speed"} aria-label="Play again at normal speed"
                          onClick={() => act("play", { query: item.url, speed: 1 })}>
                    1×
                  </button>
                  <button type="button" className="act" disabled={!canPlay}
                          title={playTip ?? `Play again${item.speed !== 1 ? ` at ${item.speed}×` : ""}`} aria-label="Play again"
                          onClick={() => act("play", { query: item.url, speed: item.speed })}>
                    <Play size={15} fill="currentColor" />
                  </button>
                  <button type="button" className={`act like${item.liked ? " on" : ""}`} aria-pressed={item.liked}
                          title={item.liked ? "Unlike" : "Like"} aria-label={item.liked ? "Unlike" : "Like"}
                          onClick={() => toggleLike(item)}>
                    <Heart size={15} fill={item.liked ? "currentColor" : "none"} />
                  </button>
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      <div ref={sentinel} aria-hidden="true" />
      {loading && <p className="muted list-end">Loading…</p>}
      {!loading && !more && items.length > 0 && <p className="muted list-end">That's everything.</p>}
      {error && more && (
        <button type="button" className="btn ghost small list-end" onClick={() => load(lastId)}>Try again</button>
      )}
    </section>
  );
}
