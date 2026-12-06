import { useEffect, useRef, useState } from "react";
import type { PlayerState } from "./types";

export type Connection = "connecting" | "open" | "closed";

export interface LiveState {
  state: PlayerState | null;
  /** performance.now() when `state` arrived, to interpolate the song position. */
  receivedAt: number;
  connection: Connection;
}

/** Subscribes to a server's player over a WebSocket, reconnecting with backoff. */
export function useGuildState(guildId: string | null, onUnauthorized: () => void): LiveState {
  const [live, setLive] = useState<LiveState>({ state: null, receivedAt: 0, connection: "connecting" });
  const unauthorized = useRef(onUnauthorized);
  unauthorized.current = onUnauthorized;

  useEffect(() => {
    if (!guildId) return;
    let ws: WebSocket | null = null;
    let retry = 0;
    let timer: number | undefined;
    let stopped = false;
    setLive({ state: null, receivedAt: 0, connection: "connecting" });

    const connect = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${scheme}://${location.host}/api/guilds/${guildId}/ws`);
      ws.onopen = () => {
        retry = 0;
        setLive((prev) => ({ ...prev, connection: "open" }));
      };
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.type === "state") {
          setLive({ state: msg.state, receivedAt: performance.now(), connection: "open" });
        }
      };
      ws.onclose = async () => {
        if (stopped) return;
        setLive((prev) => ({ ...prev, connection: "closed" }));
        // A refused upgrade looks like a plain close; check whether the session ended.
        const me = await fetch("/api/me", { credentials: "same-origin" }).catch(() => null);
        if (me?.status === 401) {
          unauthorized.current();
          return;
        }
        const delay = Math.min(1000 * 2 ** retry, 15000);
        retry += 1;
        timer = window.setTimeout(connect, delay);
      };
    };

    connect();
    const onVisible = () => {
      if (document.visibilityState === "visible" && ws?.readyState === WebSocket.OPEN) ws.send("refresh");
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      ws?.close();
    };
  }, [guildId]);

  return live;
}
