
import type { AriaState } from "./types";

export type L3Condition = AriaState | "needs_input" | "error" | "degraded";

export const L3_SEQUENCES: Record<L3Condition, Array<Record<string, unknown>>> = {
  idle: [],
  thinking: [{ action: "user_input", text: "probe" }],
  speaking: [
    { action: "user_input", text: "probe" },
    { action: "text_done" },
  ],
  needs_input: [
    { action: "user_input", text: "probe" },
    { action: "emit_needs_input" },
  ],
  error: [{ action: "raise_error" }],
  degraded: [{ action: "emit_degraded" }],
};

export const L3_ORDER: L3Condition[] = [
  "idle",
  "thinking",
  "speaking",
  "needs_input",
  "error",
  "degraded",
];

export interface FrameSummary {
  samples: number;
  p50: number;
  p95: number;
  p99: number;
  max: number;
  over50ms: number;
  renderer: string | null;
}

const round2 = (value: number): number => Number(value.toFixed(2));

export function summarizeFrames(deltas: number[], renderer: string | null): FrameSummary {
  const sorted = [...deltas].sort((a, b) => a - b);
  const at = (p: number) =>
    sorted.length === 0
      ? 0
      : round2(sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))]);
  return {
    samples: sorted.length,
    p50: at(0.5),
    p95: at(0.95),
    p99: at(0.99),
    max: sorted.length === 0 ? 0 : round2(sorted[sorted.length - 1]),
    over50ms: sorted.filter((value) => value > 50).length,
    renderer,
  };
}

export async function driveState(condition: L3Condition): Promise<void> {
  await fetch("/probe/reset", { method: "POST" });
  for (const step of L3_SEQUENCES[condition]) {
    await fetch("/probe/event", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(step),
    });
  }
}
