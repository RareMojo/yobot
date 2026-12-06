import { useCallback, useEffect, useState } from "react";
import { ChartColumn, CircleAlert, Headphones, Heart, History as HistoryIcon, LogOut, Radio, WifiOff } from "lucide-react";
import { api, ApiError } from "./api";
import type { Action, Guild, User } from "./types";
import { useGuildState } from "./useGuildState";
import { Player } from "./components/Player";
import { RequestForm } from "./components/RequestForm";
import { QueueList } from "./components/QueueList";
import { History } from "./components/History";
import { StatsView } from "./components/StatsView";
import { Avatar } from "./components/common";

const GUILD_KEY = "yobot.guild";
const TABS = [["player", "Player", Radio], ["stats", "Stats", ChartColumn]] as const;
type Tab = (typeof TABS)[number][0];

function tabFromHash(): Tab {
  const hash = location.hash.slice(1);
  return TABS.some(([id]) => id === hash) ? (hash as Tab) : "player";
}

/** The open tab lives in the URL hash, so bookmarks and reloads keep it. */
function useTab(): [Tab, (tab: Tab) => void] {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return [tab, (next) => {
    history.replaceState(null, "", next === "player" ? location.pathname : `#${next}`);
    setTab(next);
    window.scrollTo({ top: 0 });
  }];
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

  if (user === undefined) return <div className="boot"><img src="/yobot.png" alt="" className="boot-logo" /></div>;
  if (user === null) return <Login />;

  const state = live.state;
  const guild = guilds.find((g) => g.id === guildId);
  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-inner">
          <a className="brand" href="/" onClick={(e) => { e.preventDefault(); setTab("player"); }}>
            <img src="/yobot.png" alt="" width={34} height={34} />
            <span>YoBot</span>
          </a>
          {guild && (
            <div className="guild">
              <Avatar person={{ name: guild.name, avatar: guild.icon }} size={26} />
              {guilds.length > 1 ? (
                <select value={guildId ?? ""} onChange={(e) => chooseGuild(e.target.value)} aria-label="Server">
                  {guilds.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                </select>
              ) : (
                <span className="guild-name">{guild.name}</span>
              )}
            </div>
          )}
          {guildId && (
            <nav className="tabs" aria-label="Sections">
              {TABS.map(([id, label, Icon]) => (
                <button key={id} type="button" className={tab === id ? "active" : ""}
                        aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}>
                  <Icon size={16} aria-hidden="true" /> {label}
                </button>
              ))}
            </nav>
          )}
          <div className="spacer" />
          {live.connection === "closed" && guildId && (
            <span className="offline" title="Lost the connection to YoBot; retrying"><WifiOff size={16} /> Reconnecting</span>
          )}
          <div className="me">
            <Avatar person={user} size={30} />
            <span className="me-name">{user.name}</span>
            <button type="button" className="icon-btn small" title="Log out" aria-label="Log out"
                    onClick={() => api.logout().finally(() => setUser(null))}>
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </header>

      <main className="content">
        {!guildId ? (
          <div className="panel"><p className="muted">You aren't in any server with YoBot.</p></div>
        ) : tab === "stats" ? (
          <StatsView guildId={guildId} />
        ) : !state ? (
          <div className="player skeleton-player" aria-busy="true" />
        ) : (
          <>
            <Player state={state} receivedAt={live.receivedAt} act={act} />
            <div className="columns">
              <RequestForm state={state} act={act} />
              <QueueList state={state} act={act} />
            </div>
            <History guildId={guildId} state={state} act={act} onError={setToast} />
          </>
        )}
      </main>

      {toast && (
        <div className="toast" role="alert" onClick={() => setToast(null)}>
          <CircleAlert size={18} aria-hidden="true" /> <span>{toast}</span>
        </div>
      )}
    </div>
  );
}

function Login() {
  return (
    <div className="login">
      <div className="login-card">
        <img src="/yobot.png" alt="" className="login-logo" />
        <h1>YoBot</h1>
        <p className="login-lead">Your server's music, in the browser.</p>
        <ul className="login-points">
          <li><Headphones size={18} aria-hidden="true" /> See what's playing and control it from your voice channel</li>
          <li><HistoryIcon size={18} aria-hidden="true" /> Replay anything from the server's history</li>
          <li><Heart size={18} aria-hidden="true" /> Like songs and see what everyone listens to</li>
        </ul>
        <a className="btn primary large" href="/auth/login">Log in with Discord</a>
        <p className="login-fine">YoBot only sees your Discord name and avatar.</p>
      </div>
    </div>
  );
}
