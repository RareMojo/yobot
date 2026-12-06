export function formatTime(seconds: number | null | undefined): string {
  if (seconds == null || !isFinite(seconds)) return "--:--";
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

export const SPEED_NAMES: Record<number, string> = { 0.75: "Slow", 1: "Normal", 1.25: "Fast" };

export function speedLabel(speed: number): string {
  return `${SPEED_NAMES[speed] ?? speed} ${speed}×`;
}
