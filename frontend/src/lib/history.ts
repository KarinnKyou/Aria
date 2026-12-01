
import type { Episode, HistoryTurn } from "./types";

export interface TimelineEntry {
  episode: Episode;
  turn: HistoryTurn | null;
}

export function buildTimeline(
  episodes: Episode[],
  turns: HistoryTurn[],
): TimelineEntry[] {
  const byTurn = new Map(turns.map((turn) => [turn.turn_id, turn]));
  return episodes.map((episode) => ({
    episode,
    turn: episode.turn_id ? byTurn.get(episode.turn_id) ?? null : null,
  }));
}

function haystack(entry: TimelineEntry): string {
  return [
    entry.episode.title,
    entry.episode.summary,
    entry.turn?.user ?? "",
    entry.turn?.aria ?? "",
  ]
    .join("\n")
    .toLowerCase();
}

export function searchTimeline(
  entries: TimelineEntry[],
  query: string,
): TimelineEntry[] {
  const needle = query.trim().toLowerCase();
  if (!needle) {
    return entries;
  }
  return entries.filter((entry) => haystack(entry).includes(needle));
}

export function recallText(entry: TimelineEntry): string {
  return (entry.turn?.user || entry.episode.title || "").trim();
}

export function dayKey(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) {
    return at.slice(0, 10);
  }
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function groupByDay(entries: TimelineEntry[]): Array<[string, TimelineEntry[]]> {
  const groups = new Map<string, TimelineEntry[]>();
  for (const entry of entries) {
    const key = dayKey(entry.episode.at);
    const bucket = groups.get(key);
    if (bucket) {
      bucket.push(entry);
    } else {
      groups.set(key, [entry]);
    }
  }
  return [...groups.entries()];
}

export function formatWhen(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) {
    return at;
  }
  return date.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
