import { useCallback, useEffect, useState } from "react";
import { CircleCheck, X } from "lucide-react";
import { Toggle } from "../common";
import { Confirm, type ConfirmSpec } from "./common";
import { StatsAdmin } from "./StatsAdmin";
import { HistoryAdmin } from "./HistoryAdmin";
import { BackupsAdmin } from "./BackupsAdmin";
import { SettingsAdmin } from "./SettingsAdmin";
import { PermissionsAdmin } from "./PermissionsAdmin";
import { AuditAdmin } from "./AuditAdmin";
import { ConsoleAdmin } from "./ConsoleAdmin";
import { RestartButton } from "./RestartButton";

const SECTIONS = [["stats", "Stats"], ["history", "History"], ["backups", "Backups"], ["settings", "Settings"], ["permissions", "Permissions"],
  ["audit", "Audit log"], ["console", "Server console"]] as const;
const OWNER_SECTIONS: readonly string[] = ["settings", "audit", "console"];
type Section = (typeof SECTIONS)[number][0];
const SECTION_KEY = "yobot.adminSection";

/** What every admin section gets: ask for a confirmation, show a success note. */
export interface AdminTools {
  confirm: (spec: ConfirmSpec) => void;
  done: (message: string) => void;
}

/** The admin page (owner and admins). Stats and History act on the server picked in the top bar. */
export function AdminView({ guildId, guildName, isOwner }: { guildId: string | null; guildName: string; isOwner: boolean }) {
  const sections = SECTIONS.filter(([id]) => isOwner || !OWNER_SECTIONS.includes(id));
  const [section, setSectionState] = useState<Section>(() => {
    const saved = sessionStorage.getItem(SECTION_KEY);
    return sections.some(([id]) => id === saved) ? (saved as Section) : "stats";
  });
  const setSection = (s: Section) => {
    sessionStorage.setItem(SECTION_KEY, s);
    setSectionState(s);
  };
  const [spec, setSpec] = useState<ConfirmSpec | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    if (!note) return;
    const id = window.setTimeout(() => setNote(null), 6000);
    return () => window.clearTimeout(id);
  }, [note]);
  const close = useCallback(() => setSpec(null), []);
  const tools: AdminTools = { confirm: setSpec, done: setNote };

  const needsGuild = section === "stats" || section === "history";
  return (
    <div className="admin">
      <div className="admin-head">
        <h1>Admin</h1>
        <Toggle value={section} onChange={setSection} label="Admin section" options={sections.map(([id, l]) => [id, l])} />
        {needsGuild && guildId && <span className="muted admin-scope">for {guildName}</span>}
        <div className="spacer" />
        <RestartButton tools={tools} />
      </div>
      {note && (
        <div className="admin-note" role="status">
          <CircleCheck size={18} aria-hidden="true" /> <span>{note}</span>
          <button type="button" className="icon-btn small" aria-label="Dismiss" onClick={() => setNote(null)}><X /></button>
        </div>
      )}
      {needsGuild && !guildId ? (
        <div className="panel"><p className="muted">YoBot isn't in any server you're in.</p></div>
      ) : section === "stats" ? (
        <StatsAdmin key={guildId} guildId={guildId!} tools={tools} />
      ) : section === "history" ? (
        <HistoryAdmin key={guildId} guildId={guildId!} tools={tools} />
      ) : section === "backups" ? (
        <BackupsAdmin tools={tools} isOwner={isOwner} />
      ) : section === "settings" ? (
        <SettingsAdmin tools={tools} />
      ) : section === "permissions" ? (
        <PermissionsAdmin tools={tools} />
      ) : section === "audit" ? (
        <AuditAdmin />
      ) : (
        <ConsoleAdmin />
      )}
      {spec && <Confirm spec={spec} onClose={close} />}
    </div>
  );
}
