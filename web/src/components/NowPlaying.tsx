import { useEffect, useState } from "react";
import type { NowPlaying as NowPlayingInfo } from "../types";
import { formatTime, speedLabel } from "../format";

interface Props {
  info: NowPlayingInfo | null;
  loading: boolean;
  receivedAt: number;
}

/** Song position now: the server's position plus the time since, at the playback speed. */
function usePosition(info: NowPlayingInfo | null, receivedAt: number): number {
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

export function NowPlaying({ info, loading, receivedAt }: Props) {
  const position = usePosition(info, receivedAt);

  if (!info) {
    return (
      <section className="card now-playing empty">
        <div className="art placeholder" aria-hidden="true">♪</div>
        <div>
          <h2>{loading ? "Loading the next song…" : "Nothing playing"}</h2>
          <p className="muted">{loading ? "Looking it up on YouTube." : "Request a song below to get started."}</p>
        </div>
      </section>
    );
  }

  const percent = info.duration ? (position / info.duration) * 100 : 0;
  return (
    <section className="card now-playing">
      {info.thumbnail ? (
        <img className="art" src={info.thumbnail} alt="" referrerPolicy="no-referrer" />
      ) : (
        <div className="art placeholder" aria-hidden="true">♪</div>
      )}
      <div className="np-body">
        <p className="eyebrow">
          {info.paused ? "Paused" : "Now playing"}
          {info.speed !== 1 && <span className="badge">{speedLabel(info.speed)}</span>}
        </p>
        <h2 className="title">
          {info.url ? (
            <a href={info.url} target="_blank" rel="noreferrer noopener">{info.title}</a>
          ) : (
            info.title
          )}
        </h2>
        {info.requester && <p className="muted">Requested by {info.requester}</p>}
        <div className="progress" role="progressbar" aria-valuemin={0}
             aria-valuemax={info.duration ?? 0} aria-valuenow={Math.floor(position)}>
          <div className="progress-fill" style={{ width: `${percent}%` }} />
        </div>
        <div className="times">
          <span>{formatTime(position)}</span>
          <span>{formatTime(info.duration)}</span>
        </div>
      </div>
    </section>
  );
}
