
import { Component, type ErrorInfo, type ReactNode, useMemo, useState } from "react";

import { personaStateFor, useIdleAsleep } from "../lib/halo";
import type { AriaState } from "../lib/types";
import { Persona } from "./Persona";

export type HaloAwakening = "asleep" | "awake";

const CAPTIONS: Record<AriaState, string> = {
  idle: "present",
  thinking: "thinking",
  speaking: "speaking",
};

class RiveBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    console.warn("Halo Rive failed; using CSS fallback.");
  }

  render(): ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

function webgl2Available(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2"));
  } catch {
    return false;
  }
}

function FallbackHalo() {
  return (
    <div className="halo-fallback" aria-hidden="true">
      <span className="halo-orbit halo-orbit-a" />
      <span className="halo-orbit halo-orbit-b" />
      <span className="halo-core" />
    </div>
  );
}

export function Halo({
  state,
  showCaption = true,
  listening = false,
  awakening = "awake",
}: {
  state: AriaState;
  showCaption?: boolean;
  listening?: boolean;
  awakening?: HaloAwakening;
}) {
  const idleAsleep = useIdleAsleep(state);
  const asleep = awakening === "asleep" || idleAsleep;
  const base = personaStateFor(state, asleep);
  const personaState = awakening === "asleep"
    ? "asleep"
    : listening && base === "idle" ? "listening" : base;
  const [riveFailed, setRiveFailed] = useState(false);
  const hasWebgl2 = useMemo(webgl2Available, []);

  return (
    <figure
      className="halo"
      data-testid="halo"
      data-aria-state={state}
      data-listening={listening}
      data-persona-state={personaState}
      data-renderer={hasWebgl2 && !riveFailed ? "rive" : "css"}
      data-awakening={awakening}
      aria-label={`Aria is ${listening && state === "idle" ? "listening" : state}`}
    >
      <div className="halo-frame" aria-hidden="true">
        <span className="halo-aura" />
        {hasWebgl2 && !riveFailed ? (
          <RiveBoundary fallback={<FallbackHalo />}>
            <Persona
              state={personaState}
              className="halo-persona"
              onLoadError={() => setRiveFailed(true)}
            />
          </RiveBoundary>
        ) : (
          <FallbackHalo />
        )}
      </div>
      {showCaption && (
        <figcaption className="halo-caption">
          <span className="halo-wordmark">ARIA</span>
          <span className="halo-presence">{CAPTIONS[state]}</span>
        </figcaption>
      )}
    </figure>
  );
}
