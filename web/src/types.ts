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
}

export interface QueueEntry {
  query: string;
  is_url: boolean;
  speed: number;
  requester: string | null;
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
}

export type Action =
  | "play" | "pause" | "resume" | "skip" | "stop" | "clear"
  | "replay" | "like" | "volume" | "speed";
