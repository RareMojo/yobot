export interface User {
  id: string;
  name: string;
  avatar: string | null;
  /** The bot's owner: the admin page, and the only one who can add admins. */
  is_owner?: boolean;
  /** The owner or an approved admin: gets the admin page. */
  is_admin?: boolean;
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

// ---------------------------------------------------------------- admin page
export interface AdminPlay {
  id: number;
  title: string;
  url: string;
  speed: number;
  duration: number | null;
  played_at: string | null;
  source: "discord" | "web";
  requester: Person;
}

export interface PlayFilters {
  q: string;
  user: string;
  /** ISO times (UTC) or "" */
  start: string;
  end: string;
}

export interface TrashBatch {
  id: number;
  description: string;
  plays: number;
  rows: number;
  deleted_at: string | null;
}

export interface AdminPerson extends Person {
  music: number;
  commands: number;
}

export interface BackupFile {
  name: string;
  size: number;
  time: string;
}

export interface BackupStatus {
  local: BackupFile[];
  remote: string | null;
  rclone: boolean;
  enabled: boolean;
  interval_hours: number;
  keep: number;
  remote_keep_days: number;
  next_run: string | null;
  last: { time: string; ok: boolean; message: string } | null;
}

export interface AdminUser {
  id: string;
  /** null when the bot can't see this account (it shares no server with it). */
  name: string | null;
  avatar: string | null;
}

export interface Permissions {
  owner: AdminUser;
  admins: AdminUser[];
  /** Only the owner can add or remove admins. */
  can_edit: boolean;
}

export type SettingValue = string | number | boolean | string[];

export interface Setting {
  key: string;
  label: string;
  /** text, bool, readonly, ids, int:min:max, choice:a|b */
  kind: string;
  applies: "live" | "restart" | "readonly";
  help: string;
  value: SettingValue;
  names: Record<string, string>;
  /** Read-only for this viewer (owner_id always; the owner-only settings for admins). */
  locked: boolean;
}

export interface Settings {
  groups: { title: string; items: Setting[] }[];
  other: Record<string, unknown>;
  playing: string[];
  admin_restart_minutes: number;
}

export interface AuditEntry {
  id: number;
  at: string | null;
  user_id: string;
  user_name: string;
  action: string;
  details: string;
  guild_id: string | null;
  guild_name: string | null;
  /** A refused attempt. */
  denied: boolean;
}
