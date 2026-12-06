import type { Person } from "../types";

export function Avatar({ person, size = 24 }: { person: Person; size?: number }) {
  if (person.avatar) {
    return <img className="avatar" src={person.avatar} alt="" width={size} height={size} referrerPolicy="no-referrer" />;
  }
  return (
    <span className="avatar placeholder" style={{ width: size, height: size, fontSize: size * 0.5 }} aria-hidden="true">
      {person.name.slice(0, 1).toUpperCase()}
    </span>
  );
}

/** A segmented control for a small set of choices. */
export function Toggle<T extends string | boolean>(props: {
  value: T;
  onChange: (value: T) => void;
  options: [T, string][];
  label: string;
}) {
  return (
    <div className="segmented small" role="radiogroup" aria-label={props.label}>
      {props.options.map(([value, text]) => (
        <button key={String(value)} type="button" role="radio" aria-checked={props.value === value}
                className={props.value === value ? "active" : ""} onClick={() => props.onChange(value)}>
          {text}
        </button>
      ))}
    </div>
  );
}
