
import { useEffect, useMemo, useRef, useState } from "react";

import {
  buildTimeline,
  formatWhen,
  groupByDay,
  recallText,
  searchTimeline,
} from "../lib/history";
import type { Episode, HistoryTurn } from "../lib/types";

export interface HistoryDrawerProps {
  open: boolean;
  episodes: Episode[];
  turns: HistoryTurn[];
  query: string;
  onQuery: (value: string) => void;
  onClose: () => void;
  onRecall: (text: string) => void;
  onRefresh: () => void;
}

export function HistoryDrawer({
  open,
  episodes,
  turns,
  query,
  onQuery,
  onClose,
  onRecall,
  onRefresh,
}: HistoryDrawerProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const search = useRef<HTMLInputElement>(null);

  const entries = useMemo(
    () => searchTimeline(buildTimeline(episodes, turns), query),
    [episodes, turns, query],
  );
  const groups = useMemo(() => groupByDay(entries), [entries]);

  useEffect(() => {
    if (open) {
      window.setTimeout(() => search.current?.focus(), 40);
    }
  }, [open]);

  const toggle = (id: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  return (
    <aside
      className={`history ${open ? "is-open" : ""}`}
      data-testid="history-drawer"
      data-open={open}
      aria-hidden={!open}
      aria-label="History"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        }
      }}
    >
      <header className="history-head">
        <div>
          <p className="eyebrow">history</p>
          <h2>What has surfaced</h2>
        </div>
        <button type="button" className="ghost" onClick={onClose} data-testid="history-close">
          collapse
        </button>
      </header>

      <div className="history-tools">
        <input
          ref={search}
          type="search"
          value={query}
          placeholder="Recall a word, a task, a day."
          aria-label="Recall history"
          data-testid="history-search"
          onChange={(event) => onQuery(event.target.value)}
        />
        <button type="button" className="ghost" onClick={onRefresh}>
          refresh
        </button>
        <button
          type="button"
          className="ghost"
          onClick={() => setExpanded(new Set())}
          disabled={expanded.size === 0}
        >
          collapse all
        </button>
      </div>

      <div className="history-list" data-testid="history-list">
        {entries.length === 0 && (
          <p className="history-empty">
            {query.trim() ? "Nothing in this window matches." : "No episodes yet."}
          </p>
        )}
        {groups.map(([day, group]) => (
          <section className="history-day" key={day}>
            <h3>{day}</h3>
            {group.map(({ episode, turn }) => {
              const isOpen = expanded.has(episode.id);
              return (
                <article
                  className={`history-item ${isOpen ? "is-open" : ""}`}
                  key={episode.id}
                  data-testid="history-item"
                >
                  <button
                    type="button"
                    className="history-title"
                    aria-expanded={isOpen}
                    onClick={() => toggle(episode.id)}
                  >
                    <span>{episode.title || "(untitled)"}</span>
                    <span className="history-when">{formatWhen(episode.at)}</span>
                  </button>
                  {isOpen && (
                    <div className="history-body">
                      <p className="history-summary">{episode.summary}</p>
                      {turn ? (
                        <div className="history-transcript">
                          <p>
                            <span className="who master">master</span>
                            {turn.user}
                          </p>
                          <p>
                            <span className="who aria">aria</span>
                            {turn.aria}
                          </p>
                        </div>
                      ) : (
                        <p className="history-empty">Transcript is outside the loaded window.</p>
                      )}
                      <button
                        type="button"
                        className="ghost recall"
                        onClick={() => onRecall(recallText({ episode, turn }))}
                      >
                        recall
                      </button>
                    </div>
                  )}
                </article>
              );
            })}
          </section>
        ))}
      </div>

      <footer className="history-foot">
        <span>{entries.length} episodes in window</span>
        <span>Rolled up from episodes; raw transcript is one click away.</span>
      </footer>
    </aside>
  );
}
