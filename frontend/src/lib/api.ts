
import type {
  Episode,
  HistoryTurn,
  StateSnapshot,
} from "./types";

export class ApiError extends Error {
  status: number;
  body: string;

  constructor(status: number, message: string, body = "") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

function readableError(status: number, contentType: string, raw: string): string {
  const html = contentType.includes("text/html") || /<!doctype|<html|<title>\s*error/i.test(raw);
  if (html) {
    return status >= 500 ? "Service not ready — retrying…" : `Request failed (${status})`;
  }
  const text = raw.trim();
  if (text && text.length <= 180 && !/[<>]/.test(text)) return text;
  return status >= 500 ? "Service not ready — retrying…" : `Request failed (${status})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      cache: "no-store",
      ...init,
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch (error) {
    console.error(`[api] ${init?.method ?? "GET"} ${path} network failure`, error);
    throw new ApiError(0, "Service not ready — retrying…");
  }
  const raw = await response.text();
  if (!response.ok) {
    console.error(
      `[api] ${init?.method ?? "GET"} ${path} -> ${response.status} ${response.headers.get("content-type") ?? ""}`,
      raw.slice(0, 500),
    );
    throw new ApiError(
      response.status,
      readableError(response.status, response.headers.get("content-type") ?? "", raw),
      raw,
    );
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    console.error(`[api] ${init?.method ?? "GET"} ${path} returned non-JSON`, raw.slice(0, 500));
    throw new ApiError(response.status, "Request failed (invalid response)", raw);
  }
}

export function getState(): Promise<StateSnapshot> {
  return request<StateSnapshot>("/state");
}

export async function getHistory(limit = 100): Promise<HistoryTurn[]> {
  const body = await request<{ turns: HistoryTurn[] }>(`/history?limit=${limit}`);
  return body.turns;
}

export async function getTimeline(limit = 100): Promise<Episode[]> {
  const body = await request<{ episodes: Episode[] }>(`/timeline?limit=${limit}`);
  return body.episodes;
}

export type TurnReceipt = { route: "local" | "reminder" | "search" | "weather"; turn_id: string; state: string };

export function submitTurn(text: string): Promise<TurnReceipt> {
  return request<TurnReceipt>("/turn", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function markPlayed(utteranceId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/utterance/${utteranceId}/done`, {
    method: "POST",
  });
}
