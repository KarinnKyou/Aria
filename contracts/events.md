# Event protocol

The frontend talks only to the backend. Every state change arrives as an event;
the frontend never derives state on its own.

## 1. Transport

| Channel | Purpose |
|---|---|
| `GET /events` (SSE) | server → client: state, text deltas, notifications |
| `POST /turn` | client → server: user input; returns `turn_id` and `route` |
| `POST /stt` | raw PCM to text; returns `{text, confidence, duration_ms}` synchronously (`X-Sample-Rate` overrides 16000) |
| `WS /listen` | always-listening: continuous PCM → VAD segmentation → `{type:"final", text, confidence, duration_ms}` |
| `GET /audio/{utterance_id}` | audio stream, supports Range |
| `POST /utterance/{utterance_id}/done` | playback acknowledgement for one chunk |
| `POST /client/ready` | the console finished mounting |
| `GET /history` | recent turns from the raw layer, replayed after a reload |
| `GET /timeline` | recent episodes from the derived layer |
| `POST /admin/vault` | render the Obsidian vault; `days > 0` backfills missing diary entries |

Every event is `event` / `data` / `id`. After a disconnect the client resumes with
`Last-Event-ID`.

Connection behaviour:

- A fresh connection first receives one `aria.state` snapshot, then deltas. The
  snapshot has the same shape as a delta, so the client can just overwrite.
- With `Last-Event-ID` the server replays events after that id and skips the
  snapshot, so a reconnect cannot push the client back to a stale state.
- With nothing to send, a `: ping` comment goes out every 15 seconds.
- If one connection falls too far behind, the oldest events are dropped, never
  the newest: a client stuck in an old state is easier to notice than a client
  stuck in silence.

## 2. State events

```
event: aria.state
data: {"state":"thinking","since":"2026-11-03T08:40:00Z","reason":"input received"}
```

Values: `idle`, `thinking`, `speaking`.

The Halo also has two visual states that never appear here: `listening` is
reserved and unused in v1, and `asleep` is a frontend-only rendering after 30
minutes without interaction. `needs_input`, `error` and `degraded` are no longer
states; they are carried by the status layer and by the `aria.error` /
`aria.degraded` events.

A state event is authoritative, not incremental: the client overwrites.

## 3. Boot announcements

```
client  POST /client/ready
server  boot.line {seq, text, utterance_id, url, duration_ms} x4
server  boot.done
```

The client queues `boot.line`, shows one line at a time and plays its audio; the
next line starts when the previous one finishes. The backend neither waits for
playback acks nor touches `aria.state` — during the boot layer the Halo has not
appeared yet, so the state stays `idle`.

If the browser blocks autoplay, the client holds the black screen until a user
gesture and does not treat that stretch as played. `boot.done` means the four
lines were sent, not that they were heard.

Boot lines:

> System load complete.
> I am your resident personal intelligence.
> Codename: Aria.
> Awaiting your command, Master.

The client must wait for the SSE connection before sending `client.ready`,
otherwise it misses `boot.line`.

## 4. A turn

```
turn.received   {turn_id, source}      source is "notice" for an announcement
stt.final       {turn_id, text, lang, confidence}   reserved: v1 uses POST /stt
text.delta      {turn_id, seq, delta}
text.done       {turn_id, text}
speech.chunk    {turn_id, utterance_id, seq, url, duration_ms, text}
speech.done     {turn_id, utterance_id}
```

The route comes back in the `POST /turn` response; it is not a separate event.
`route` is always `local`: every input is answered by the local model. Slash
commands were removed together with the music and terminal modes.

`text.delta` and `speech.chunk` run in parallel: text streams first, speech is
synthesized sentence by sentence. A client may render only `speech.chunk.text` so
text and audio stay together, and use `text.delta` for streaming or debugging.

### 4.1 Always-listening (WebSocket)

`WS /listen` takes binary frames: 16 kHz mono s16le PCM. It answers with JSON:

```
ready                        connected, listening
speech   {active}            someone started / stopped talking
final    {text, confidence, duration_ms}   one sentence segmented and transcribed
error    {message}           VAD or transcription failed
```

The client may send `{"type":"reset"}` (clear internal state) or
`{"type":"stop"}` (flush the tail and close). Listening starts on connect and
stops on disconnect; there is no wake word and no session timeout. While
`aria.state` is not `idle` the backend drops input and resets, so Aria never
interrupts itself with its own voice.

## 5. Notification events

Reserved; no `aria.notify` is produced yet.

```
aria.notify {kind, text_for_aria, priority}
```

| kind | trigger | delivery |
|---|---|---|
| `task_done` | a task finished | immediately, switches to `speaking` |
| `reminder` | a commitment came due | immediately |
| `callback` | low-priority callback | `idle` only, and at least 30 minutes after the last unprompted turn |

## 6. Error events

```
aria.error     {code, message_for_aria, recoverable}
aria.degraded  {capability, since}
```

## 7. Preemption

| Situation | Behaviour |
|---|---|
| new input while `speaking` | stop playback, start a new turn |
| new input while `thinking` | cancel the current turn, emit `turn.cancelled` |

`speaking` is globally exclusive. Only user input preempts.

## 8. Client rules

1. Never derive state; render from `aria.state`.
2. The audio queue is independent of the text queue; return to `idle` only after
   `speech.done`.
3. The Halo's Rive state machine takes one enum input; business decisions stay
   out of the component.
4. After a reconnect, resume with `Last-Event-ID` and re-read `GET /state` once to
   calibrate.
5. The history layer reads the derived layer, and every record can expand to its
   original transcript.
