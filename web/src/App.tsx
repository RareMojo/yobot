import { useCallback, useEffect, useState } from "react";
import { ChartColumn, CircleAlert, Headphones, Heart, History as HistoryIcon, LogOut, Radio, RadioTower, Shield, Undo2, WifiOff } from "lucide-react";
import { api, ApiError } from "./api";
import type { Action, Guild, PlayerState, User } from "./types";
import { useBrowserPlayer, useListenAlong } from "./useBrowserPlayer";
import { useGuildState } from "./useGuildState";
import { useTabIcon } from "./useTabIcon";
import { Player } from "./components/Player";
import { RequestForm } from "./components/RequestForm";
import { QueueList } from "./components/QueueList";
import { History } from "./components/History";
import { StatsView } from "./components/StatsView";
import { Avatar, Toggle } from "./components/common";
import { AdminView } from "./components/admin/AdminView";

const GUILD_KEY = "yobot.guild";
const TABS = [["player", "Player", Radio], ["stats", "Stats", ChartColumn], ["admin", "Admin", Shield]] as const;
type Tab = (typeof TABS)[number][0];

/** Shell shows Admin only to the owner and admins (and the server refuses anyone else). */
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
  return (
    <Shell user={user} guilds={guilds} guildId={guildId} chooseGuild={chooseGuild} tab={tab} setTab={setTab}
           live={live} act={act} toast={toast} setToast={setToast} onLogout={() => api.logout().finally(() => setUser(null))} />
  );
}

type Mode = "discord" | "browser";

/** Where the music plays: Discord (the bot) or this browser. Not in voice means browser. */
function useMode(state: PlayerState | null): [Mode, (m: Mode) => void, boolean] {
  const inVoice = !!state?.user_channel;
  const [choice, setChoice] = useState<Mode | null>(null);
  useEffect(() => {
    if (!state) return;
    // First time we know: start where you can listen. Leaving voice moves you to the browser.
    if (choice === null) setChoice(inVoice ? "discord" : "browser");
    else if (!inVoice && choice === "discord") setChoice("browser");
  }, [state, inVoice, choice]);
  return [choice ?? "browser", setChoice, inVoice];
}

function Shell({ user, guilds, guildId, chooseGuild, tab, setTab, live, act, toast, setToast, onLogout }: {
  user: User; guilds: Guild[]; guildId: string | null; chooseGuild: (id: string) => void;
  tab: Tab; setTab: (t: Tab) => void; live: ReturnType<typeof useGuildState>;
  act: (action: Action, body?: object) => Promise<boolean>;
  toast: string | null; setToast: (t: string | null) => void; onLogout: () => void;
}) {
  const discordState = live.state;
  const [mode, setMode, inVoice] = useMode(discordState);
  const [along, setAlong] = useState(false);
  const own = useBrowserPlayer(guildId, user, setToast);
  const alongPlayer = useListenAlong(guildId, discordState, live.receivedAt, mode === "browser" && along);
  useEffect(() => { setAlong(false); }, [guildId]);

  // Only one thing plays at a time: leaving your own player pauses it.
  useEffect(() => { if (mode !== "browser" || along) own.pause(); }, [mode, along, own.pause]);

  let state = discordState;
  let receivedAt = live.receivedAt;
  let doAct = act;
  if (discordState && mode === "browser") {
    if (along) {
      state = alongPlayer.view(discordState);
      doAct = alongPlayer.act;
    } else {
      state = own.view(discordState);
      receivedAt = own.receivedAt;
      doAct = own.act;
    }
  }
  useTabIcon(state?.now_playing?.url, state?.now_playing?.thumbnail);
  const guild = guilds.find((g) => g.id === guildId);
  const botPlaying = discordState?.now_playing ?? null;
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
          {(guildId || user.is_admin) && (
            <nav className="tabs" aria-label="Sections">
              {TABS.filter(([id]) => id === "admin" ? user.is_admin : guildId).map(([id, label, Icon]) => (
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
                    onClick={onLogout}>
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </header>

      <main className="content">
        {tab === "admin" && user.is_admin ? (
          <AdminView guildId={guildId} guildName={guild?.name ?? ""} isOwner={!!user.is_owner} />
        ) : !guildId ? (
          <div className="panel"><p className="muted">You aren't in any server with YoBot.</p></div>
        ) : tab === "stats" ? (
          <StatsView guildId={guildId} />
        ) : !state ? (
          <div className="player skeleton-player" aria-busy="true" />
        ) : (
          <>
            <div className="modebar">
              <span className="modebar-label">Play in</span>
              <Toggle value={mode} onChange={setMode} label="Where the music plays"
                      options={[["discord", "Discord"], ["browser", "Browser"]]}
                      disabled={inVoice ? undefined : { discord: "Join a voice channel in Discord to play there" }} />
              {mode === "browser" && !along && botPlaying && (
                <button type="button" className="btn ghost small" onClick={() => setAlong(true)}>
                  <RadioTower size={15} aria-hidden="true" /> Listen along to Discord
                </button>
              )}
              {mode === "browser" && along && (
                <button type="button" className="btn ghost small" onClick={() => setAlong(false)}>
                  <Undo2 size={15} aria-hidden="true" /> Back to my player
                </button>
              )}
            </div>
            <Player state={state} receivedAt={receivedAt} act={doAct} />
            <div className="columns">
              <RequestForm state={state} act={doAct} />
              <QueueList state={state} act={doAct} />
            </div>
            <History guildId={guildId} state={state} act={doAct} onError={setToast} />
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
