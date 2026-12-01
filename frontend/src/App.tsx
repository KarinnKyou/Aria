
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";

import { Halo } from "./components/Halo";
import { L3Panel } from "./components/L3Panel";
import { SpeechPlayer } from "./lib/audio";
import { StreamingMic } from "./lib/capture";
import type { BootLine, SpeechChunk } from "./lib/types";
import { useAria } from "./lib/useAria";
import { useTheme } from "./lib/useTheme";

type CommandPhase = "idle" | "flying" | "placed";
type VoiceState = "off" | "connecting" | "on";

interface FlyStyle extends CSSProperties {
  position: "fixed";
  left: number;
  top: number;
  width: number;
  height: number;
}

function charDelay(_durationMs: number, _length: number): number {
  return 20;
}

export default function App() {
  const l3 = useMemo(
    () => new URLSearchParams(window.location.search).get("l3") === "1",
    [],
  );
  const noBoot = useMemo(
    () => new URLSearchParams(window.location.search).get("boot") === "0",
    [],
  );
  const wakeOnLoad = useMemo(
    () => new URLSearchParams(window.location.search).get("awake") === "1",
    [],
  );
  useTheme();
  const holdMs = useMemo(
    () => (new URLSearchParams(window.location.search).get("hold") === "1" ? 1_000 : 10_000),
    [],
  );
  const [booting, setBooting] = useState(false);
  const [bootSeq, setBootSeq] = useState(0);
  const [bootLine, setBootLine] = useState("");
  const [needsGesture, setNeedsGesture] = useState(false);
  const [command, setCommand] = useState("");
  const [commandPhase, setCommandPhase] = useState<CommandPhase>("idle");
  const [flyStyle, setFlyStyle] = useState<FlyStyle | null>(null);
  const [reply, setReply] = useState("");
  const [fading, setFading] = useState(false);
  const [draft, setDraft] = useState("");
  const [composerOpen, setComposerOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [voiceState, setVoiceState] = useState<VoiceState>("off");
  const [awakening, setAwakening] = useState<"asleep" | "awake">(
    wakeOnLoad ? "asleep" : "awake",
  );
  const awakenedRef = useRef(false);

  const inputRef = useRef<HTMLInputElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const streamMicRef = useRef<StreamingMic | null>(null);
  const voiceRef = useRef(false);
  const voiceIntentRef = useRef(false);
  const stoppedRef = useRef(false);
  const reconnectRef = useRef<number | null>(null);
  const connectRef = useRef<() => Promise<void>>(async () => {});
  const submitRef = useRef<(text: string) => void>(() => {});
  const composeTimerRef = useRef<number | null>(null);
  const commandTargetRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!wakeOnLoad) return;
    let timer: number | null = null;
    const awaken = () => {
      if (awakenedRef.current) return;
      awakenedRef.current = true;
      timer = window.setTimeout(() => setAwakening("awake"), 300);
    };
    const scope = window as Window & { __ARIA_AWAKEN__?: () => void };
    scope.__ARIA_AWAKEN__ = awaken;
    return () => {
      if (timer !== null) window.clearTimeout(timer);
      if (scope.__ARIA_AWAKEN__ === awaken) delete scope.__ARIA_AWAKEN__;
    };
  }, [wakeOnLoad]);

  useEffect(() => {
    if (wakeOnLoad && awakening === "awake") {
      (window as Window & { __DSH_AWAKEN_FRAME__?: number }).__DSH_AWAKEN_FRAME__ = Date.now();
    }
  }, [awakening, wakeOnLoad]);

  const bootingRef = useRef(booting);
  bootingRef.current = booting;
  const replyRef = useRef(reply);
  replyRef.current = reply;
  const startedRef = useRef(false);
  const bootFinishedRef = useRef(true);
  const bootQueueRef = useRef<BootLine[]>([]);
  const bootPlayingRef = useRef(false);
  const bootDoneEventRef = useRef(false);
  const bootPendingRef = useRef<BootLine | null>(null);
  const bootTypingDoneRef = useRef(false);
  const bootAudioDoneRef = useRef(false);
  const bootHoldReadyRef = useRef(false);
  const bootTypeTimerRef = useRef<number | null>(null);
  const bootTypeGenRef = useRef(0);
  const playNextBootRef = useRef<() => void>(() => {});
  const maybeAdvanceBootRef = useRef<() => void>(() => {});

  const replyQueueRef = useRef<Array<{ text: string; duration: number }>>([]);
  const replyTypingRef = useRef(false);
  const replyDoneRef = useRef(true);
  const replyGenRef = useRef(0);
  const replyTimerRef = useRef<number | null>(null);
  const replyTextRef = useRef("");
  const typeNextReplyRef = useRef<() => void>(() => {});
  const maybeHideRef = useRef<() => void>(() => {});
  const activeTurnRef = useRef<string | null>(null);
  const speechDoneRef = useRef(false);
  const hideTimerRef = useRef<number | null>(null);
  const fadeTimerRef = useRef<number | null>(null);
  const chunkSeenRef = useRef(false);
  const fallbackTimer = useRef<number | null>(null);
  const commandRef = useRef(command);
  commandRef.current = command;

  const onPlayingRef = useRef<(chunk: SpeechChunk) => void>(() => {});
  const onPlayedRef = useRef<(chunk: SpeechChunk) => void>(() => {});
  const player = useMemo(
    () =>
      new SpeechPlayer({
        onNotice: () => {},
        onBlocked: () => setNeedsGesture(true),
        onPlaying: (chunk) => onPlayingRef.current(chunk),
        onPlayed: (chunk) => onPlayedRef.current(chunk),
      }),
    [],
  );

  const clearFallback = useCallback(() => {
    if (fallbackTimer.current !== null) {
      window.clearTimeout(fallbackTimer.current);
      fallbackTimer.current = null;
    }
  }, []);

  const clearHide = useCallback(() => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  }, []);

  const clearFade = useCallback(() => {
    if (fadeTimerRef.current !== null) {
      window.clearTimeout(fadeTimerRef.current);
      fadeTimerRef.current = null;
    }
  }, []);

  const clearReplyTyping = useCallback(() => {
    replyGenRef.current += 1;
    replyQueueRef.current = [];
    replyTypingRef.current = false;
    replyDoneRef.current = true;
    if (replyTimerRef.current !== null) {
      window.clearTimeout(replyTimerRef.current);
      replyTimerRef.current = null;
    }
  }, []);

  const finishBoot = useCallback(() => {
    bootFinishedRef.current = true;
    bootingRef.current = false;
    bootQueueRef.current = [];
    bootDoneEventRef.current = false;
    bootPlayingRef.current = false;
    bootPendingRef.current = null;
    if (bootTypeTimerRef.current !== null) {
      window.clearTimeout(bootTypeTimerRef.current);
      bootTypeTimerRef.current = null;
    }
    setNeedsGesture(false);
    setBootLine("");
    setBooting(false);
  }, []);

  const startBootTyping = useCallback(() => {
    const line = bootPendingRef.current;
    if (!line || bootFinishedRef.current) {
      return;
    }
    const text = line.text;
    const delay = charDelay(line.duration_ms, text.length);
    const gen = bootTypeGenRef.current + 1;
    bootTypeGenRef.current = gen;
    let cursor = 0;
    setBootLine("");

    const tick = () => {
      if (gen !== bootTypeGenRef.current || bootFinishedRef.current) {
        return;
      }
      cursor += 1;
      setBootLine(text.slice(0, cursor));
      if (cursor < text.length) {
        bootTypeTimerRef.current = window.setTimeout(tick, delay);
      } else {
        bootTypingDoneRef.current = true;
        bootTypeTimerRef.current = window.setTimeout(() => {
          bootHoldReadyRef.current = true;
          maybeAdvanceBootRef.current();
        }, 350);
      }
    };
    tick();
  }, []);

  const maybeAdvanceBoot = useCallback(() => {
    if (bootFinishedRef.current) {
      return;
    }
    if (!bootTypingDoneRef.current || !bootAudioDoneRef.current || !bootHoldReadyRef.current) {
      return;
    }
    playNextBootRef.current();
  }, []);

  maybeAdvanceBootRef.current = maybeAdvanceBoot;

  const playNextBoot = useCallback(() => {
    if (bootFinishedRef.current) {
      return;
    }
    const line = bootQueueRef.current.shift();
    if (!line) {
      bootPlayingRef.current = false;
      if (bootDoneEventRef.current) {
        finishBoot();
      }
      return;
    }
    bootPlayingRef.current = true;
    bootPendingRef.current = line;
    bootTypingDoneRef.current = false;
    bootAudioDoneRef.current = false;
    bootHoldReadyRef.current = false;
    bootingRef.current = true;
    setBooting(true);
    setBootSeq(line.seq);
    setBootLine("");

    if (!line.url) {
      bootAudioDoneRef.current = true;
      window.setTimeout(() => {
        if (!bootFinishedRef.current && bootPendingRef.current === line) {
          startBootTyping();
        }
      }, 120);
      return;
    }    player.enqueue({
      turn_id: "boot",
      utterance_id: line.utterance_id,
      seq: line.seq,
      url: line.url,
      duration_ms: line.duration_ms,
      text: line.text,
    });
  }, [finishBoot, player, startBootTyping]);

  playNextBootRef.current = playNextBoot;

  const onBootLine = useCallback((line: BootLine) => {
    if (bootFinishedRef.current) {
      return;
    }
    bootQueueRef.current.push(line);
    if (!bootPlayingRef.current) {
      playNextBootRef.current();
    }
  }, []);

  const onBootDone = useCallback(() => {
    bootDoneEventRef.current = true;
    if (!bootPlayingRef.current && bootQueueRef.current.length === 0) {
      finishBoot();
    }
  }, [finishBoot]);

  const maybeHide = useCallback(() => {
    if (!speechDoneRef.current || replyTypingRef.current || replyQueueRef.current.length > 0) {
      return;
    }
    clearHide();
    hideTimerRef.current = window.setTimeout(() => {
      hideTimerRef.current = null;
      setFading(true);
      fadeTimerRef.current = window.setTimeout(() => {
        fadeTimerRef.current = null;
        speechDoneRef.current = false;
        replyTextRef.current = "";
        setCommand("");
        setCommandPhase("idle");
        setReply("");
        setFading(false);
      }, 1_500);
    }, holdMs);
  }, [clearFade, clearHide, holdMs]);

  maybeHideRef.current = maybeHide;

  const typeNextReply = useCallback(() => {
    if (replyTypingRef.current) {
      return;
    }
    const item = replyQueueRef.current.shift();
    if (!item) {
      replyTypingRef.current = false;
      replyDoneRef.current = true;
      maybeHideRef.current();
      return;
    }

    replyTypingRef.current = true;
    replyDoneRef.current = false;
    clearHide();
    const base = replyTextRef.current;
    const gen = replyGenRef.current;
    const delay = charDelay(item.duration, item.text.length);
    let cursor = 0;

    const tick = () => {
      if (gen !== replyGenRef.current) {
        return;
      }
      cursor += 1;
      const next = `${base}${base ? " " : ""}${item.text.slice(0, cursor)}`;
      replyTextRef.current = next;
      setReply(next);
      if (cursor < item.text.length) {
        replyTimerRef.current = window.setTimeout(tick, delay);
      } else {
        replyTypingRef.current = false;
        replyDoneRef.current = true;
        replyTimerRef.current = null;
        if (replyQueueRef.current.length > 0) {
          typeNextReplyRef.current();
        } else {
          maybeHideRef.current();
        }
      }
    };
    tick();
  }, [clearHide]);

  typeNextReplyRef.current = typeNextReply;

  const enqueueReply = useCallback((text: string, duration: number) => {
    const clean = text.trim();
    if (!clean) {
      return;
    }
    replyQueueRef.current.push({ text: clean, duration });
    if (!replyTypingRef.current) {
      typeNextReplyRef.current();
    }
  }, []);

  const resetReply = useCallback(() => {
    clearFallback();
    clearHide();
    clearFade();
    clearReplyTyping();
    speechDoneRef.current = false;
    chunkSeenRef.current = false;
    replyTextRef.current = "";
    setReply("");
    setFading(false);
    setCommandPhase("idle");
    setFlyStyle(null);
    setCommand("");
  }, [clearFade, clearFallback, clearHide, clearReplyTyping]);

  onPlayingRef.current = (chunk: SpeechChunk) => {
    if (chunk.turn_id === "boot") {
      bootAudioDoneRef.current = false;
      startBootTyping();
      return;
    }
    if (chunk.turn_id !== activeTurnRef.current || !chunk.text) {
      return;
    }
    chunkSeenRef.current = true;
    clearFallback();
    enqueueReply(chunk.text, chunk.duration_ms);
  };

  onPlayedRef.current = (chunk: SpeechChunk) => {
    if (chunk.turn_id !== "boot") {
      return;
    }
    bootAudioDoneRef.current = true;
    maybeAdvanceBootRef.current();
  };

  const onSpeechChunk = useCallback(
    (chunk: SpeechChunk) => {
      if (chunk.turn_id === "boot" || bootingRef.current) {
        return;
      }
      if (activeTurnRef.current && chunk.turn_id !== activeTurnRef.current) {
        return;
      }
      player.enqueue(chunk);
    },
    [player],
  );

  const onTurnStart = useCallback(
    (turnId: string, source: "text" | "notice") => {
      if (turnId === "boot") {
        return;
      }
      activeTurnRef.current = turnId;
      if (source === "notice") {
        resetReply();
      } else {
        clearFallback();
        clearReplyTyping();
        speechDoneRef.current = false;
        chunkSeenRef.current = false;
        replyTextRef.current = "";
        setReply("");
      }
    },
    [clearFallback, clearReplyTyping, resetReply],
  );

  const onTextDone = useCallback(
    (turnId: string, text: string) => {
      if (activeTurnRef.current && turnId !== activeTurnRef.current) {
        return;
      }
      clearFallback();
      fallbackTimer.current = window.setTimeout(() => {
        fallbackTimer.current = null;
        if (!chunkSeenRef.current) {
          chunkSeenRef.current = true;
          enqueueReply(text, 1_200);
        }
      }, 3_000);
    },
    [clearFallback, enqueueReply],
  );

  const onSpeechDone = useCallback(
    (turnId: string) => {
      if (activeTurnRef.current && turnId !== activeTurnRef.current) {
        return;
      }
      speechDoneRef.current = true;
      maybeHideRef.current();
    },
    [],
  );

  const onOpen = useCallback(() => {
    player.stop();
    setNeedsGesture(false);

    if (l3 || noBoot || startedRef.current) {
      return;
    }
    startedRef.current = true;
    void fetch("/client/ready", { method: "POST" })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`client.ready ${response.status}`);
        }
      })
      .catch(() => {
        finishBoot();
      });
  }, [finishBoot, l3, noBoot, player]);

  const { view, dispatch, sendTurn } = useAria({
    onSpeechChunk,
    onBootLine,
    onBootDone,
    onOpen,
    onTurnStart,
    onTextDone,
    onSpeechDone,
    hydrate: false,
  });

  useEffect(() => {
    return () => {
      clearFallback();
      clearHide();
      clearFade();
      clearReplyTyping();
      if (bootTypeTimerRef.current !== null) {
        window.clearTimeout(bootTypeTimerRef.current);
      }
      void streamMicRef.current?.stop();
      wsRef.current?.close();
      if (composeTimerRef.current !== null) {
        window.clearTimeout(composeTimerRef.current);
      }
      player.stop();
    };
  }, [clearFade, clearFallback, clearHide, clearReplyTyping, player]);

  useEffect(() => {
    if (view.awaitingTaskId !== null) {
      setComposerOpen(true);
    }
  }, [view.awaitingTaskId]);

  useEffect(() => {
    if (booting) {
      return;
    }
    inputRef.current?.focus();
  }, [booting]);

  useEffect(() => {
    if (!booting) {
      return;
    }
    const timer = window.setTimeout(() => {
      bootingRef.current = false;
      setBooting(false);
    }, 30_000);
    return () => window.clearTimeout(timer);
  }, [booting]);

  useEffect(() => {
    if (!booting) {
      return;
    }
    const timer = window.setTimeout(() => {
      finishBoot();
    }, 60_000);
    return () => window.clearTimeout(timer);
  }, [booting, finishBoot]);

  useEffect(() => {
    if (commandPhase !== "flying" || !command) {
      return;
    }
    const target = commandTargetRef.current;
    if (!target) {
      setCommandPhase("placed");
      setFlyStyle(null);
      return;
    }
    let timer = 0;
    let second = 0;
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => {
        const rect = target.getBoundingClientRect();
        setFlyStyle((current) =>
          current
            ? {
                ...current,
                left: rect.left,
                top: rect.top,
                width: rect.width,
                height: rect.height,
              }
            : current,
        );
        timer = window.setTimeout(() => {
          setCommandPhase("placed");
          setFlyStyle(null);
        }, 480);
      });
    });
    return () => {
      cancelAnimationFrame(first);
      if (second) {
        cancelAnimationFrame(second);
      }
      if (timer) {
        window.clearTimeout(timer);
      }
    };
  }, [commandPhase, command]);

  useEffect(() => {
    const onKeyDown = () => {
      if (bootingRef.current) {
        player.resume();
        setNeedsGesture(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [player]);

  const scheduleReconnect = useCallback(() => {
    if (stoppedRef.current || !voiceIntentRef.current || reconnectRef.current !== null) {
      return;
    }
    reconnectRef.current = window.setTimeout(() => {
      reconnectRef.current = null;
      void connectRef.current();
    }, 2000);
  }, []);

  const connectVoice = useCallback(async () => {
    if (voiceRef.current) {
      return;
    }
    voiceIntentRef.current = true;
    voiceRef.current = true;
    setVoiceState("connecting");
    setNotice("");
    try {
      const scheme = window.location.protocol === "https:" ? "wss" : "ws";
      const socket = new WebSocket(`${scheme}://${window.location.host}/listen`);
      socket.binaryType = "arraybuffer";
      wsRef.current = socket;
      await new Promise<void>((resolve, reject) => {
        socket.onopen = () => resolve();
        socket.onerror = () => reject(new Error("语音通道连接失败"));
      });
      socket.onmessage = (event) => {
        if (typeof event.data !== "string") {
          return;
        }
        const message = JSON.parse(event.data) as {
          type: string;
          text?: string;
          message?: string;
        };
        if (message.type === "final" && message.text) {
          submitRef.current(message.text);
        } else if (message.type === "error") {
          setNotice(message.message ?? "语音出错");
        }
      };
      socket.onclose = () => {
        voiceRef.current = false;
        wsRef.current = null;
        setVoiceState("off");
        scheduleReconnect();
      };
      const device = streamMicRef.current ?? new StreamingMic();
      streamMicRef.current = device;
      await device.start((pcm) => {
        const current = wsRef.current;
        if (current?.readyState === WebSocket.OPEN) {
          current.send(pcm.buffer);
        }
      });
      setVoiceState("on");
    } catch (error) {
      voiceIntentRef.current = false;
      voiceRef.current = false;
      wsRef.current?.close();
      wsRef.current = null;
      await streamMicRef.current?.stop();
      streamMicRef.current = null;
      setVoiceState("off");
      setNotice(error instanceof Error ? error.message : String(error));
    }
  }, [scheduleReconnect]);
  connectRef.current = connectVoice;

  const disconnectVoice = useCallback(async () => {
    voiceIntentRef.current = false;
    if (reconnectRef.current !== null) {
      window.clearTimeout(reconnectRef.current);
      reconnectRef.current = null;
    }
    voiceRef.current = false;
    const socket = wsRef.current;
    wsRef.current = null;
    if (socket) {
      socket.onclose = null;
      socket.close();
    }
    await streamMicRef.current?.stop();
    streamMicRef.current = null;
    setVoiceState("off");
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing) {
        return;
      }
      if (event.ctrlKey && !event.altKey && !event.metaKey
          && event.code === "Space" && bootingRef.current) {
        event.preventDefault();
        bootingRef.current = false;
        setBooting(false);
        setComposerOpen(true);
        return;
      }
      if (bootingRef.current) {
        return;
      }
      const target = event.target as HTMLElement | null;
      const typing = target?.tagName === "INPUT" || target?.tagName === "TEXTAREA";

      if (event.ctrlKey && !event.altKey && !event.metaKey && event.code === "Space") {
        event.preventDefault();
        setComposerOpen((open) => !open);
        return;
      }
      if (event.ctrlKey && !event.altKey && !event.metaKey
          && (event.key === "m" || event.key === "M")) {
        event.preventDefault();
        if (voiceState === "off") {
          void connectVoice();
        } else {
          void disconnectVoice();
        }
        return;
      }
      if (event.key === "Escape") {
        if (composerOpen) {
          setComposerOpen(false);
        }
        return;
      }
      if (!typing && !event.ctrlKey && !event.altKey && !event.metaKey && event.key.length === 1) {
        setDraft((current) => current + event.key);
        setComposerOpen(true);
        event.preventDefault();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [composerOpen, connectVoice, disconnectVoice, voiceState]);

  useEffect(() => {
    if (!composerOpen) {
      return;
    }
    const input = inputRef.current;
    if (!input) {
      return;
    }
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }, [composerOpen]);


  const submit = (textOverride?: string) => {
    const text = (textOverride ?? draft).trim();
    if (!text) {
      return;
    }
    const rect = inputRef.current?.getBoundingClientRect();
    setDraft("");
    setComposerOpen(false);
    resetReply();
    commandRef.current = text;
    setCommand(text);
    setCommandPhase("flying");
    setFlyStyle(
      rect
        ? {
            position: "fixed",
            left: rect.left,
            top: rect.top,
            width: rect.width,
            height: rect.height,
          }
        : null,
    );
    activeTurnRef.current = "pending";
    bootFinishedRef.current = true;
    bootQueueRef.current = [];
    bootPlayingRef.current = false;
    setNeedsGesture(false);
    setBooting(false);
    player.stop();
    dispatch({ type: "dismiss-error" });
    void sendTurn(text);
  };
  submitRef.current = submit;

  if (booting) {
    return (
      <div
        className="boot-screen"
        data-testid="boot-screen"
        onClick={() => {
          player.resume();
          setNeedsGesture(false);
        }}
      >
        {bootLine && (
          <p key={bootSeq} className="boot-line" data-testid="boot-line">
            {bootLine}
          </p>
        )}
        {needsGesture && <span className="boot-cue" data-testid="boot-cue" />}
      </div>
    );
  }

  const error = view.streamError?.message ?? "";
  const display = error || notice || reply;

  return (
    <div
      className="minimal"
      data-testid="minimal"
      data-state={view.snapshot.state}
      data-connection={view.connection}
    >
      <main className="minimal-stage">
        <Halo
          state={view.snapshot.state}
          showCaption={false}
          listening={voiceState === "on"}
          awakening={awakening}
        />
      </main>

      <section
        className={`chatbox ${fading ? "is-fading" : ""}`}
        data-testid="chatbox"
        aria-label="Conversation"
      >
        {command && (
          <div
            className="command-slot"
            ref={commandTargetRef}
            style={{ visibility: commandPhase === "flying" ? "hidden" : "visible" }}
          >
            <p className="command-text" data-testid="command">
              {command}
            </p>
          </div>
        )}
        <p
          className={`minimal-reply ${error || notice ? "is-error" : ""}`}
          data-testid="reply"
          aria-live="polite"
        >
          {display}
        </p>
      </section>

      {commandPhase === "flying" && flyStyle && command && (
        <div className="command-fly" style={flyStyle} aria-hidden="true">
          {command}
        </div>
      )}

      {composerOpen && (
      <form
        className="minimal-composer"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <input
          ref={inputRef}
          className="minimal-input"
          value={draft}
          autoComplete="off"
          spellCheck={false}
          aria-label="Message Aria"
          data-awaiting={view.awaitingTaskId !== null}
          onChange={(event) => setDraft(event.target.value)}
          onFocus={() => {
            if (composeTimerRef.current !== null) {
              window.clearTimeout(composeTimerRef.current);
              composeTimerRef.current = null;
            }
          }}
          onBlur={() => {
            composeTimerRef.current = window.setTimeout(() => {
              composeTimerRef.current = null;
              setComposerOpen(false);
            }, 3000);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setComposerOpen(false);
            }
          }}
        />
      </form>
      )}

      {l3 && <L3Panel state={view.snapshot.state} />}
    </div>
  );
}
