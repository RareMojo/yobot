import { useEffect, useMemo, useState } from "react";
import { ChartColumn, Clock, Disc3, Heart, Music, SkipForward, Users } from "lucide-react";
import { api } from "../api";
import type { Person, SongCount, Stats, Timeframe } from "../types";
import { formatDuration, hourLabel, youtubeThumb } from "../format";
import { Avatar, Empty, Thumb, Toggle } from "./common";

const TIMEFRAMES: [Timeframe, string][] = [["week", "7 days"], ["month", "30 days"], ["year", "Year"], ["all", "All time"]];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAY_NAMES = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"];

export function StatsView({ guildId }: { guildId: string }) {
  const [timeframe, setTimeframe] = useState<Timeframe>("month");
  const [mine, setMine] = useState(false);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.stats(guildId, timeframe, mine)
      .then((s) => { if (!cancelled) { setStats(s); setError(null); } })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load stats."); });
    return () => { cancelled = true; };
  }, [guildId, timeframe, mine]);

  const s = stats?.summary;
  return (
    <div className="stats">
      <div className="stats-head">
        <h1 className="page-title">{mine ? "Your listening" : "Server listening"}</h1>
        <div className="filters">
          <Toggle value={timeframe} onChange={setTimeframe} options={TIMEFRAMES} label="Timeframe" />
          <Toggle value={mine} onChange={setMine} options={[[false, "Everyone"], [true, "Just me"]]} label="Whose plays" />
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {!stats || !s ? (
        !error && <div className="tiles">{Array.from({ length: 4 }, (_, i) => <div key={i} className="tile skeleton" />)}</div>
      ) : s.plays === 0 ? (
        <section className="panel">
          <Empty icon={<ChartColumn size={22} />} title="No songs in this timeframe">Try a longer timeframe.</Empty>
        </section>
      ) : (
        <>
          <div className="tiles" style={{ "--n": mine ? 5 : 6 } as React.CSSProperties}>
            <Tile icon={<Music />} label="Songs played" value={s.plays.toLocaleString()} />
            <Tile icon={<Clock />} label="Listening time" value={formatDuration(s.listening_seconds)} />
            <Tile icon={<Disc3 />} label="Different songs" value={s.songs.toLocaleString()} />
            {!mine && <Tile icon={<Users />} label="Listeners" value={s.listeners.toLocaleString()} />}
            <Tile icon={<Heart />} label="Likes" value={s.likes.toLocaleString()} />
            <Tile icon={<SkipForward />} label="Skips" value={s.skips.toLocaleString()} />
          </div>
          <div className="columns">
            <SongBars title="Most played" songs={stats.top_songs} unit="play" />
            {mine ? (
              <SongBars title="Most liked" songs={stats.most_liked} unit="like" empty="Press the heart on a song you love." />
            ) : (
              <ListenerBars listeners={stats.top_listeners} />
            )}
          </div>
          <Heatmap activity={stats.activity_utc} />
          <div className="columns">
            {!mine && <SongBars title="Most liked" songs={stats.most_liked} unit="like" empty="Press the heart on a song you love." />}
            <SongBars title="Most skipped" songs={stats.most_skipped} unit="skip" empty="Nothing was skipped." />
          </div>
        </>
      )}
    </div>
  );
}

function Tile({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="tile">
      <span className="tile-icon" aria-hidden="true">{icon}</span>
      <div className="tile-value">{value}</div>
      <div className="tile-label">{label}</div>
    </div>
  );
}

const plural = (n: number, unit: string) => `${n.toLocaleString()} ${unit}${n === 1 ? "" : "s"}`;

function SongBars({ title, songs, unit, empty }: { title: string; songs: SongCount[]; unit: string; empty?: string }) {
  const max = Math.max(1, ...songs.map((s) => s.count));
  return (
    <section className="panel">
      <h2>{title}</h2>
      {songs.length === 0 ? (
        <p className="muted">{empty ?? "Nothing yet."}</p>
      ) : (
        <ol className="bars">
          {songs.map((song) => (
            <li key={song.url} title={`${song.title}: ${plural(song.count, unit)}`}>
              <Thumb src={youtubeThumb(song.url)} className="small" />
              <div className="bar-body">
                <div className="bar-label">
                  <a href={song.url} target="_blank" rel="noreferrer noopener">{song.title}</a>
                  <span className="bar-value">{song.count}</span>
                </div>
                <div className="bar-track"><div className="bar" style={{ width: `${(song.count / max) * 100}%` }} /></div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function ListenerBars({ listeners }: { listeners: (Person & { count: number; listening_seconds: number })[] }) {
  const max = Math.max(1, ...listeners.map((l) => l.count));
  return (
    <section className="panel">
      <h2>Top listeners</h2>
      <ol className="bars">
        {listeners.map((l) => (
          <li key={l.id ?? l.name} title={`${l.name}: ${plural(l.count, "request")}, ${formatDuration(l.listening_seconds)} of music`}>
            <Avatar person={l} size={36} />
            <div className="bar-body">
              <div className="bar-label">
                <span className="who">{l.name}</span>
                <span className="bar-value">{l.count}<span className="muted"> · {formatDuration(l.listening_seconds)}</span></span>
              </div>
              <div className="bar-track"><div className="bar" style={{ width: `${(l.count / max) * 100}%` }} /></div>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Requests by local day of week and hour; the server counts in UTC. */
function Heatmap({ activity }: { activity: [number, number, number][] }) {
  const { grid, max, peak } = useMemo(() => {
    const grid = Array.from({ length: 7 }, () => new Array<number>(24).fill(0));
    for (const [dow, hour, count] of activity) {
      // 2024-01-07 is a Sunday: place the UTC slot in a real week, then read it back in local time.
      const local = new Date(Date.UTC(2024, 0, 7 + dow, hour));
      grid[local.getDay()][local.getHours()] += count;
    }
    let max = 0;
    let peak: [number, number] = [0, 0];
    grid.forEach((row, d) => row.forEach((c, h) => {
      if (c > max) { max = c; peak = [d, h]; }
    }));
    return { grid, max, peak };
  }, [activity]);

  const level = (count: number) => (count === 0 ? 0 : Math.ceil((count / max) * 4));
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>{max > 0 ? `Busiest on ${DAY_NAMES[peak[0]]} around ${hourLabel(peak[1])}` : "When the server listens"}</h2>
        <span className="muted small-text">Songs requested, in your time zone</span>
      </div>
      <div className="heatmap" role="table" aria-label="Songs requested by day and hour">
        <div className="hm-row hm-hours" role="row" aria-hidden="true">
          <span />
          {Array.from({ length: 24 }, (_, h) => (
            <span key={h} className="hm-hour">{h % 6 === 0 ? hourLabel(h) : ""}</span>
          ))}
        </div>
        {grid.map((row, d) => (
          <div className="hm-row" role="row" key={d}>
            <span className="hm-day" role="rowheader">{DAYS[d]}</span>
            {row.map((count, h) => (
              <span key={h} role="cell" className={`hm-cell l${level(count)}`}
                    title={`${DAYS[d]} ${hourLabel(h)}: ${plural(count, "song")}`}
                    aria-label={`${DAYS[d]} ${hourLabel(h)}: ${plural(count, "song")}`} />
            ))}
          </div>
        ))}
      </div>
      <div className="hm-legend" aria-hidden="true">
        Fewer {[0, 1, 2, 3, 4].map((l) => <span key={l} className={`hm-cell l${l}`} />)} More
      </div>
    </section>
  );
}
