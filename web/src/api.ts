import type {
  Action, AdminPerson, AdminUser, AuditEntry, Permissions, AdminPlay, BackupFile, BackupStatus, Guild, HistoryPage, PlayFilters, Settings,
  SettingValue, SongInfo, Stats, Timeframe, TrashBatch, User,
} from "./types";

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
  me: () => request<{ user: User; is_owner?: boolean; is_admin?: boolean }>("/api/me")
    .then((r) => ({ ...r.user, is_owner: !!r.is_owner, is_admin: !!r.is_admin })),
  guilds: () => request<{ guilds: Guild[] }>("/api/guilds").then((r) => r.guilds),
  logout: () => request("/auth/logout", { method: "POST", headers: POST_HEADERS }),
  history: (guildId: string, mine: boolean, browser: boolean, query: string, before?: number) => {
    const params = new URLSearchParams();
    if (mine) params.set("mine", "1");
    if (browser) params.set("browser", "1");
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

const post = <T>(path: string, body?: object) =>
  request<T>(path, { method: "POST", headers: POST_HEADERS, body: JSON.stringify(body ?? {}) });

const filterParams = (f: PlayFilters, before?: number) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(f)) if (value) params.set(key, value);
  if (before !== undefined) params.set("before", String(before));
  return params;
};

type Where = "local" | "remote";
type RangeBody = { tables: ("music" | "commands")[]; start: string | null; end: string | null };
type Counts = { music?: number; commands?: number };

/** The owner-only admin page. */
export const adminApi = {
  settings: () => request<Settings>("/api/admin/settings"),
  saveSettings: (changes: Record<string, SettingValue>) =>
    post<{ ok: true; changed: string[]; restart_needed: string[] }>("/api/admin/settings", { changes }),
  restart: () => post<{ ok: true }>("/api/admin/restart", { confirm: true }),
  overview: () => request<{ playing: string[]; is_owner: boolean; admin_restart_minutes: number }>("/api/admin/overview"),
  console: (after: number) =>
    request<{ lines: { n: number; text: string }[]; last: number }>(`/api/admin/console?after=${after}`),

  permissions: () => request<Permissions>("/api/admin/permissions"),
  addAdmin: (userId: string) => post<{ ok: true; admin: AdminUser }>("/api/admin/permissions/add", { user_id: userId }),
  removeAdmin: (userId: string) => post<{ ok: true }>(`/api/admin/permissions/${userId}/remove`),
  audit: (deniedOnly: boolean, before?: number) => {
    const params = new URLSearchParams();
    if (deniedOnly) params.set("denied", "1");
    if (before !== undefined) params.set("before", String(before));
    return request<{ items: AuditEntry[]; more: boolean }>(`/api/admin/audit?${params}`);
  },

  backups: () => request<BackupStatus>("/api/admin/backups"),
  remoteBackups: () => request<{ items: BackupFile[] }>("/api/admin/backups/remote").then((r) => r.items),
  runBackup: () => post<{ ok: boolean; message: string }>("/api/admin/backups/run"),
  downloadUrl: (name: string) => `/api/admin/backups/${encodeURIComponent(name)}/download`,
  checkBackup: (name: string, where: Where) =>
    post<{ ok: true; counts: Record<string, number> }>(`/api/admin/backups/${encodeURIComponent(name)}/check`, { where }),
  restoreBackup: (name: string, where: Where) =>
    post<{ ok: true; safety: string }>(`/api/admin/backups/${encodeURIComponent(name)}/restore`, { where, confirm: name }),
  deleteBackup: (name: string, where: Where) =>
    post<{ ok: true }>(`/api/admin/backups/${encodeURIComponent(name)}/delete`, { where }),

  plays: (guildId: string, f: PlayFilters, before?: number) =>
    request<{ items: AdminPlay[]; more: boolean; total: number }>(`/api/admin/guilds/${guildId}/plays?${filterParams(f, before)}`),
  deletePlays: (guildId: string, ids: number[]) =>
    post<{ ok: true; plays: number; rows: number }>(`/api/admin/guilds/${guildId}/plays/delete`, { ids }),
  deleteMatching: (guildId: string, f: PlayFilters, expect: number) =>
    post<{ ok: true; plays: number; rows: number }>(`/api/admin/guilds/${guildId}/plays/delete-matching`, { ...f, expect }),
  trash: (guildId: string) => request<{ items: TrashBatch[] }>(`/api/admin/guilds/${guildId}/trash`).then((r) => r.items),
  restoreTrash: (guildId: string, batchId: number) =>
    post<{ ok: true; rows: number }>(`/api/admin/guilds/${guildId}/trash/${batchId}/restore`),

  people: (guildId: string) => request<{ items: AdminPerson[] }>(`/api/admin/guilds/${guildId}/people`).then((r) => r.items),
  erasePerson: (guildId: string, userId: string) =>
    post<{ ok: true; music: number; commands: number }>(`/api/admin/guilds/${guildId}/people/${userId}/erase`),
  commands: (guildId: string) =>
    request<{ items: { name: string; count: number }[] }>(`/api/admin/guilds/${guildId}/commands`).then((r) => r.items),
  resetCommands: (guildId: string, name?: string) =>
    post<{ ok: true; deleted: number }>(`/api/admin/guilds/${guildId}/commands/reset`, name ? { name } : {}),
  countRange: (guildId: string, body: RangeBody) =>
    post<{ counts: Counts }>(`/api/admin/guilds/${guildId}/range/count`, body).then((r) => r.counts),
  deleteRange: (guildId: string, body: RangeBody, expect: Counts) =>
    post<{ ok: true; deleted: Counts }>(`/api/admin/guilds/${guildId}/range/delete`, { ...body, expect }),
  exportUrl: (guildId: string, table: "music" | "commands") => `/api/admin/guilds/${guildId}/export/${table}.csv`,
};
