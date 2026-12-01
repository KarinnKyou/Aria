import fs from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

function shot(page: Page, name: string): Promise<Buffer> {
  const dir = path.resolve("e2e", "screenshots");
  fs.mkdirSync(dir, { recursive: true });
  return page.screenshot({ path: path.join(dir, `${name}.png`), fullPage: true });
}

test("boot sequence types four lines, then reveals Halo", async ({ page }) => {
  await page.addInitScript(() => {
    class FakeAudio extends EventTarget {
      src = "";
      paused = true;

      play(): Promise<void> {
        this.paused = false;
        window.setTimeout(() => this.dispatchEvent(new Event("ended")), 350);
        return Promise.resolve();
      }

      pause(): void {
        this.paused = true;
      }

      removeAttribute(): void {
        this.src = "";
      }
    }
    window.Audio = FakeAudio as unknown as typeof Audio;

    (window as unknown as { __bootLines: string[] }).__bootLines = [];
    window.setInterval(() => {
      const text = document.querySelector('[data-testid="boot-line"]')?.textContent ?? "";
      const seen = (window as unknown as { __bootLines: string[] }).__bootLines;
      if (text && seen[seen.length - 1] !== text) {
        seen.push(text);
      }
    }, 20);
  });

  await page.goto("/console/?voice=0");
  const boot = page.getByTestId("boot-screen");
  await expect(boot).toBeVisible();
  await page.waitForTimeout(150);
  await shot(page, "07-boot");

  await expect(page.getByTestId("minimal")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("boot-screen")).toHaveCount(0);
  await expect(page.getByTestId("halo")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toHaveCount(0);
  await page.keyboard.press("Control+Space");
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toBeFocused();

  const seen = await page.evaluate(
    () => (window as unknown as { __bootLines: string[] }).__bootLines,
  );
  const expected = [
    "System load complete.",
    "I am your resident personal intelligence.",
    "Codename: Aria.",
    "Awaiting your command, Master.",
  ];
  const indexes = expected.map((line) => seen.findIndex((value) => line.startsWith(value)));
  expect(indexes.every((index) => index >= 0)).toBe(true);
  expect([...indexes].sort((a, b) => a - b)).toEqual(indexes);
  expect(
    seen.some(
      (value) =>
        value.length > 1
        && value.length < expected[0].length
        && expected[0].startsWith(value),
    ),
  ).toBe(true);
  await shot(page, "08-minimal-idle");
});

test("blocked startup holds the line until a gesture", async ({ page }) => {
  await page.addInitScript(() => {
    let attempts = 0;
    class FakeAudio extends EventTarget {
      src = "";
      paused = true;

      play(): Promise<void> {
        attempts += 1;
        if (attempts === 1) {
          return Promise.reject(new DOMException("blocked", "NotAllowedError"));
        }
        this.paused = false;
        window.setTimeout(() => this.dispatchEvent(new Event("ended")), 200);
        return Promise.resolve();
      }

      pause(): void {
        this.paused = true;
      }

      removeAttribute(): void {
        this.src = "";
      }
    }
    window.Audio = FakeAudio as unknown as typeof Audio;
  });

  await page.goto("/console/?voice=0");
  const line = page.getByTestId("boot-line");
  await expect(page.getByTestId("boot-cue")).toBeVisible({ timeout: 5_000 });
  await page.waitForTimeout(800);
  await expect(line).toHaveCount(0);
  await expect(page.getByTestId("boot-cue")).toBeVisible();

  await page.getByTestId("boot-screen").click();
  await expect(page.getByTestId("minimal")).toBeVisible({ timeout: 10_000 });
});

test("minimal UI starts with only Halo and Ctrl+Space reveals the composer", async ({ page }) => {
  await page.goto("/console/?boot=0&voice=0");
  await expect(page.getByTestId("minimal")).toBeVisible();
  await expect(page.getByTestId("halo")).toBeVisible();
  await expect(page.getByTestId("reply")).toHaveText("");
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toHaveCount(0);

  await expect(page.getByTestId("task-rail")).toHaveCount(0);
  await expect(page.getByTestId("history-drawer")).toHaveCount(0);
  await expect(page.getByTestId("status-layer")).toHaveCount(0);
  await expect(page.getByTestId("state-pill")).toHaveCount(0);
  await expect(page.getByText("Ctrl+Shift+Space")).toHaveCount(0);
  await expect(page.getByTestId("transcript")).toHaveCount(0);

  await page.locator("body").click({ position: { x: 20, y: 20 } });
  await page.keyboard.press("Control+Space");
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toBeFocused();
});

test("a command clears the input and shows only the reply", async ({ page }) => {
  await page.goto("/console/?boot=0&hold=1&voice=0");
  await page.keyboard.press("Control+Space");
  const input = page.getByRole("textbox", { name: "Message Aria" });
  await input.fill("Hello Aria");
  await input.press("Enter");

  await expect(input).toHaveCount(0);
  await expect(page.getByTestId("command")).toContainText("Hello Aria");
  await expect(page.getByTestId("reply")).toContainText("You said: Hello Aria", {
    timeout: 10_000,
  });
  await expect(page.getByTestId("halo")).toHaveAttribute("data-aria-state", "idle", {
    timeout: 10_000,
  });
  await expect(page.getByTestId("transcript")).toHaveCount(0);
  await shot(page, "09-minimal-reply");

  await expect(page.getByTestId("chatbox")).toHaveClass(/is-fading/, {
    timeout: 5_000,
  });
  await expect(page.getByTestId("command")).toHaveCount(0, { timeout: 5_000 });
  await expect(page.getByTestId("reply")).toHaveText("");
});

test("a delivery failure shows in the reply area", async ({ page }) => {
  await page.goto("/console/?boot=0&voice=0");
  await page.route("**/turn", (route) => route.abort());
  await page.keyboard.press("Control+Space");
  const input = page.getByRole("textbox", { name: "Message Aria" });
  await input.fill("unreachable");
  await input.press("Enter");

  await expect(page.getByTestId("reply")).toContainText("could not be delivered", {
    timeout: 5_000,
  });
  await expect(page.getByTestId("reply")).toHaveClass(/is-error/);
});

test("l3 panel drives states, overlays and frame measurement", async ({ page }) => {
  await page.goto("/console/?l3=1&voice=0");
  const panel = page.getByTestId("l3-panel");
  await expect(panel).toBeVisible();
  await expect(page.getByTestId("halo")).toBeVisible();

  await panel.getByRole("button", { name: "speaking", exact: true }).click();
  await expect(page.getByTestId("halo")).toHaveAttribute("data-aria-state", "speaking");
  await shot(page, "10-minimal-speaking");

  await panel.getByRole("button", { name: "needs_input", exact: true }).click();
  await expect(page.getByTestId("halo")).toHaveAttribute("data-aria-state", "thinking");
  await expect(page.getByRole("textbox", { name: "Message Aria" })).toHaveAttribute(
    "data-awaiting",
    "true",
  );
  await shot(page, "10-overlay-needs_input");

  await panel.getByRole("button", { name: "error", exact: true }).click();
  await expect(page.getByTestId("reply")).toContainText("probe error", {
    timeout: 5_000,
  });
  await shot(page, "10-overlay-error");

  await panel.getByTestId("l3-measure").click();
  await expect(panel.getByTestId("l3-result")).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByTestId("l3-result")).toContainText("p50");
  await expect(panel.getByTestId("l3-result")).toContainText("p95");
  await shot(page, "06-l3-panel");
});

test("measure frame intervals across three states and three overlays", async ({ page }) => {
  await page.goto("/console/?l3=1&voice=0");
  await expect(page.getByTestId("halo")).toBeVisible();

  const frames = await page.evaluate(async () => {
    const deltas: number[] = [];
    let last = performance.now();
    let running = true;
    const tick = (now: number) => {
      if (!running) {
        return;
      }
      deltas.push(now - last);
      last = now;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);

    const order = [
      "idle",
      "thinking",
      "speaking",
      "needs_input",
      "error",
      "degraded",
    ] as const;
    const probes: Record<string, Array<Record<string, unknown>>> = {
      idle: [],
      thinking: [{ action: "user_input", text: "probe" }],
      speaking: [
        { action: "user_input", text: "probe" },
        { action: "text_done" },
      ],
      needs_input: [
        { action: "task_started", task_id: "probe_task" },
        { action: "emit_needs_input" },
      ],
      error: [{ action: "raise_error" }],
      degraded: [{ action: "emit_degraded" }],
    };

    for (let round = 0; round < 3; round += 1) {
      for (const condition of order) {
        await fetch("/probe/reset", { method: "POST" });
        for (const step of probes[condition]) {
          await fetch("/probe/event", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(step),
          });
        }
        await new Promise((resolve) => setTimeout(resolve, 180));
      }
    }
    running = false;
    return deltas;
  });

  const sorted = [...frames].sort((a, b) => a - b);
  const at = (p: number) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))];
  const summary = {
    samples: sorted.length,
    p50: Number(at(0.5).toFixed(2)),
    p95: Number(at(0.95).toFixed(2)),
    p99: Number(at(0.99).toFixed(2)),
    max: Number(sorted.at(-1)?.toFixed(2) ?? 0),
    over50ms: sorted.filter((value) => value > 50).length,
    renderer: await page.getByTestId("halo").getAttribute("data-renderer"),
  };
  fs.writeFileSync(path.resolve("e2e", "frames.json"), JSON.stringify(summary, null, 2));
  console.log("frame intervals", summary);
});
