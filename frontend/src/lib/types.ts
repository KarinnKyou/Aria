
export type AriaState = "idle" | "thinking" | "speaking";

export type PersonaState =
  | "idle"
  | "listening"
  | "thinking"
  | "speaking"
  | "asleep";

export type Connection = "connecting" | "open" | "closed";

export interface StateSnapshot {
  state: AriaState;
  since: string;
  reason: string;
}

export interface TurnReceived {
  turn_id: string;
  source: "text" | "notice";
}

export interface TextDelta {
  turn_id: string;
  seq: number;
  delta: string;
}

export interface TextDone {
  turn_id: string;
  text: string;
}

export interface SpeechChunk {
  turn_id: string;
  utterance_id: string;
  seq: number;
  url: string;
  duration_ms: number;
  text?: string;
}

export interface BootLine {
  seq: number;
  text: string;
  utterance_id: string;
  url: string;
  duration_ms: number;
}


export interface TaskAccepted {
  task_id: string;
  kind: string;
  eta_s: number;
  ack_text: string;
}


export interface AriaErrorEvent {
  code: string;
  message_for_aria: string;
  recoverable?: boolean;
}

export interface AriaDegradedEvent {
  capability: string;
  since: string;
}

export interface Episode {
  id: string;
  title: string;
  summary: string;
  at: string;
  salience: number;
  callback_eligible: boolean;
  turn_id: string | null;
}

export interface HistoryTurn {
  turn_id: string;
  user: string;
  aria: string;
  at: string;
}

export type ChatRole = "master" | "aria" | "system";export interface ChatItem {
  id: string;
  role: ChatRole;
  text: string;
  status: "streaming" | "done" | "cancelled";
  at?: string;
  source?: "text" | "notice" | "history" | "local" | "task";
  tone?: "error" | "muted";
}
