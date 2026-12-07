import type { SongInfo } from "./types";

/**
 * The browser player's session (current song, position, speed and queue) as saved in
 * localStorage, per Discord user and server, so a page reload can pick it up again.
 * Everything read back is checked: anything stale, malformed or too big is dropped.
 */

export const SESSION_VERSION = 1;
export const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;  // older sessions are forgotten
export const MAX_QUEUE = 100;                        // the Discord player's queue limit too
export const MAX_CHARS = 64 * 1024;                  // saved JSON is trimmed to fit this
const SPEEDS = [0.75, 1, 1.25];
const YOUTUBE = /^(https?:\/\/)?(www\.)?(youtube\.com|youtu\.?be)\/.+$/;

export interface SavedSong { song: SongInfo; speed: number }
export interface SavedCurrent extends SavedSong {
  /** Song time in seconds where it was left. */
  position: number;
  /** Its history entry (for the like button), if it was recorded. */
  entryId: number | null;
}
export interface SavedSession { current: SavedCurrent | null; queue: SavedSong[] }

export function sessionKey(userId: string, guildId: string): string {
  return `yobot.browserSession.${userId}.${guildId}`;
}

function isRecord(x: unknown): x is Record<string, unknown> {
  return typeof x === "object" && x !== null && !Array.isArray(x);
}

function shortString(x: unknown, max: number): x is string {
  return typeof x === "string" && x.length > 0 && x.length <= max;
}

function asSong(x: unknown): SongInfo | null {
  if (!isRecord(x)) return null;
  const { title, url, duration, thumbnail } = x;
  if (!shortString(title, 500) || !shortString(url, 300) || !YOUTUBE.test(url)) return null;
  if (duration !== null && !(typeof duration === "number" && Number.isFinite(duration) && duration > 0)) return null;
  if (thumbnail !== null && !(shortString(thumbnail, 1000) && thumbnail.startsWith("https://"))) return null;
  return { title, url, duration, thumbnail };
}

function asSaved(x: unknown): SavedSong | null {
  if (!isRecord(x) || !SPEEDS.includes(x.speed as number)) return null;
  const song = asSong(x.song);
  return song && { song, speed: x.speed as number };
}

function asCurrent(x: unknown): SavedCurrent | null {
  const saved = asSaved(x);
  if (!saved || !isRecord(x)) return null;
  const { position, entryId } = x;
  if (typeof position !== "number" || !Number.isFinite(position) || position < 0) return null;
  const duration = saved.song.duration;
  // A song left at (or past) its end has finished: nothing to resume.
  if (duration !== null && position >= duration - 1) return null;
  const id = Number.isSafeInteger(entryId) && (entryId as number) > 0 ? (entryId as number) : null;
  return { ...saved, position, entryId: id };
}

/** The saved session in `raw`, or null when there is none worth restoring. */
export function parseSession(raw: string | null, now: number = Date.now()): SavedSession | null {
  if (!raw || raw.length > MAX_CHARS) return null;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecord(data) || data.v !== SESSION_VERSION) return null;
  const savedAt = data.savedAt;
  if (typeof savedAt !== "number" || now - savedAt > MAX_AGE_MS || savedAt - now > 60_000) return null;
  const current = data.current === null ? null : asCurrent(data.current);
  const queue = Array.isArray(data.queue)
    ? data.queue.slice(0, MAX_QUEUE).map(asSaved).filter((s): s is SavedSong => s !== null)
    : [];
  if (!current && queue.length === 0) return null;
  return { current, queue };
}

/** The JSON to save for `session`, trimmed to MAX_CHARS; null when there is nothing to keep. */
export function serializeSession(session: SavedSession, now: number = Date.now()): string | null {
  const { current } = session;
  if (!current && session.queue.length === 0) return null;
  const strip = ({ song, speed }: SavedSong): SavedSong => ({
    song: { title: song.title, url: song.url, duration: song.duration, thumbnail: song.thumbnail }, speed,
  });
  const queue = session.queue.slice(0, MAX_QUEUE).map(strip);
  const head = current && { ...strip(current), position: Math.round(current.position * 10) / 10, entryId: current.entryId };
  const encode = () => JSON.stringify({ v: SESSION_VERSION, savedAt: now, current: head, queue });
  let json = encode();
  // Too big (very long titles): keep the current song and as much of the queue as fits.
  while (json.length > MAX_CHARS && queue.length > 0) {
    queue.length = Math.floor(queue.length * 0.75);
    json = encode();
  }
  return json.length > MAX_CHARS ? null : json;
}
