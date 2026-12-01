import { describe, expect, it } from "vitest";

import {
  buildTimeline,
  groupByDay,
  recallText,
  searchTimeline,
} from "./history";
import type { Episode, HistoryTurn } from "./types";

const episode = (over: Partial<Episode> = {}): Episode => ({
  id: "ep_1",
  title: "Plan the week",
  summary: "Master: Plan the week\nAria: Thursday is the anchor.",
  at: "2026-10-27T10:00:00Z",
  salience: 0.4,
  callback_eligible: false,
  turn_id: "turn_1",
  ...over,
});

const turn = (over: Partial<HistoryTurn> = {}): HistoryTurn => ({
  turn_id: "turn_1",
  user: "Plan the week",
  aria: "Thursday is the anchor.",
  at: "2026-10-27T10:00:00Z",
  ...over,
});

describe("history surfacing", () => {
  it("links an episode to its raw transcript by turn_id", () => {
    const entries = buildTimeline([episode()], [turn()]);
    expect(entries).toHaveLength(1);
    expect(entries[0].turn?.aria).toBe("Thursday is the anchor.");
  });

  it("leaves the turn empty when the window does not contain it", () => {
    const entries = buildTimeline([episode({ turn_id: "turn_missing" })], [turn()]);
    expect(entries[0].turn).toBeNull();
    expect(recallText(entries[0])).toBe("Plan the week");
  });

  it("recalls by summary or by transcript", () => {
    const entries = buildTimeline(
      [
        episode(),
        episode({
          id: "ep_2",
          title: "Fix bug",
          summary: "Master: Fix bug\nAria: The failing case passes.",
          turn_id: "turn_2",
        }),
      ],
      [
        turn(),
        turn({ turn_id: "turn_2", user: "Fix bug", aria: "The failing case passes." }),
      ],
    );
    expect(searchTimeline(entries, "thursday")).toHaveLength(1);
    expect(searchTimeline(entries, "failing case")).toHaveLength(1);
    expect(searchTimeline(entries, "  ")).toHaveLength(2);
    expect(searchTimeline(entries, "nothing")).toHaveLength(0);
  });

  it("groups by local day", () => {
    const entries = buildTimeline(
      [episode(), episode({ id: "ep_2", at: "2026-10-28T10:00:00Z" })],
      [],
    );
    const groups = groupByDay(entries);
    expect(groups).toHaveLength(2);
    expect(groups[0][0]).toMatch(/^2026-10-2[78]$/);
  });
});
