import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Person, SongCount, Stats, Timeframe } from "../types";
import { formatDuration, hourLabel } from "../format";
import { Avatar, Toggle } from "./common";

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

  return (
    <div className="stats">
      <div className="filters">
        <Toggle value={timeframe} onChange={setTimeframe} options={TIMEFRAMES} label="Timeframe" />
        <Toggle value={mine} onChange={setMine} options={[[false, "Everyone"], [true, "Just me"]]} label="Whose plays" />
      </div>
      {error && <p className="error">{error}</p>}
      {!stats ? (
        !error && <p className="muted center">Loading…</p>
      ) : stats.summary.plays === 0 ? (
        <p className="card muted">No songs were requested in this timeframe.</p>
      ) : (
        <>
          <div className="tiles">
            <Tile label="Songs played" value={stats.summary.plays.toLocaleString()} />
            <Tile label="Listening time" value={formatDuration(stats.summary.listening_seconds)} />
            <Tile label="Different songs" value={stats.summary.songs.toLocaleString()} />
            {!mine && <Tile label="Listeners" value={stats.summary.listeners.toLocaleString()} />}
            <Tile label="Likes" value={stats.summary.likes.toLocaleString()} />
            <Tile label="Skips" value={stats.summary.skips.toLocaleString()} />
          </div>
          <div className="columns">
            <SongBars title="Most played" songs={stats.top_songs} unit="play" />
            {mine ? (
              <SongBars title="Most liked" songs={stats.most_liked} unit="like" />
            ) : (
              <ListenerBars listeners={stats.top_listeners} />
            )}
          </div>
          <Heatmap activity={stats.activity_utc} />
          <div className="columns">
            {!mine && <SongBars title="Most liked" songs={stats.most_liked} unit="like" empty="No likes yet. Press ❤ on a song you love." />}
            <SongBars title="Most skipped" songs={stats.most_skipped} unit="skip" empty="Nothing was skipped." />
          </div>
        </>
      )}
    </div>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="card tile">
      <div className="tile-value">{value}</div>
      <div className="muted tile-label">{label}</div>
    </div>
  );
}

const plural = (n: number, unit: string) => `${n.toLocaleString()} ${unit}${n === 1 ? "" : "s"}`;

function SongBars({ title, songs, unit, empty }: { title: string; songs: SongCount[]; unit: string; empty?: string }) {
  const max = Math.max(1, ...songs.map((s) => s.count));
  return (
    <section className="card">
      <h3>{title}</h3>
      {songs.length === 0 ? (
        <p className="muted">{empty ?? "Nothing yet."}</p>
      ) : (
        <ol className="bars">
          {songs.map((song) => (
            <li key={song.url} title={`${song.title}: ${plural(song.count, unit)}`}>
              <div className="bar-label">
                <a href={song.url} target="_blank" rel="noreferrer noopener">{song.title}</a>
                <span className="bar-value">{song.count}</span>
              </div>
              <div className="bar-track"><div className="bar" style={{ width: `${(song.count / max) * 100}%` }} /></div>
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
    <section className="card">
      <h3>Top listeners</h3>
      <ol className="bars">
        {listeners.map((l) => (
          <li key={l.id ?? l.name} title={`${l.name}: ${plural(l.count, "request")}, ${formatDuration(l.listening_seconds)} of music`}>
            <div className="bar-label">
              <span className="who"><Avatar person={l} size={20} />{l.name}</span>
              <span className="bar-value">{l.count}<span className="muted"> · {formatDuration(l.listening_seconds)}</span></span>
            </div>
            <div className="bar-track"><div className="bar" style={{ width: `${(l.count / max) * 100}%` }} /></div>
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
    <section className="card">
      <div className="section-head">
        <h3>When we listen</h3>
        {max > 0 && <span className="muted">Busiest: {DAY_NAMES[peak[0]]} around {hourLabel(peak[1])}</span>}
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
            <span className="hm-day muted" role="rowheader">{DAYS[d]}</span>
            {row.map((count, h) => (
              <span key={h} role="cell" className={`hm-cell l${level(count)}`}
                    title={`${DAYS[d]} ${hourLabel(h)}: ${plural(count, "song")}`}
                    aria-label={`${DAYS[d]} ${hourLabel(h)}: ${plural(count, "song")}`} />
            ))}
          </div>
        ))}
      </div>
      <div className="hm-legend muted" aria-hidden="true">
        Fewer {[0, 1, 2, 3, 4].map((l) => <span key={l} className={`hm-cell l${l}`} />)} More
      </div>
    </section>
  );
}
