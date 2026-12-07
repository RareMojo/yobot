import type { Action, Guild, HistoryPage, SongInfo, Stats, Timeframe, User } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, { credentials: "same-origin", ...init });
  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    // non-JSON (e.g. a proxy error page)
  }
  if (!resp.ok) {
    const message = (data as { error?: string } | null)?.error ?? `Request failed (${resp.status})`;
    throw new ApiError(resp.status, message);
  }
  return data as T;
}

// The custom header can't be sent cross-site without CORS, which the server never allows.
const POST_HEADERS = { "Content-Type": "application/json", "X-Requested-With": "yobot" };

export const api = {
  me: () => request<{ user: User }>("/api/me").then((r) => r.user),
  guilds: () => request<{ guilds: Guild[] }>("/api/guilds").then((r) => r.guilds),
  logout: () => request("/auth/logout", { method: "POST", headers: POST_HEADERS }),
  history: (guildId: string, mine: boolean, query: string, before?: number) => {
    const params = new URLSearchParams();
    if (mine) params.set("mine", "1");
    if (query) params.set("q", query);
    if (before !== undefined) params.set("before", String(before));
    return request<HistoryPage>(`/api/guilds/${guildId}/history?${params}`);
  },
  likeHistory: (guildId: string, entryId: number) =>
    request<{ ok: true; liked: boolean }>(`/api/guilds/${guildId}/history/${entryId}/like`, {
      method: "POST",
      headers: POST_HEADERS,
    }),
  stats: (guildId: string, timeframe: Timeframe, mine: boolean) =>
    request<Stats>(`/api/guilds/${guildId}/stats?timeframe=${timeframe}${mine ? "&mine=1" : ""}`),
  findSong: (guildId: string, query: string) =>
    request<SongInfo>(`/api/guilds/${guildId}/songs`, {
      method: "POST",
      headers: POST_HEADERS,
      body: JSON.stringify({ query }),
    }),
  recordWebPlay: (guildId: string, url: string, speed: number) =>
    request<{ ok: true; id: number }>(`/api/guilds/${guildId}/web-plays`, {
      method: "POST",
      headers: POST_HEADERS,
      body: JSON.stringify({ url, speed }),
    }),
  /** The MP3 stream of a song from `start` seconds, for an <audio> element. */
  listenUrl: (guildId: string, url: string, start: number) =>
    `/api/guilds/${guildId}/listen?${new URLSearchParams({ url, t: start.toFixed(1) })}`,
  action: (guildId: string, action: Action, body?: object) =>
    request<{ ok: true; [key: string]: unknown }>(`/api/guilds/${guildId}/${action}`, {
      method: "POST",
      headers: POST_HEADERS,
      body: JSON.stringify(body ?? {}),
    }),
};
