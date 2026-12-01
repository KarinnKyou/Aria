/**
 * 音频队列独立于文本队列。播完一段回传 done，后端才会发下一段。
 *
 * 自动播放被浏览器拦下时不再假装播完，而是停在当前段等一次用户手势；
 * 启动层因此不会四句快速闪过。
 */

import type { SpeechChunk } from "./types";
import { markPlayed } from "./api";

export interface SpeechPlayerOptions {
  createAudio?: () => HTMLAudioElement;
  ack?: (utteranceId: string) => Promise<unknown>;
  onNotice?: (message: string) => void;
  onBlocked?: () => void;
  onPlaying?: (chunk: SpeechChunk) => void;
  onPlayed?: (chunk: SpeechChunk) => void;
}

export class SpeechPlayer {
  private readonly createAudio: () => HTMLAudioElement;
  private readonly ack: (utteranceId: string) => Promise<unknown>;
  private readonly onNotice: (message: string) => void;
  private readonly onBlocked: () => void;
  private readonly onPlaying: (chunk: SpeechChunk) => void;
  private readonly onPlayed: (chunk: SpeechChunk) => void;
  private audio: HTMLAudioElement | null = null;
  private queue: SpeechChunk[] = [];
  private current: SpeechChunk | null = null;
  private acked = new Set<string>();
  private muted = false;
  private blocked = false;

  constructor(options: SpeechPlayerOptions = {}) {
    this.createAudio = options.createAudio ?? (() => new Audio());
    this.ack = options.ack ?? markPlayed;
    this.onNotice = options.onNotice ?? (() => {});
    this.onBlocked = options.onBlocked ?? (() => {});
    this.onPlaying = options.onPlaying ?? (() => {});
    this.onPlayed = options.onPlayed ?? (() => {});
  }

  get isMuted(): boolean {
    return this.muted;
  }

  get pending(): number {
    return this.queue.length + (this.current ? 1 : 0);
  }

  enqueue(chunk: SpeechChunk): void {
    if (this.muted) {
      void this.finish(chunk);
      return;
    }
    this.queue.push(chunk);
    this.pump();
  }

  stop(): void {
    this.queue = [];
    this.current = null;
    this.blocked = false;
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute("src");
    }
  }

  resume(): void {
    if (!this.audio || !this.current || this.muted) {
      return;
    }
    this.blocked = false;
    const played = this.audio.play();
    if (played && typeof played.then === "function") {
      played
        .then(() => {
          if (this.current) {
            this.onPlaying(this.current);
          }
        })
        .catch(() => {
          this.blocked = true;
          this.onBlocked();
        });
    }
  }

  setMuted(muted: boolean): void {
    if (this.muted === muted) {
      return;
    }
    this.muted = muted;
    if (muted) {
      this.flush();
    }
  }

  private flush(): void {
    const queued = this.queue;
    this.queue = [];
    const current = this.current;
    this.current = null;
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute("src");
    }
    if (current) {
      void this.finish(current);
    }
    for (const chunk of queued) {
      void this.finish(chunk);
    }
  }

  private pump(): void {
    if (this.blocked || this.current || this.queue.length === 0 || this.muted) {
      return;
    }
    if (!this.audio) {
      this.audio = this.createAudio();
      this.audio.addEventListener("ended", () => {
        this.blocked = false;
        const done = this.current;
        this.current = null;
        if (done) {
          void this.finish(done);
        }
        this.pump();
      });
      this.audio.addEventListener("error", () => {
        this.blocked = false;
        const failed = this.current;
        this.current = null;
        if (failed) {
          this.onNotice(`Audio ${failed.utterance_id} unavailable; continuing with text.`);
          void this.finish(failed);
        }
        this.pump();
      });
    }

    const chunk = this.queue.shift();
    if (!chunk) {
      return;
    }
    this.current = chunk;
    this.audio.src = chunk.url;
    const played = this.audio.play();
    if (played && typeof played.then === "function") {
      played
        .then(() => {
          if (this.current === chunk) {
            this.onPlaying(chunk);
          }
        })
        .catch(() => {
          this.blocked = true;
          this.onBlocked();
        });
    }
  }

  private async finish(chunk: SpeechChunk): Promise<void> {
    if (this.acked.has(chunk.utterance_id)) {
      return;
    }
    this.acked.add(chunk.utterance_id);
    if (chunk.turn_id === "boot") {
      this.onPlayed(chunk);
      return;
    }
    try {
      await this.ack(chunk.utterance_id);
    } catch {
      this.acked.delete(chunk.utterance_id);
    }
    this.onPlayed(chunk);
  }
}
