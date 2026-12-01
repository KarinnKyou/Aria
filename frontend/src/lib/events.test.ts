import { describe, expect, it } from "vitest";

import { initialView, reducer, type AriaView } from "./events";

const run = (actions: Parameters<typeof reducer>[1][]): AriaView =>
  actions.reduce(reducer, initialView);

const ev = (name: string, data: unknown): Parameters<typeof reducer>[1] => ({
  type: "event",
  name,
  data,
});

describe("event reducer", () => {
  it("takes the authoritative state from aria.state", () => {
    const view = run([
      ev("aria.state", { state: "thinking", since: "2026-10-29T08:40:00Z", reason: "thinking" }),
    ]);
    expect(view.snapshot.state).toBe("thinking");
  });

  it("streams one assistant turn and finalizes it on text.done", () => {
    const view = run([
      ev("turn.received", { turn_id: "turn_1", source: "text" }),
      ev("text.delta", { turn_id: "turn_1", seq: 1, delta: "Hello" }),
      ev("text.delta", { turn_id: "turn_1", seq: 2, delta: " Master" }),
      ev("text.done", { turn_id: "turn_1", text: "Hello Master" }),
    ]);
    expect(view.items).toHaveLength(1);
    expect(view.items[0]).toMatchObject({
      id: "turn_1",
      role: "aria",
      text: "Hello Master",
      status: "done",
    });
  });

  it("keeps partial text when a turn is cancelled", () => {
    const view = run([
      ev("text.delta", { turn_id: "turn_1", delta: "half" }),
      ev("turn.cancelled", { turn_id: "turn_1" }),
    ]);
    expect(view.items[0].text).toBe("half");
    expect(view.items[0].status).toBe("cancelled");
  });

  it("does not invent a user line for a notice", () => {
    const view = run([ev("turn.received", { turn_id: "turn_9", source: "notice" })]);
    expect(view.items).toHaveLength(1);
    expect(view.items[0].role).toBe("aria");
    expect(view.items[0].source).toBe("notice");
  });

  it("surfaces an error as an overlay without changing state", () => {
    const view = run([
      ev("aria.state", { state: "idle", since: "", reason: "boot" }),
      ev("aria.error", {
        code: "turn_failed",
        message_for_aria: "That turn failed.",
        recoverable: true,
      }),
    ]);
    expect(view.streamError?.code).toBe("turn_failed");
    expect(view.snapshot.state).toBe("idle");
    expect(view.items.at(-1)?.tone).toBe("error");
  });

  it("tracks the task that is waiting for an answer", () => {
    const waiting = run([
      ev("task.needs_input", { task_id: "tsk_1", question_for_aria: "Which city?" }),
    ]);
    expect(waiting.awaitingTaskId).toBe("tsk_1");

    const answered = reducer(waiting, { type: "user", id: "local:1", text: "Shanghai" });
    expect(answered.awaitingTaskId).toBeNull();

    const completed = reducer(waiting, ev("task.completed", { task_id: "tsk_1" }));
    expect(completed.awaitingTaskId).toBeNull();
  });

  it("keeps degraded as an overlay", () => {
    const view = run([
      ev("aria.degraded", { capability: "llm", since: "2026-10-29T08:40:00Z" }),
    ]);
    expect(view.degraded?.capability).toBe("llm");
    expect(view.snapshot.state).toBe("idle");
  });

  it("clears overlays on the probe reset event", () => {
    const view = run([
      ev("aria.error", { code: "x", message_for_aria: "x", recoverable: true }),
      ev("task.needs_input", { task_id: "tsk_1" }),
      ev("aria.degraded", { capability: "llm", since: "" }),
      ev("aria.reset", {}),
    ]);
    expect(view.streamError).toBeNull();
    expect(view.awaitingTaskId).toBeNull();
    expect(view.degraded).toBeNull();
  });

  it("writes one system line per failed task", () => {
    const view = run([
      ev("task.failed", { task_id: "tsk_1", code: "executor_unreachable" }),
      ev("task.failed", { task_id: "tsk_1", code: "executor_unreachable" }),
    ]);
    expect(view.items.filter((item) => item.id === "task:tsk_1")).toHaveLength(1);
    expect(view.items[0].text).toContain("executor_unreachable");
  });

  it("merges history by turn id without duplicating the aria line", () => {
    const view = run([
      ev("text.delta", { turn_id: "turn_1", delta: "Hi" }),
      { type: "history", turns: [
        { turn_id: "turn_1", user: "Hello", aria: "Hi Master", at: "2026-10-29T08:00:00Z" },
      ] },
    ]);
    expect(view.items.filter((item) => item.id === "turn_1")).toHaveLength(1);
    expect(view.items.find((item) => item.id === "turn_1")?.text).toBe("Hi Master");
    expect(view.items.find((item) => item.id === "u:turn_1")?.text).toBe("Hello");
  });

  it("rebinds the optimistic user line to the server turn id", () => {
    const view = run([
      { type: "user", id: "local:1", text: "Hello" },
      { type: "bind-user", from: "local:1", to: "u:turn_7" },
    ]);
    expect(view.items).toHaveLength(1);
    expect(view.items[0]).toMatchObject({ id: "u:turn_7", role: "master", text: "Hello" });
  });

  it("does not touch the authoritative state when the connection drops", () => {
    const view = run([
      ev("aria.state", { state: "speaking", since: "", reason: "text done" }),
      { type: "connection", value: "closed" },
    ]);
    expect(view.snapshot.state).toBe("speaking");
    expect(view.connection).toBe("closed");
  });
});
