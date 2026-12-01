import { describe, expect, it } from "vitest";

import { PERSONA_BY_STATE, isAsleep, personaStateFor } from "./halo";
import type { AriaState } from "./types";

const STATES: AriaState[] = ["idle", "thinking", "speaking"];

describe("Halo mapping", () => {
  it("maps the three semantic states to Persona states", () => {
    expect(STATES.map((state) => PERSONA_BY_STATE[state])).toEqual([
      "idle",
      "thinking",
      "speaking",
    ]);
  });

  it("never emits listening in v1", () => {
    for (const state of STATES) {
      expect(personaStateFor(state)).not.toBe("listening");
    }
  });

  it("sleeps only after the timeout and only in idle", () => {
    const now = 10_000_000;
    expect(isAsleep(now - 1000, now, "idle", 60_000)).toBe(false);
    expect(isAsleep(now - 60_000, now, "idle", 60_000)).toBe(true);
    expect(isAsleep(now - 60_000, now, "thinking", 60_000)).toBe(false);
    expect(personaStateFor("idle", true)).toBe("asleep");
    expect(personaStateFor("thinking", true)).toBe("thinking");
  });
});
