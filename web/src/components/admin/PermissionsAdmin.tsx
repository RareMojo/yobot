import { useState } from "react";
import { Crown, KeyRound, UserPlus } from "lucide-react";
import { adminApi } from "../../api";
import type { AdminUser } from "../../types";
import { Avatar } from "../common";
import type { AdminTools } from "./AdminView";
import { useLoad } from "./common";

const label = (u: AdminUser) => u.name ?? "Unknown account";

/** Who may use the admin page. Everyone with access sees the list; only the owner changes it. */
export function PermissionsAdmin({ tools }: { tools: AdminTools }) {
  const perms = useLoad(() => adminApi.permissions(), []);
  const [id, setId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canEdit = !!perms.data?.can_edit;
  const valid = /^\d{15,21}$/.test(id.trim());

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await adminApi.addAdmin(id.trim());
      setId("");
      perms.reload();
      tools.done(`${r.admin.name ?? r.admin.id} is now an admin.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't add that admin.");
    } finally {
      setBusy(false);
    }
  };

  const remove = (u: AdminUser) => tools.confirm({
    title: `Remove ${label(u)} as an admin?`,
    danger: true,
    body: <p>They lose the Admin tab straight away. You can add them again later.</p>,
    confirmLabel: "Remove",
    onConfirm: async () => {
      await adminApi.removeAdmin(u.id);
      perms.reload();
      tools.done(`${label(u)} is no longer an admin.`);
    },
  });

  const row = (u: AdminUser, owner: boolean) => (
    <li key={u.id}>
      <Avatar person={{ name: label(u), avatar: u.avatar }} size={30} />
      <div className="admin-list-main">
        <span>{label(u)}</span>
        <span className="muted admin-play-meta mono">{u.id}</span>
      </div>
      {owner ? <span className="chip small accent"><Crown size={11} aria-hidden="true" /> Owner</span>
        : canEdit && <button type="button" className="btn ghost small" onClick={() => remove(u)}>Remove</button>}
    </li>
  );

  return (
    <div className="admin-stack">
      <section className="panel">
        <div className="panel-head"><h2><KeyRound size={18} aria-hidden="true" /> Who can use this page</h2></div>
        <p className="muted admin-lead">
          Admins get everything on this page except this list: only the owner can add or remove admins.
          The list is <code className="mono">admin_ids</code> in configs/config.json, so it can be changed there too.
        </p>
        {perms.error && <p className="error">{perms.error}</p>}
        {perms.loading && !perms.data ? <p className="muted">Loading…</p> : perms.data && (
          <>
            <ul className="admin-list">
              {row(perms.data.owner, true)}
              {perms.data.admins.map((u) => row(u, false))}
            </ul>
            {!perms.data.admins.length && <p className="muted">No admins yet.</p>}
          </>
        )}
      </section>

      {canEdit && (
        <section className="panel">
          <div className="panel-head"><h2><UserPlus size={18} aria-hidden="true" /> Add an admin</h2></div>
          <p className="muted admin-lead">
            Their Discord user ID: in Discord, turn on Developer Mode (Settings → Advanced), then right-click them → Copy User ID.
          </p>
          <form className="admin-form" onSubmit={add}>
            <label className="field grow"><span className="field-label">Discord user ID</span>
              <input className="input mono" value={id} inputMode="numeric" placeholder="A long number"
                     maxLength={21} spellCheck={false} onChange={(e) => { setError(null); setId(e.target.value); }} />
            </label>
            <button type="submit" className="btn primary small" disabled={!valid || busy}>{busy ? "Adding…" : "Add admin"}</button>
          </form>
          {error && <p className="error">{error}</p>}
        </section>
      )}
    </div>
  );
}
