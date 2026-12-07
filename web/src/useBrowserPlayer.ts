import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { parseSession, serializeSession, sessionKey } from "./browserSession";
import type { Action, NowPlaying, PlayerState, QueueEntry, SongInfo, User } from "./types";

const VOLUME_KEY = "yobot.browserVolume";
const SPEEDS = [0.75, 1, 1.25];

/** An <audio> element that changes pitch with speed, like the Discord player's speed buttons. */
function makeAudio(): HTMLAudioElement {
  const audio = new Audio();
  audio.preload = "auto";
  audio.preservesPitch = false;
  return audio;
}

function useVolume(): [number, (v: number) => void] {
  const [volume, setVolume] = useState(() => {
    const saved = Number(localStorage.getItem(VOLUME_KEY));
    return Number.isFinite(saved) && localStorage.getItem(VOLUME_KEY) !== null ? saved : 50;
  });
  return [volume, (v: number) => {
    localStorage.setItem(VOLUME_KEY, String(v));
    setVolume(v);
  }];
}

/** Tracks a stream's position: `offset` is where the stream started in the song. */
function positionOf(audio: HTMLAudioElement, offset: number): number {
  return offset + (Number.isFinite(audio.currentTime) ? audio.currentTime : 0);
}

interface Current {
  song: SongInfo; speed: number; offset: number;
  /** Restored from the queue after a reload: not started (or recorded) yet. */
  fresh?: boolean;
}
interface Queued { song: SongInfo; speed: number }

export interface BrowserPlayer {
  /** The page's own player as the same state the Discord player sends, merged onto `base`. */
  view: (base: PlayerState) => PlayerState;
  receivedAt: number;
  act: (action: Action, body?: object) => Promise<boolean>;
  /** Stops the sound without forgetting the song and queue (switching to Discord or listen along). */
  pause: () => void;
}

/** localStorage, which may be full or turned off: then the session just isn't kept. */
function storage<T>(fn: () => T): T | null {
  try {
    return fn();
  } catch {
    return null;
  }
}

/**
 * The browser's own player: songs are looked up and streamed as MP3 by the bot, played
 * by an <audio> element here. Each song started from the beginning is recorded as a
 * "web" play in the server's history. The song, its position and speed and the queue are
 * kept in localStorage per user and server, and come back paused after a page reload.
 */
export function useBrowserPlayer(guildId: string | null, user: User, onError: (m: string) => void): BrowserPlayer {
  const audio = useMemo(makeAudio, []);
  const [current, setCurrentState] = useState<Current | null>(null);
  const [queue, setQueueState] = useState<Queued[]>([]);
  const [paused, setPaused] = useState(false);
  const [buffering, setBuffering] = useState(false);
  const [lookups, setLookups] = useState(0);
  const [volume, setVolume] = useVolume();
  const [mark, setMark] = useState({ position: 0, at: performance.now() });

  // Refs mirror the state for event handlers and back-to-back actions.
  const currentRef = useRef<Current | null>(null);
  const queueRef = useRef<Queued[]>([]);
  const entryRef = useRef<{ song: SongInfo; id: number } | null>(null);  // history entry, for likes
  const errorRef = useRef(onError);
  errorRef.current = onError;
  const saveKeyRef = useRef<string | null>(null);  // where this server's session is saved
  // Only a tab the player was used in saves, so an idle or older tab of the page can't
  // overwrite (or, empty, delete) the session another tab is playing.
  const ownsRef = useRef(false);
  // Set while the page unloads: the cut-off stream can then fire "error" or "ended",
  // which must not skip songs (and save the shorter queue) on the way out.
  const leavingRef = useRef(false);
  const setCurrent = (c: Current | null) => { currentRef.current = c; setCurrentState(c); };
  const setQueue = (q: Queued[]) => { queueRef.current = q; setQueueState(q); };

  useEffect(() => { audio.volume = volume / 100; }, [audio, volume]);

  const capture = useCallback(() => {
    setMark({ position: positionOf(audio, currentRef.current?.offset ?? 0), at: performance.now() });
  }, [audio]);

  const play = useCallback(() => {
    audio.play().catch((e: DOMException) => {
      if (e.name === "NotAllowedError") {
        setPaused(true);
        errorRef.current("Your browser blocked autoplay. Press play to start the song.");
      }
    });
  }, [audio]);

  /** Points the <audio> element at `c` (its song from c.offset), playing it unless paused. */
  const load = useCallback((c: Current, andPlay: boolean) => {
    if (!guildId) return;
    audio.src = api.listenUrl(guildId, c.song.url, c.offset);
    audio.defaultPlaybackRate = c.speed;  // a new source resets playbackRate to this
    audio.playbackRate = c.speed;
    setBuffering(andPlay);
    setMark({ position: c.offset, at: performance.now() });
    if (andPlay) play();
  }, [audio, guildId, play]);

  const stopAll = useCallback(() => {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    setCurrent(null);
    entryRef.current = null;
    setPaused(false);
    setBuffering(false);
  }, [audio]);

  /** Saves the session as it is right now (refs, so it can run from any event). */
  const save = useCallback(() => {
    const key = saveKeyRef.current;
    if (!key || !ownsRef.current || leavingRef.current) return;
    const c = currentRef.current;
    const entry = entryRef.current;
    const json = serializeSession({
      current: c && {
        song: c.song, speed: c.speed,
        position: audio.getAttribute("src") ? positionOf(audio, c.offset) : c.offset,
        entryId: entry && entry.song === c.song ? entry.id : null,
      },
      queue: queueRef.current,
    });
    storage(() => (json ? localStorage.setItem(key, json) : localStorage.removeItem(key)));
  }, [audio]);

  /** Records a web play; songs restored from an earlier visit may need looking up again first. */
  const record = useCallback(async (gid: string, song: SongInfo, speed: number) => {
    try {
      return await api.recordWebPlay(gid, song.url, speed);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 409)) throw e;
      await api.findSong(gid, song.url);  // the bot forgot the lookup (it keeps them 30 minutes)
      return await api.recordWebPlay(gid, song.url, speed);
    }
  }, []);

  const start = useCallback(async (song: SongInfo, speed: number) => {
    if (!guildId) return;
    // Recorded first, so the history (which refreshes when the song changes) already has it.
    const entry = await record(guildId, song, speed).catch(() => null);  // plays regardless
    const c = { song, speed, offset: 0 };
    setCurrent(c);
    entryRef.current = entry && { song, id: entry.id };
    setPaused(false);
    load(c, true);
  }, [guildId, load, record]);

  const next = useCallback(() => {
    const [first, ...rest] = queueRef.current;
    setQueue(rest);
    if (first) start(first.song, first.speed);
    else stopAll();
  }, [start, stopAll]);
  const nextRef = useRef(next);
  nextRef.current = next;

  useEffect(() => {
    const handlers: [string, () => void][] = [
      ["playing", () => { setBuffering(false); capture(); }],
      ["waiting", () => { setBuffering(true); capture(); }],
      ["pause", capture],
      ["ratechange", capture],
      ["ended", () => { if (!leavingRef.current) nextRef.current(); }],
      ["error", () => {
        if (!audio.getAttribute("src") || leavingRef.current) return;  // stopped on purpose, or leaving
        errorRef.current("Couldn't play that song in the browser. Skipping it.");
        nextRef.current();
      }],
    ];
    handlers.forEach(([type, fn]) => audio.addEventListener(type, fn));
    const id = window.setInterval(() => { if (!audio.paused) capture(); }, 5000);  // keep the bar honest
    return () => {
      handlers.forEach(([type, fn]) => audio.removeEventListener(type, fn));
      window.clearInterval(id);
    };
  }, [audio, capture]);

  // Each server has its own session: restore the saved one, paused where it was left
  // (browsers block autoplay, so the user presses play). Switching servers saves this one.
  useEffect(() => {
    if (!guildId) return;
    const key = sessionKey(user.id, guildId);
    const raw = storage(() => localStorage.getItem(key));
    const saved = parseSession(raw);
    if (raw !== null && !saved) storage(() => localStorage.removeItem(key));  // stale or broken
    if (saved) {
      setQueue(saved.queue);
      const c = saved.current;
      if (c) {
        setCurrent({ song: c.song, speed: c.speed, offset: c.position });
        entryRef.current = c.entryId !== null ? { song: c.song, id: c.entryId } : null;
      } else {
        // The song had ended: the next one waits, paused at its start.
        const [first, ...rest] = saved.queue;
        setCurrent({ song: first.song, speed: first.speed, offset: 0, fresh: true });
        setQueue(rest);
      }
      setPaused(true);
      setMark({ position: currentRef.current?.offset ?? 0, at: performance.now() });
    }
    saveKeyRef.current = key;
    ownsRef.current = false;  // until the player is used here
    return () => {
      save();
      saveKeyRef.current = null;
      setQueue([]);
      stopAll();
    };
  }, [guildId, user.id, save, stopAll]);

  // Saved on every change, every few seconds while playing (mark), and when the page goes away.
  useEffect(save, [save, current, queue, paused, mark]);
  useEffect(() => {
    const onHide = () => { if (document.visibilityState === "hidden") save(); };
    const onLeave = () => {
      save();
      leavingRef.current = true;
    };
    const onShow = () => { leavingRef.current = false; };  // back from the browser's page cache
    window.addEventListener("beforeunload", onLeave);
    window.addEventListener("pagehide", onLeave);
    window.addEventListener("pageshow", onShow);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.removeEventListener("beforeunload", onLeave);
      window.removeEventListener("pagehide", onLeave);
      window.removeEventListener("pageshow", onShow);
      document.removeEventListener("visibilitychange", onHide);
    };
  }, [save]);

  const act = useCallback(async (action: Action, args?: object): Promise<boolean> => {
    if (!guildId) return false;
    const body = (args ?? {}) as Record<string, unknown>;
    const c = currentRef.current;
    if (action !== "volume" && action !== "like") ownsRef.current = true;
    leavingRef.current = false;  // still here after all (e.g. beforeunload for a download link)
    try {
      switch (action) {
        case "play": {
          const speed = SPEEDS.includes(body.speed as number) ? (body.speed as number) : 1;
          setLookups((n) => n + 1);
          try {
            const song = await api.findSong(guildId, String(body.query ?? ""));
            if (currentRef.current) setQueue([...queueRef.current, { song, speed }]);
            else await start(song, speed);
          } finally {
            setLookups((n) => n - 1);
          }
          return true;
        }
        case "pause":
          audio.pause();
          setPaused(true);
          return !!c;
        case "resume":
          if (!c) return false;
          setPaused(false);
          if (c.fresh) {
            // First play of a song restored from the queue: it goes into the history now.
            setCurrent({ ...c, fresh: false });
            record(guildId, c.song, c.speed)
              .then((entry) => { if (currentRef.current?.song === c.song) entryRef.current = { song: c.song, id: entry.id }; })
              .catch(() => {});
          }
          if (!audio.getAttribute("src")) load(c, true);
          else play();
          return true;
        case "skip":
          next();
          return true;
        case "stop":
          setQueue([]);
          stopAll();
          return true;
        case "clear":
          setQueue([]);
          return true;
        case "replay":
          if (!c) return false;
          setQueue([{ song: c.song, speed: c.speed }, ...queueRef.current]);
          return true;
        case "like": {
          const entry = entryRef.current;
          if (!c || !entry || entry.song !== c.song) {
            errorRef.current("Give it a second: the song is still being added to the history.");
            return false;
          }
          // The history's like button toggles; liking from the player always ends liked.
          if (!(await api.likeHistory(guildId, entry.id)).liked) await api.likeHistory(guildId, entry.id);
          return true;
        }
        case "volume":
          setVolume(Number(body.volume));
          return true;
        case "speed": {
          if (!c) return false;
          const speed = SPEEDS[SPEEDS.indexOf(c.speed) + Number(body.step)];
          if (speed === undefined) return false;
          setCurrent({ ...c, speed });
          audio.defaultPlaybackRate = speed;
          audio.playbackRate = speed;  // instant: the browser changes speed in place
          return true;
        }
        case "seek": {
          if (!c) return false;
          const moved = { ...c, offset: Number(body.position) };
          setCurrent(moved);
          load(moved, !paused);
          return true;
        }
      }
    } catch (e) {
      errorRef.current(e instanceof Error ? e.message : "Something went wrong.");
    }
    return false;
  }, [audio, guildId, load, next, paused, play, record, setVolume, start, stopAll]);

  const view = useCallback((base: PlayerState): PlayerState => {
    const nowPlaying: NowPlaying | null = current && {
      title: current.song.title, url: current.song.url, duration: current.song.duration,
      thumbnail: current.song.thumbnail, position: mark.position, speed: current.speed,
      paused: paused || buffering, buffering: buffering && !paused,
      requester: user.name, requester_avatar: user.avatar,
    };
    const entries: QueueEntry[] = queue.map(({ song, speed }) => ({
      query: song.url, is_url: true, title: song.title, speed, requester: user.name, requester_avatar: user.avatar,
    }));
    return {
      ...base, browser: "own", can_control: true, can_start: true, has_music_channel: true,
      loading: lookups > 0 && !current, now_playing: nowPlaying, queue: entries, volume, speeds: SPEEDS,
    };
  }, [buffering, current, lookups, mark, paused, queue, user, volume]);

  const pause = useCallback(() => {
    if (!audio.paused) {
      audio.pause();
      setPaused(true);
    }
  }, [audio]);

  return { view, receivedAt: mark.at, act, pause };
}

const DRIFT = 3;  // seconds out of step with Discord before the stream restarts

/**
 * Listen along: plays what the bot is playing in Discord, in step with it. The stream
 * starts a little ahead of the bot's position to make up for its own startup time,
 * which is measured each time; pauses, speed changes and jumps follow the bot.
 */
export function useListenAlong(guildId: string | null, base: PlayerState | null, receivedAt: number, enabled: boolean) {
  const audio = useMemo(makeAudio, []);
  const [volume, setVolume] = useVolume();
  const stream = useRef<{ url: string; offset: number; requestedAt: number | null } | null>(null);
  const startup = useRef(1.5);  // seconds from asking for a stream to hearing it
  const [tick, setTick] = useState(0);

  useEffect(() => { audio.volume = volume / 100; }, [audio, volume]);
  useEffect(() => {
    const onPlaying = () => {
      const s = stream.current;
      if (s?.requestedAt != null) {
        startup.current = Math.min(8, Math.max(0.5, (performance.now() - s.requestedAt) / 1000));
        s.requestedAt = null;
      }
    };
    audio.addEventListener("playing", onPlaying);
    const id = window.setInterval(() => setTick((t) => t + 1), 10000);  // re-check drift now and then
    return () => {
      audio.removeEventListener("playing", onPlaying);
      window.clearInterval(id);
    };
  }, [audio]);

  const np = base?.now_playing ?? null;
  useEffect(() => {
    if (!enabled || !guildId || !np?.url) {
      if (stream.current) {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
        stream.current = null;
      }
      return;
    }
    const elapsed = np.paused ? 0 : Math.max(0, (performance.now() - receivedAt) / 1000) * np.speed;
    const target = np.position + elapsed;
    const s = stream.current;
    const starting = s?.requestedAt != null;
    const drift = s && !starting ? Math.abs(positionOf(audio, s.offset) - target) : 0;
    if (!s || s.url !== np.url || drift > DRIFT) {
      const offset = target + (np.paused ? 0 : startup.current * np.speed);
      stream.current = { url: np.url, offset, requestedAt: performance.now() };
      audio.src = api.listenUrl(guildId, np.url, offset);
    }
    audio.defaultPlaybackRate = np.speed;
    audio.playbackRate = np.speed;
    if (np.paused) audio.pause();
    else audio.play().catch(() => {});
  }, [audio, enabled, guildId, np, receivedAt, tick]);

  const view = useCallback((state: PlayerState): PlayerState => (
    { ...state, browser: "along", can_control: false, can_start: false, volume }
  ), [volume]);

  const act = useCallback(async (action: Action, args?: object) => {
    const body = (args ?? {}) as Record<string, unknown>;
    if (action !== "volume") return false;
    setVolume(Number(body.volume));
    return true;
  }, [setVolume]);

  return { view, act };
}
