
import type { StreamError } from "../lib/events";
import type { AriaState } from "../lib/types";

export interface StatusLayerProps {
  state: AriaState;
  reason: string;
  error: StreamError | null;
  degraded: { capability: string; since: string } | null;
  awaitingInput: boolean;
  onDismissError: () => void;
}

export function StatusLayer({
  state,
  reason,
  error,
  degraded,
  awaitingInput,
  onDismissError,
}: StatusLayerProps) {
  return (
    <div
      className="status-layer"
      data-testid="status-layer"
      data-state={state}
      data-reason={reason}
    >

      {state === "thinking" && !awaitingInput && (
        <div className="status-chip thinking">
          <span className="dot" aria-hidden="true" />
          <span>Composing</span>
        </div>
      )}

      {awaitingInput && (
        <div className="status-chip needs-input" data-testid="needs-input-hint">
          <span className="dot" aria-hidden="true" />
          <span>One detail is missing. Answer below.</span>
        </div>
      )}

      {degraded && (
        <div className="status-chip degraded" data-testid="degraded-badge">
          <span className="dot" aria-hidden="true" />
          <span>Running degraded: {degraded.capability}.</span>
        </div>
      )}

      {error && (
        <div className="error-banner" role="alert" data-testid="error-banner">
          <div>
            <p className="error-code">{error.code}</p>
            <p>{error.message}</p>
          </div>
          <button type="button" className="ghost" onClick={onDismissError}>
            hide
          </button>
        </div>
      )}
    </div>
  );
}
