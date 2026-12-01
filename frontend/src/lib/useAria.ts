
import { useCallback, useEffect, useReducer, useRef } from "react";

import {
  getHistory,
  getState,
  getTimeline,
  submitTurn,
} from "./api";
import { initialView, reducer } from "./events";
import type { BootLine, SpeechChunk } from "./types";

const EVENT_NAMES = [
  "aria.state",
  "aria.reset",
  "aria.error",
  "aria.degraded",
  "aria.notify",
  "boot.line",
  "boot.done",
  "turn.received",
  "turn.cancelled",
  "text.delta",
  "text.done",
  "speech.chunk",
  "speech.done",
  "task.accepted",
  "task.progress",
  "task.completed",
  "task.failed",
  "task.needs_input",
  "task.cancelled",
];

export interface AriaOptions {
  onSpeechChunk: (chunk: SpeechChunk) => void;
  hydrate?: boolean;
  onOpen?: () => void;
  onBootLine?: (line: BootLine) => void;
  onBootDone?: () => void;
  onTurnStart?: (turnId: string, source: "text" | "notice") => void;
  onTextDone?: (turnId: string, text: string) => void;
  onSpeechDone?: (turnId: string) => void;
}

export function useAria({
  onSpeechChunk,
  hydrate = true,
  onOpen,
  onBootLine,
  onBootDone,
  onTurnStart,
  onTextDone,
  onSpeechDone,
}: AriaOptions) {
  const [view, dispatch] = useReducer(reducer, initialView);
  const speechRef = useRef(onSpeechChunk);
  speechRef.current = onSpeechChunk;
  const openRef = useRef(onOpen);
  openRef.current = onOpen;
  const bootLineRef = useRef(onBootLine);
  bootLineRef.current = onBootLine;
  const bootDoneRef = useRef(onBootDone);
  bootDoneRef.current = onBootDone;
  const turnStartRef = useRef(onTurnStart);
  turnStartRef.current = onTurnStart;
  const textDoneRef = useRef(onTextDone);
  textDoneRef.current = onTextDone;
  const speechDoneRef = useRef(onSpeechDone);
  speechDoneRef.current = onSpeechDone;
  const counter = useRef(0);
  const previousState = useRef(view.snapshot.state);

  const loadHistory = useCallback(async () => {
    try {
      dispatch({ type: "history", turns: await getHistory(100) });
    } catch {
    }
  }, []);

  const loadTimeline = useCallback(async () => {
    try {
      dispatch({ type: "episodes", episodes: await getTimeline(100) });
    } catch {
    }
  }, []);

  useEffect(() => {
    const source = new EventSource("/events");
    let closed = false;

    source.onopen = () => {
      if (closed) {
        return;
      }
      dispatch({ type: "connection", value: "open" });
      void getState()
        .then((snapshot) => dispatch({ type: "snapshot", snapshot }))
        .catch(() => {});
      openRef.current?.();
    };

    source.onerror = () => {
      if (!closed) {
        dispatch({ type: "connection", value: "closed" });
      }
    };

    const handlers: Array<[string, (event: MessageEvent<string>) => void]> = [];
    for (const name of EVENT_NAMES) {
      const handler = (event: MessageEvent<string>) => {
        let data: unknown;
        try {
          data = JSON.parse(event.data);
        } catch {
          return;
        }
        if (name === "speech.chunk") {
          speechRef.current(data as SpeechChunk);
        }
        if (name === "boot.line") {
          bootLineRef.current?.(data as BootLine);
        }
        if (name === "boot.done") {
          bootDoneRef.current?.();
        }
        if (name === "turn.received") {
          const event = data as { turn_id: string; source: "text" | "notice" };
          turnStartRef.current?.(event.turn_id, event.source);
        }
        if (name === "text.done") {
          const event = data as { turn_id: string; text: string };
          textDoneRef.current?.(event.turn_id, event.text);
        }
        if (name === "speech.done") {
          const event = data as { turn_id: string };
          speechDoneRef.current?.(event.turn_id);
        }
        if (hydrate && name.startsWith("task.")) {
        }
        dispatch({ type: "event", name, data });
      };
      source.addEventListener(name, handler as EventListener);
      handlers.push([name, handler]);
    }

    if (hydrate) {
      void Promise.all([loadHistory(), loadTimeline()]);
    }

    return () => {
      closed = true;
      for (const [name, handler] of handlers) {
        source.removeEventListener(name, handler as EventListener);
      }
      source.close();
    };
  }, [hydrate, loadHistory, loadTimeline]);

  useEffect(() => {
    const current = view.snapshot.state;
    if (hydrate && current === "idle" && previousState.current !== "idle") {
      void loadHistory();
      void loadTimeline();
      }
    previousState.current = current;
  }, [hydrate, view.snapshot.state, loadHistory, loadTimeline]);

  const sendTurn = useCallback(async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) {
      return null;
    }
    counter.current += 1;
    const localId = `local:${counter.current}`;
    dispatch({ type: "user", id: localId, text: trimmed, at: new Date().toISOString() });
    try {
      const receipt = await submitTurn(trimmed);
      dispatch({ type: "bind-user", from: localId, to: `u:${receipt.turn_id}` });
      return receipt;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      dispatch({
        type: "event",
        name: "aria.error",
        data: {
          code: "client",
          message_for_aria: `That input could not be delivered. ${message}`,
          recoverable: true,
        },
      });
      return null;
    }
  }, []);

  const refresh = useCallback(async () => {
    await Promise.all([loadHistory(), loadTimeline()]);
  }, [loadHistory, loadTimeline]);

  return {
    view,
    dispatch,
    sendTurn,
    refresh,
    loadTimeline,
  };
}
