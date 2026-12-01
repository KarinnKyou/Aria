
import { useEffect, useState } from "react";

import type { AriaState, PersonaState } from "./types";

export const PERSONA_BY_STATE: Record<AriaState, PersonaState> = {
  idle: "idle",
  thinking: "thinking",
  speaking: "speaking",
};

export const PERSONA_STATES: readonly PersonaState[] = [
  "idle",
  "listening",
  "thinking",
  "speaking",
  "asleep",
];

export const SLEEP_AFTER_MS = 30 * 60 * 1000;

export function isAsleep(
  lastInteractionMs: number,
  nowMs: number,
  state: AriaState,
  timeoutMs: number = SLEEP_AFTER_MS,
): boolean {
  return state === "idle" && nowMs - lastInteractionMs >= timeoutMs;
}

export function personaStateFor(
  state: AriaState,
  asleep: boolean = false,
): PersonaState {
  if (asleep && state === "idle") {
    return "asleep";
  }
  return PERSONA_BY_STATE[state];
}

export function useIdleAsleep(
  state: AriaState,
  timeoutMs: number = SLEEP_AFTER_MS,
): boolean {
  const [lastInteraction, setLastInteraction] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const touch = () => {
      setLastInteraction(Date.now());
      setNow(Date.now());
    };
    const events: Array<keyof WindowEventMap> = [
      "pointerdown",
      "keydown",
      "wheel",
      "touchstart",
    ];
    for (const name of events) {
      window.addEventListener(name, touch, { passive: true });
    }
    const timer = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => {
      for (const name of events) {
        window.removeEventListener(name, touch);
      }
      window.clearInterval(timer);
    };
  }, []);

  return isAsleep(lastInteraction, now, state, timeoutMs);
}
