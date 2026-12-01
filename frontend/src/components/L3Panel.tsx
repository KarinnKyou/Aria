
import { useEffect, useState } from "react";

import {
  L3_ORDER,
  driveState,
  summarizeFrames,
  type FrameSummary,
  type L3Condition,
} from "../lib/l3";
import type { AriaState } from "../lib/types";

const LABELS: Record<L3Condition, string> = {
  idle: "idle",
  thinking: "thinking",
  speaking: "speaking",
  needs_input: "needs_input",
  error: "error",
  degraded: "degraded",
};

function rendererNow(): string | null {
  return (
    document.querySelector('[data-testid="halo"]')?.getAttribute("data-renderer") ?? null
  );
}

export function L3Panel({ state }: { state: AriaState }) {
  const [busy, setBusy] = useState(false);
  const [summary, setSummary] = useState<FrameSummary | null>(null);
  const [notes, setNotes] = useState("");
  const [renderer, setRenderer] = useState<string | null>(rendererNow);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setRenderer(rendererNow());
  }, [state]);

  const runMeasure = async () => {
    setBusy(true);
    setSummary(null);
    setCopied(false);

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

    try {
      for (let round = 0; round < 3; round += 1) {
        for (const target of L3_ORDER) {
          await driveState(target);
          await new Promise((resolve) => setTimeout(resolve, 180));
        }
      }
    } finally {
      running = false;
      setSummary(summarizeFrames(deltas, rendererNow()));
      setBusy(false);
    }
  };

  const report = () => ({
    at: new Date().toISOString(),
    userAgent: navigator.userAgent,
    viewport: {
      width: window.innerWidth,
      height: window.innerHeight,
      dpr: window.devicePixelRatio,
    },
    screen: { width: window.screen.width, height: window.screen.height },
    state,
    renderer,
    frames: summary,
    notes,
  });

  const copyReport = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(report(), null, 2));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const downloadReport = () => {
    const blob = new Blob([JSON.stringify(report(), null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `aria-l3-${Date.now()}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <aside className="l3-panel" data-testid="l3-panel" aria-label="L3 probe">
      <header>
        <div>
          <p className="eyebrow">L3 probe</p>
          <h2>Halo observation</h2>
        </div>
        <span className={`l3-renderer ${renderer === "rive" ? "is-rive" : ""}`}>
          {renderer ?? "—"}
        </span>
      </header>

      <p className="l3-hint">
        Buttons reset the state machine. Do not press them during a real task.
      </p>

      <div className="l3-grid">
        {L3_ORDER.map((target) => (
          <button
            key={target}
            type="button"
            className={state === target ? "is-current" : ""}
            disabled={busy}
            onClick={() => {
              setBusy(true);
              void driveState(target).finally(() => setBusy(false));
            }}
          >
            {LABELS[target]}
          </button>
        ))}
      </div>

      <button
        type="button"
        className="l3-measure"
        onClick={() => void runMeasure()}
        disabled={busy}
        data-testid="l3-measure"
      >
        {busy ? "measuring…" : "measure 3 rounds"}
      </button>

      {summary && (
        <div className="l3-result" data-testid="l3-result">
          <div>
            <span>samples</span>
            <strong>{summary.samples}</strong>
          </div>
          <div>
            <span>p50</span>
            <strong>{summary.p50} ms</strong>
          </div>
          <div>
            <span>p95</span>
            <strong>{summary.p95} ms</strong>
          </div>
          <div>
            <span>p99</span>
            <strong>{summary.p99} ms</strong>
          </div>
          <div>
            <span>max</span>
            <strong>{summary.max} ms</strong>
          </div>
          <div>
            <span>&gt;50 ms</span>
            <strong>{summary.over50ms}</strong>
          </div>
        </div>
      )}

      <label className="l3-notes">
        <span>Observation notes</span>
        <textarea
          value={notes}
          rows={4}
          placeholder="What looked wrong, which state, which transition…"
          onChange={(event) => setNotes(event.target.value)}
        />
      </label>

      <div className="l3-actions">
        <button type="button" className="ghost" onClick={() => void copyReport()} disabled={!summary}>
          {copied ? "copied" : "copy JSON"}
        </button>
        <button type="button" className="ghost" onClick={downloadReport} disabled={!summary}>
          download JSON
        </button>
      </div>

      <p className="l3-foot">
        Renderer must be <code>rive</code>. If it is <code>css</code>, WebGL2 failed.
      </p>
    </aside>
  );
}
