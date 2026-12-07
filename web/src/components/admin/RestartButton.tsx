import { useState } from "react";
import { Power } from "lucide-react";
import { adminApi, api } from "../../api";
import type { AdminTools } from "./AdminView";

/** Restarts the bot after a confirmation (the owner any time; admins at most every so often). */
export function RestartButton({ tools, primary = false }: { tools: AdminTools; primary?: boolean }) {
  const [restarting, setRestarting] = useState(false);

  const restart = async () => {
    let playing: string[] = [];
    let owner = true;
    let minutes = 30;
    try {
      const o = await adminApi.overview();
      playing = o.playing;
      owner = o.is_owner;
      minutes = o.admin_restart_minutes;
    } catch {
      // ask anyway
    }
    tools.confirm({
      title: "Restart YoBot?",
      danger: true,
      body: (
        <>
          {playing.length > 0 && (
            <p><strong>Music is playing in {playing.join(", ")}.</strong> It stops, and the queue is lost.</p>
          )}
          <p>The bot goes offline for a few seconds and starts again. Everyone using this page is logged out, you included.</p>
          {!owner && <p className="muted">Admins can restart the bot once every {minutes} minutes.</p>}
        </>
      ),
      confirmLabel: "Restart",
      onConfirm: async () => {
        await adminApi.restart();
        setRestarting(true);
        waitForRestart();
      },
    });
  };

  return (
    <>
      <button type="button" className={`btn small ${primary ? "primary" : "ghost"}`} onClick={restart}>
        <Power size={15} aria-hidden="true" /> Restart bot
      </button>
      {restarting && (
        <div className="modal-backdrop" aria-busy="true">
          <div className="modal admin-restarting">
            <img src="/yobot.png" alt="" className="boot-logo" />
            <p>Restarting YoBot… This page reloads when it's back.</p>
          </div>
        </div>
      )}
    </>
  );
}

/** Polls until the bot answers again (after it went away, or after a while), then reloads to the login. */
function waitForRestart() {
  const started = Date.now();
  let wentAway = false;
  const poll = async () => {
    try {
      await api.me();
    } catch (e) {
      const status = (e as { status?: number }).status;
      // 401: the bot is back (sessions don't survive a restart). Anything else: still down.
      if (status === 401 && (wentAway || Date.now() - started > 4000)) {
        location.reload();
        return;
      }
      if (status !== 401) wentAway = true;
    }
    if (Date.now() - started > 120_000) {
      location.reload();
      return;
    }
    window.setTimeout(poll, 2000);
  };
  window.setTimeout(poll, 2500);
}
