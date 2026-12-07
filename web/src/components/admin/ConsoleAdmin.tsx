import { useEffect, useRef, useState } from "react";
import { ArrowDownToLine, Pause, Play, SquareTerminal } from "lucide-react";
import { adminApi } from "../../api";

const KEEP = 2000; // lines kept on the page, like the bot's own copy
const POLL_MS = 2000;

type Line = { n: number; text: string };

/** How a line looks: errors red, warnings amber, by the level word the logger writes. */
function tone(text: string): string {
  if (/\b(ERROR|CRITICAL|Traceback)\b/.test(text)) return "con-error";
  if (/\bWARNING\b/.test(text)) return "con-warn";
  if (/\bDEBUG\b/.test(text)) return "con-debug";
  return "";
}

/** The bot's console output, read-only and live (owner only). */
export function ConsoleAdmin() {
  const [lines, setLines] = useState<Line[]>([]);
  const [paused, setPaused] = useState(false);
  const [follow, setFollow] = useState(true);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const last = useRef(0);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (paused) return;
    let cancelled = false;
    let timer = 0;
    const poll = async () => {
      try {
        const r = await adminApi.console(last.current);
        if (cancelled) return;
        // The bot restarted (its line count went back): start over.
        if (r.last < last.current) setLines(r.lines);
        else if (r.lines.length) setLines((prev) => [...prev, ...r.lines].slice(-KEEP));
        last.current = r.last;
        setError(null);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't reach the bot.");
      }
      if (!cancelled) timer = window.setTimeout(poll, POLL_MS);
    };
    poll();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [paused]);

  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines, follow, filter]);

  const onScroll = () => {
    const el = box.current;
    if (el) setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 40);
  };

  const needle = filter.trim().toLowerCase();
  const shown = needle ? lines.filter((l) => l.text.toLowerCase().includes(needle)) : lines;

  return (
    <section className="panel">
      <div className="panel-head">
        <h2><SquareTerminal size={18} aria-hidden="true" /> Server console</h2>
        <div className="admin-actions">
          <input className="input console-filter" value={filter} onChange={(e) => setFilter(e.target.value)}
                 placeholder="Filter lines" aria-label="Filter lines" spellCheck={false} />
          <button type="button" className="btn ghost small" onClick={() => setPaused((p) => !p)}>
            {paused ? <><Play size={14} aria-hidden="true" /> Resume</> : <><Pause size={14} aria-hidden="true" /> Pause</>}
          </button>
          {!follow && (
            <button type="button" className="btn ghost small" onClick={() => setFollow(true)}>
              <ArrowDownToLine size={14} aria-hidden="true" /> Latest
            </button>
          )}
        </div>
      </div>
      <p className="muted admin-lead">
        What the bot prints to its console, live and read-only: the last {KEEP.toLocaleString()} lines since it started.
        Only you can see this.
      </p>
      {error && <p className="error">{error}</p>}
      <div ref={box} className="console" onScroll={onScroll} role="log" aria-live="off" tabIndex={0}>
        {shown.length ? shown.map((l) => <div key={l.n} className={tone(l.text)}>{l.text || " "}</div>)
          : <div className="con-debug">{needle ? "No lines match." : "Nothing printed yet."}</div>}
      </div>
    </section>
  );
}
