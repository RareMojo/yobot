import { ListMusic } from "lucide-react";
import type { Action, PlayerState } from "../types";
import { SPEED_NAMES, youtubeThumb } from "../format";
import { Avatar, Empty, Thumb } from "./common";

interface Props {
  state: PlayerState;
  act: (action: Action, body?: object) => Promise<boolean>;
}

export function QueueList({ state, act }: Props) {
  const queue = state.queue;
  return (
    <section className="panel queue">
      <div className="panel-head">
        <h2>Up next {queue.length > 0 && <span className="count">{queue.length}</span>}</h2>
        {queue.length > 0 && (
          <button type="button" className="btn ghost small" disabled={!state.can_control} onClick={() => act("clear")}>
            Clear
          </button>
        )}
      </div>
      {queue.length === 0 ? (
        <Empty icon={<ListMusic size={22} />} title="The queue is empty">Songs you add while one is playing line up here.</Empty>
      ) : (
        <ol className="rows">
          {queue.map((item, i) => (
            <li key={i} className="row">
              <span className="row-index">{i + 1}</span>
              <Thumb src={item.is_url ? youtubeThumb(item.query) : null} />
              <div className="row-main">
                {item.is_url ? (
                  <a className="row-title" href={item.query} target="_blank" rel="noreferrer noopener">{item.title ?? item.query}</a>
                ) : (
                  <span className="row-title">{item.query}</span>
                )}
                <span className="row-meta">
                  <Avatar person={{ name: item.requester ?? "?", avatar: item.requester_avatar }} size={16} />
                  {item.requester}
                  {item.speed !== 1 && <span className="chip small accent">{SPEED_NAMES[item.speed]} {item.speed}×</span>}
                </span>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
