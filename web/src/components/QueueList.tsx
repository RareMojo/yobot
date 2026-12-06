import type { Action, PlayerState } from "../types";
import { speedLabel } from "../format";

interface Props {
  state: PlayerState;
  act: (action: Action, body?: object) => Promise<boolean>;
}

export function QueueList({ state, act }: Props) {
  const queue = state.queue;
  return (
    <section className="card queue">
      <div className="queue-head">
        <h3>Up next <span className="muted">({queue.length})</span></h3>
        {queue.length > 0 && (
          <button type="button" className="link" disabled={!state.can_control} onClick={() => act("clear")}>
            Clear
          </button>
        )}
      </div>
      {queue.length === 0 ? (
        <p className="muted">The queue is empty.</p>
      ) : (
        <ol>
          {queue.map((item, i) => (
            <li key={i}>
              <span className="q-title">
                {item.is_url ? (
                  <a href={item.query} target="_blank" rel="noreferrer noopener">{item.query}</a>
                ) : (
                  item.query
                )}
              </span>
              <span className="muted q-meta">
                {item.speed !== 1 && <span className="badge">{speedLabel(item.speed)}</span>}
                {item.requester}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
