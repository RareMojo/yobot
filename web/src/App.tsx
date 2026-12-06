import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { Action, Guild, User } from "./types";
import { useGuildState } from "./useGuildState";
import { NowPlaying } from "./components/NowPlaying";
import { Controls } from "./components/Controls";
import { RequestForm } from "./components/RequestForm";
import { QueueList } from "./components/QueueList";
import { History } from "./components/History";
import { StatsView } from "./components/StatsView";

const GUILD_KEY = "yobot.guild";
const TABS = [["player", "Player"], ["stats", "Stats"]] as const;
type Tab = (typeof TABS)[number][0];

function tabFromHash(): Tab {
  const hash = location.hash.slice(1);
  return TABS.some(([id]) => id === hash) ? (hash as Tab) : "player";
}

/** The open tab lives in the URL hash, so Back and bookmarks work. */
function useTab(): [Tab, (tab: Tab) => void] {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return [tab, (next) => { location.hash = next === "player" ? "" : next; setTab(next); }];
}

export default function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [guilds, setGuilds] = useState<Guild[]>([]);
  const [guildId, setGuildId] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [tab, setTab] = useTab();

  useEffect(() => {
    api.me()
      .then(async (me) => {
        const list = await api.guilds();
        setGuilds(list);
        const saved = localStorage.getItem(GUILD_KEY);
        setGuildId(list.find((g) => g.id === saved)?.id ?? list[0]?.id ?? null);
        setUser(me);
      })
      .catch(() => setUser(null));
  }, []);

  useEffect(() => {
    if (!toast) return;
    const id = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(id);
  }, [toast]);

  const signedOut = useCallback(() => setUser(null), []);
  const live = useGuildState(user ? guildId : null, signedOut);

  const act = useCallback(async (action: Action, body?: object) => {
    if (!guildId) return false;
    try {
      await api.action(guildId, action, body);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setUser(null);
      setToast(e instanceof Error ? e.message : "Something went wrong.");
      return false;
    }
  }, [guildId]);

  const chooseGuild = (id: string) => {
    localStorage.setItem(GUILD_KEY, id);
    setGuildId(id);
  };

  if (user === undefined) return <div className="center muted">Loading…</div>;
  if (user === null) return <Login />;

  const state = live.state;
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><img src="/favicon.svg" alt="" width={28} height={28} /> YoBot Music</div>
        {guilds.length > 1 && (
          <select value={guildId ?? ""} onChange={(e) => chooseGuild(e.target.value)} aria-label="Server">
            {guilds.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        )}
        {guilds.length === 1 && <span className="guild-name">{guilds[0].name}</span>}
        <div className="spacer" />
        {live.connection !== "open" && guildId && <span className="status">Reconnecting…</span>}
        <div className="user">
          {user.avatar && <img src={user.avatar} alt="" width={28} height={28} referrerPolicy="no-referrer" />}
          <span>{user.name}</span>
          <button type="button" className="link" onClick={() => api.logout().finally(() => setUser(null))}>Log out</button>
        </div>
      </header>

      {guildId && (
        <nav className="tabs" aria-label="Sections">
          {TABS.map(([id, label]) => (
            <button key={id} type="button" className={tab === id ? "active" : ""}
                    aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
        </nav>
      )}

      <main>
        {!guildId ? (
          <p className="center muted">You aren't in any server with YoBot.</p>
        ) : tab === "stats" ? (
          <StatsView guildId={guildId} />
        ) : !state ? (
          <p className="center muted">Connecting…</p>
        ) : (
          <>
            <NowPlaying info={state.now_playing} loading={state.loading} receivedAt={live.receivedAt} />
            <Controls state={state} act={act} />
            {!state.can_control && state.bot_channel && (
              <p className="notice">Join 🔊 {state.bot_channel.name} in Discord to use the controls.</p>
            )}
            <div className="columns">
              <RequestForm state={state} act={act} />
              <QueueList state={state} act={act} />
            </div>
            <History guildId={guildId} state={state} act={act} />
          </>
        )}
      </main>

      {toast && <div className="toast" role="alert" onClick={() => setToast(null)}>{toast}</div>}
    </div>
  );
}

function Login() {
  return (
    <div className="login">
      <div className="card login-card">
        <img src="/favicon.svg" alt="" width={56} height={56} />
        <h1>YoBot Music</h1>
        <p className="muted">See what's playing and control the music from your browser. Log in with the Discord account you use in the server.</p>
        <a className="primary button" href="/auth/login">Log in with Discord</a>
      </div>
    </div>
  );
}
