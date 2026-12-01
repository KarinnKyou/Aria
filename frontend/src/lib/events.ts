/**
 * 事件流的纯 reducer。呈现只由 aria.state 与事件驱动，任何地方都不从
 * 音频、计时器或本地动作推导业务状态。
 */

import type {
  AriaErrorEvent,
  ChatItem,
  Connection,
  Episode,
  HistoryTurn,
  StateSnapshot,
} from "./types";

export interface StreamError {
  code: string;
  message: string;
  recoverable: boolean;
}

export interface AriaView {
  snapshot: StateSnapshot;
  connection: Connection;
  items: ChatItem[];
  episodes: Episode[];
  historyTurns: HistoryTurn[];
  streamError: StreamError | null;
  muted: boolean;
  awaitingTaskId: string | null;
  degraded: { capability: string; since: string } | null;
}

export const initialView: AriaView = {
  snapshot: { state: "idle", since: "", reason: "boot" },
  connection: "connecting",
  items: [],
  episodes: [],
  historyTurns: [],
  streamError: null,
  muted: false,
  awaitingTaskId: null,
  degraded: null,
};

export type Action =
  | { type: "connection"; value: Connection }
  | { type: "snapshot"; snapshot: StateSnapshot }
  | { type: "event"; name: string; data: unknown }
  | { type: "user"; id: string; text: string; at?: string }
  | { type: "bind-user"; from: string; to: string }
  | { type: "history"; turns: HistoryTurn[] }
  | { type: "episodes"; episodes: Episode[] }
  | { type: "muted"; value: boolean }
  | { type: "dismiss-error" };

function patch(
  items: ChatItem[],
  id: string,
  change: (item: ChatItem) => ChatItem,
): ChatItem[] {
  let found = false;
  const next = items.map((item) => {
    if (item.id !== id) {
      return item;
    }
    found = true;
    return change(item);
  });
  return found ? next : items;
}

function append(items: ChatItem[], item: ChatItem): ChatItem[] {
  if (items.some((existing) => existing.id === item.id)) {
    return patch(items, item.id, (existing) => ({ ...existing, ...item }));
  }
  return [...items, item];
}

function upsertAssistant(
  state: AriaView,
  turnId: string,
  source: "text" | "notice",
): AriaView {
  if (state.items.some((item) => item.id === turnId)) {
    return state;
  }
  return {
    ...state,
    items: append(state.items, {
      id: turnId,
      role: "aria",
      text: "",
      status: "streaming",
      source,
    }),
  };
}

function systemLine(
  state: AriaView,
  id: string,
  text: string,
  tone?: ChatItem["tone"],
): AriaView {
  if (state.items.some((item) => item.id === id)) {
    return state;
  }
  return {
    ...state,
    items: append(state.items, {
      id,
      role: "system",
      text,
      status: "done",
      source: "task",
      tone,
    }),
  };
}

function applyEvent(state: AriaView, name: string, data: unknown): AriaView {
  switch (name) {
    case "aria.state": {
      const snapshot = data as StateSnapshot;
      return { ...state, snapshot };
    }
    case "turn.received": {
      const event = data as { turn_id: string; source: "text" | "notice" };
      return upsertAssistant(state, event.turn_id, event.source);
    }
    case "text.delta": {
      const event = data as { turn_id: string; delta: string };
      const seeded = upsertAssistant(state, event.turn_id, "text");
      return {
        ...seeded,
        items: patch(seeded.items, event.turn_id, (item) => ({
          ...item,
          text: item.text + event.delta,
          status: "streaming",
        })),
      };
    }
    case "text.done": {
      const event = data as { turn_id: string; text: string };
      const seeded = upsertAssistant(state, event.turn_id, "text");
      return {
        ...seeded,
        items: patch(seeded.items, event.turn_id, (item) => ({
          ...item,
          text: event.text,
          status: "done",
        })),
      };
    }
    case "turn.cancelled": {
      const event = data as { turn_id: string };
      return {
        ...state,
        items: patch(state.items, event.turn_id, (item) => ({
          ...item,
          status: "cancelled",
        })),
      };
    }
    case "task.needs_input": {
      const event = data as { task_id: string };
      return { ...state, awaitingTaskId: event.task_id };
    }
    case "task.completed": {
      const event = data as { task_id: string };
      return {
        ...state,
        awaitingTaskId:
          state.awaitingTaskId === event.task_id ? null : state.awaitingTaskId,
      };
    }
    case "task.failed": {
      const event = data as { task_id: string; code?: string };
      const seeded = systemLine(
        state,
        `task:${event.task_id}`,
        `Task ${event.task_id} failed: ${event.code ?? "unknown"}.`,
        "error",
      );
      return {
        ...seeded,
        awaitingTaskId:
          seeded.awaitingTaskId === event.task_id ? null : seeded.awaitingTaskId,
      };
    }
    case "task.cancelled": {
      const event = data as { task_id: string };
      const seeded = systemLine(
        state,
        `task:${event.task_id}`,
        `Task ${event.task_id} was cancelled.`,
        "muted",
      );
      return {
        ...seeded,
        awaitingTaskId:
          seeded.awaitingTaskId === event.task_id ? null : seeded.awaitingTaskId,
      };
    }
    case "aria.error": {
      const event = data as AriaErrorEvent;
      const seeded = systemLine(
        state,
        `error:${event.code}`,
        event.message_for_aria,
        "error",
      );
      return {
        ...seeded,
        streamError: {
          code: event.code,
          message: event.message_for_aria,
          recoverable: Boolean(event.recoverable),
        },
        awaitingTaskId:
          event.code === "clarification_timeout" ? null : seeded.awaitingTaskId,
      };
    }
    case "aria.degraded": {
      const event = data as { capability: string; since: string };
      return {
        ...systemLine(
          state,
          `degraded:${event.capability}`,
          `Capability degraded: ${event.capability}.`,
          "muted",
        ),
        degraded: { capability: event.capability, since: event.since },
      };
    }
    case "aria.reset": {
      return {
        ...state,
        streamError: null,
        awaitingTaskId: null,
        degraded: null,
      };
    }
    default:
      return state;
  }
}

export function reducer(state: AriaView, action: Action): AriaView {
  switch (action.type) {
    case "connection":
      return { ...state, connection: action.value };
    case "snapshot":
      return { ...state, snapshot: action.snapshot };
    case "event":
      return applyEvent(state, action.name, action.data);
    case "user":
      return {
        ...state,
        awaitingTaskId: null,
        items: append(state.items, {
          id: action.id,
          role: "master",
          text: action.text,
          status: "done",
          source: "local",
          at: action.at,
        }),
      };
    case "bind-user": {
      if (action.from === action.to || !state.items.some((item) => item.id === action.from)) {
        return state;
      }
      const source = state.items.find((item) => item.id === action.from);
      if (!source) {
        return state;
      }
      const without = state.items.filter((item) => item.id !== action.from);
      const existing = without.find((item) => item.id === action.to);
      const next = existing
        ? without.map((item) =>
            item.id === action.to ? { ...item, text: item.text || source.text } : item,
          )
        : append(without, { ...source, id: action.to });
      return { ...state, items: next };
    }
    case "history": {
      let items = state.items;
      for (const turn of action.turns) {
        const userId = `u:${turn.turn_id}`;
        if (turn.user) {
          items = append(items, {
            id: userId,
            role: "master",
            text: turn.user,
            status: "done",
            source: "history",
            at: turn.at,
          });
        }
        if (turn.aria) {
          items = items.some((item) => item.id === turn.turn_id)
            ? patch(items, turn.turn_id, (item) => ({
                ...item,
                text: turn.aria,
                status: "done",
                at: turn.at,
              }))
            : append(items, {
                id: turn.turn_id,
                role: "aria",
                text: turn.aria,
                status: "done",
                source: "history",
                at: turn.at,
              });
        }
      }
      return { ...state, items, historyTurns: action.turns };
    }
    case "episodes":
      return { ...state, episodes: action.episodes };
    case "muted":
      return { ...state, muted: action.value };
    case "dismiss-error":
      return { ...state, streamError: null };
    default:
      return state;
  }
}
