export interface User {
  id: string;
  name: string;
  avatar: string | null;
}

export interface Guild {
  id: string;
  name: string;
  icon: string | null;
}

export interface Channel {
  id: string;
  name: string;
}

export interface NowPlaying {
  title: string | null;
  url: string | null;
  duration: number | null;
  thumbnail: string | null;
  position: number;
  speed: number;
  paused: boolean;
  requester: string | null;
  requester_avatar: string | null;
  /** Browser player: the stream is still starting (or catching up after a jump). */
  buffering?: boolean;
}

export interface QueueEntry {
  query: string;
  is_url: boolean;
  /** Browser player: the song's title (queued songs are already looked up). */
  title?: string;
  speed: number;
  requester: string | null;
  requester_avatar: string | null;
}

export interface PlayerState {
  guild: Guild;
  bot_channel: Channel | null;
  user_channel: Channel | null;
  can_control: boolean;
  can_start: boolean;
  voice_channels: Channel[];
  has_music_channel: boolean;
  loading: boolean;
  now_playing: NowPlaying | null;
  queue: QueueEntry[];
  volume: number;
  speeds: number[];
  server_time: number;
  /** Set when the page plays the music itself: "own" player or "along" with Discord. */
  browser?: "own" | "along";
}

/** A song looked up for the browser player. */
export interface SongInfo {
  title: string;
  url: string;
  duration: number | null;
  thumbnail: string | null;
}

export type Action =
  | "play" | "pause" | "resume" | "skip" | "stop" | "clear"
  | "replay" | "like" | "volume" | "speed" | "seek";

export interface Person {
  id: string | null;
  name: string;
  avatar: string | null;
}

export interface HistoryItem {
  id: number;
  title: string;
  url: string;
  speed: number;
  duration: number | null;
  played_at: string | null;
  liked: boolean;
  requester: Person;
  /** "web" for songs played in the browser player. */
  source: "discord" | "web";
}

export interface HistoryPage {
  items: HistoryItem[];
  more: boolean;
}

export type Timeframe = "week" | "month" | "year" | "all";

export interface SongCount {
  title: string;
  url: string;
  count: number;
}

export interface Stats {
  timeframe: Timeframe;
  summary: {
    plays: number;
    listening_seconds: number;
    songs: number;
    listeners: number;
    likes: number;
    skips: number;
  };
  top_songs: SongCount[];
  most_liked: SongCount[];
  most_skipped: SongCount[];
  top_listeners: (Person & { count: number; listening_seconds: number })[];
  /** [day of week (0 = Sunday), hour, count] in UTC */
  activity_utc: [number, number, number][];
}
