import { useState } from "react";
import { Music } from "lucide-react";
import type { Person } from "../types";

export function Avatar({ person, size = 24 }: { person: Pick<Person, "name" | "avatar">; size?: number }) {
  const [broken, setBroken] = useState(false);
  if (person.avatar && !broken) {
    return <img className="avatar" src={person.avatar} alt="" width={size} height={size}
                referrerPolicy="no-referrer" onError={() => setBroken(true)} />;
  }
  return (
    <span className="avatar placeholder" style={{ width: size, height: size, fontSize: size * 0.45 }} aria-hidden="true">
      {(person.name || "?").slice(0, 1).toUpperCase()}
    </span>
  );
}

/** A song's artwork, or a music-note tile when there is none (or it fails to load). */
export function Thumb({ src, className = "" }: { src: string | null; className?: string }) {
  const [broken, setBroken] = useState(false);
  if (src && !broken) {
    return <img className={`thumb ${className}`} src={src} alt="" loading="lazy"
                referrerPolicy="no-referrer" onError={() => setBroken(true)} />;
  }
  return <span className={`thumb thumb-empty ${className}`} aria-hidden="true"><Music size={18} /></span>;
}

/** A segmented control for a small set of choices. */
export function Toggle<T extends string | boolean>(props: {
  value: T;
  onChange: (value: T) => void;
  options: [T, string][];
  label: string;
  /** Options that can't be picked right now, with the reason shown on hover. */
  disabled?: Partial<Record<string, string>>;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={props.label}>
      {props.options.map(([value, text]) => {
        const reason = props.disabled?.[String(value)];
        return (
          <button key={String(value)} type="button" role="radio" aria-checked={props.value === value}
                  className={props.value === value ? "active" : ""} disabled={!!reason} title={reason}
                  onClick={() => props.onChange(value)}>
            {text}
          </button>
        );
      })}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div className="empty">
      <span className="empty-icon" aria-hidden="true">{icon}</span>
      <p className="empty-title">{title}</p>
      {children && <p className="muted">{children}</p>}
    </div>
  );
}
