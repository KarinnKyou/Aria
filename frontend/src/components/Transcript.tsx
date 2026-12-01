
import { useEffect, useRef } from "react";

import type { ChatItem } from "../lib/types";

export function Transcript({ items }: { items: ChatItem[] }) {
  const log = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const lastLength = useRef(0);

  useEffect(() => {
    const node = log.current;
    if (!node) {
      return;
    }
    const grew = items.length > lastLength.current;
    lastLength.current = items.length;
    if (pinned.current || grew) {
      node.scrollTop = node.scrollHeight;
    }
  }, [items]);

  return (
    <div
      className="transcript"
      ref={log}
      data-testid="transcript"
      aria-live="polite"
      aria-label="Conversation"
      onScroll={(event) => {
        const node = event.currentTarget;
        pinned.current = node.scrollHeight - node.scrollTop - node.clientHeight < 120;
      }}
    >
      {items.length === 0 && (
        <p className="transcript-empty">
          The console is live. Nothing has been said yet.
        </p>
      )}
      {items.map((item) => (
        <article
          key={item.id}
          className={`utterance role-${item.role} status-${item.status} tone-${item.tone ?? "none"}`}
          data-testid="utterance"
          data-role={item.role}
          data-status={item.status}
        >
          <span className="who">{item.role}</span>
          <p className="utterance-text">
            {item.text}
            {item.status === "streaming" && <span className="caret" aria-hidden="true" />}
          </p>
          {item.status === "cancelled" && <span className="badge muted">interrupted</span>}
        </article>
      ))}
    </div>
  );
}
