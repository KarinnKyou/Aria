# Aria

A local-first personal intelligence that lives on your desktop. Text in, speech
out, reminders on time, semantic memory across days, and an observer panel that
shows exactly how each answer was produced.

Everything that matters — memory, persona, and the decision of what to say — runs
on your own machine. The conversation path never calls a hosted model.

<p align="center">
  <img src="docs/images/boot-access.jpg" width="76%" alt="Boot sequence: access permission required">
</p>

<p align="center"><em>The boot sequence — one window plays the opening act, asks for consent, then hands the screen to the console.</em></p>

<p align="center">
  <img src="docs/images/console.png" width="76%" alt="Console">
</p>

<p align="center"><em>The console: one Halo, one line for what you asked, one line for what Aria said.</em></p>

<p align="center">
  <img src="docs/images/trace.png" width="86%" alt="Inference trace panel">
</p>

<p align="center"><em>The observer window — per stage timings, the prompt budget, per-token probability fans, the chosen path, and the alternatives that lost.</em></p>

---

## What it is

- **A desktop app, not a web service.** An Electron shell owns the window, tray,
  global hotkeys and autostart; a Python backend owns state, memory and audio.
- **Speech in, speech out, text in between.** Wake word and push-to-talk on the
  input side, sentence-by-sentence synthesis on the output side, with playback
  acknowledgements so the state machine knows when the last sentence ended.
- **Memory with provenance.** Every fact carries the message it came from, a
  validity window, and a supersede chain; nothing is overwritten in place.
- **An observer, not a black box.** `/scope/state` streams the phases, prompt
  budget, token probabilities and the alternatives the sampler discarded.

## How it works

```
Electron shell (app/)
  ├── one window: static shell page + <iframe> console
  ├── tray, global hotkeys, autostart
  └── supervisor: start/stop backend + llama.cpp, watch ports, write logs
        │
        ▼
Python backend (src/backend/, FastAPI)
  ├── turns.py    one turn: text deltas → sentence TTS → playback ack → idle
  ├── memory.py   SQLite: messages, facts, episodes, FTS5, prompt budget
  ├── extract.py  background fact extraction and contradiction resolution
  ├── llm.py      llama.cpp client; logprobs only while observing a real turn
  ├── tts.py      Kokoro ONNX; one audio endpoint per utterance
  └── scope.py    reasoning trace side channel (read-only)
        │
        ▼
SQLite (var/aria.db)   llama-server (var/runtime)   models (var/models)
```

A turn, file by file:

```
console  App.tsx      POST /turn
backend  main.py      route: reminder / weather / search / local
         turns.py     state → thinking, publish turn.received
         memory.py    recent messages + retrieval, under a token budget
         prompts.py   persona + memory + history + clock line + the question
         llm.py       stream tokens → text.delta …
         tts.py       per sentence → speech.chunk …
console  audio.ts     play each chunk, then POST /utterance/{id}/done
backend  turns.py     last sentence done → state idle
         memory.py    persist messages + episode; extract.py runs behind
```

## Quick start (Windows)

Requirements: Windows 10/11, Python 3.13, Node 20+ with `pnpm`, and — for the
default configuration — a CUDA-capable GPU (llama.cpp is started with all layers
offloaded; CPU-only works by editing the launch flags in `app/lib/supervisor.js`).

```powershell
git clone https://github.com/KarinnKyou/Aria.git
cd Aria

python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

cd frontend
pnpm install
pnpm build            # builds the console into src\web\console
cd ..

cd app
pnpm install          # Electron 45, ~350 MB
pnpm pack:dir         # produces app\dist\win-unpacked\Aria.exe
cd ..
```

The runtime assets are intentionally **not** in the repository. Put them here:

| Path | What it is |
|---|---|
| `var\models\Qwen3.5-9B-Q4_K_M.gguf` | any chat GGUF; name it here or override `ARIA_LLM_MODEL` |
| `var\runtime\llama.cpp\llama-server.exe` | llama.cpp server build (CUDA build in this project) |
| `var\models\kokoro-v1.0.onnx` + `voices-isabella.npz` | Kokoro TTS |
| `var\models\sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8\` | parakeet ASR (`encoder/decoder/joiner.int8.onnx`) |
| `var\models\silero_vad.onnx` | voice activity detection |
| `var\models\fastembed\` | embedding cache, filled on first use |

Then:

```powershell
app\dist\win-unpacked\Aria.exe          # full stack: model + backend + console + tray
app\dist\win-unpacked\Aria.exe --fake   # no model: fake LLM/TTS/STT, good for frontend work
```

The console is a wall display by default (`ARIA_CONSOLE_DISPLAY=primary` gives a
normal window). `Ctrl+Space` opens the composer; `Esc` closes it; closing the
window hides it to the tray, and only the tray menu stops the stack.

Running the backend alone (useful while iterating on the console):

```powershell
.venv\Scripts\python.exe -m uvicorn src.backend.main:app --host 127.0.0.1 --port 8420
```

## Configuration

Everything is environment variables; there is no config file.

| Variable | Default | Meaning |
|---|---|---|
| `ARIA_LLM` | `fake` | `llama` for the real model, `fake` for the echo stub |
| `ARIA_LLM_URL` | `http://127.0.0.1:8080` | llama.cpp server |
| `ARIA_LLM_MODEL` | `local` | model name sent to the server |
| `ARIA_TTS` / `ARIA_STT` | `fake` | `kokoro` / `parakeet` for the real engines |
| `ARIA_CONSOLE_DISPLAY` | `auto` | `auto`, `primary`, or a display index |
| `ARIA_CONSOLE_WALL` / `ARIA_CONSOLE_TASKBAR` / `ARIA_CONSOLE_TOPMOST` | unset | window behaviour overrides |
| `ARIA_LAN_TOKEN` | unset | token required for non-loopback clients; loopback is always allowed |
| `ARIA_MDNS_REFRESH` | `5` | seconds between address re-checks for `aria.local`; `0` disables |
| `ARIA_SCOPE` | on | set `0` to turn the reasoning trace off |
| `ARIA_VAULT` | `var/vault` | Obsidian vault that mirrors memory as markdown |
| `ARIA_KEYS_FILE` | `var/keys.json` | optional API keys, loaded into the environment at startup |

Optional keys (`var/keys.json`, never committed) are only needed for the features
that use them: `TAVILY_API_KEY` for web search, `OPENWEATHER_KEY` for weather.
With no keys, those features degrade to silence instead of failing the turn.

## HTTP surface

| Route | Purpose |
|---|---|
| `POST /turn` | submit text; returns the route taken and the turn id |
| `GET /events` | SSE stream: `state`, `text.delta`, `text.done`, `speech.chunk` |
| `GET /state` | current session state (`idle` / `thinking` / `speaking`) |
| `GET /audio/{utterance}` | synthesized audio for one sentence |
| `POST /utterance/{id}/done` | playback acknowledgement |
| `GET /history`, `GET /timeline` | conversation replay and per-turn summaries |
| `GET /memories`, `/memories/search`, `/memories/{id}/chain` | inspect and audit memory |
| `GET /scope/state` | the reasoning trace used by the observer window |
| `WS /listen` | audio uplink for the always-listening path |
| `GET /health` | readiness |

## Repository layout

| Path | What lives there |
|---|---|
| `src/backend/` | FastAPI app: state, turns, memory, extraction, TTS/STT, trace |
| `src/web/` | console build output, plus the hand-written splash and trace panels |
| `frontend/` | React console source (Vite, Rive Halo) |
| `app/` | Electron shell: window, tray, hotkeys, supervisor, splash |
| `tests/` | backend tests (pytest) |
| `frontend/e2e/` | Playwright console tests and their throwaway backend |
| `tools/` | backup, restore, vault export, memory consolidation |
| `db/schema.sql` | the SQLite schema, comments included |
| `contracts/events.md` | the SSE / WebSocket event contract the console is written against |

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tests -q     # 396 backend tests
.venv\Scripts\python.exe verify.py              # schema self-check

cd frontend
pnpm test                                       # 28 unit tests
pnpm test:e2e                                   # 7 console tests (Playwright)
```

## Design notes

- **Memory, persona and the right to decide stay local.** The model is a local
  GGUF; there is no cloud fallback on the conversation path.
- **One identity.** Music and terminal modes were removed rather than grown: each
  of them rebuilt a second product inside the same shell.
- **Three states only** (`idle` / `thinking` / `speaking`). The five-state Halo is
  a rendering concern, not business state.
- **Numbers come from measurement.** Where a number appears in the source, it was
  measured on this machine, and the method is in the code next to it.
- **Comments carry constraints**, not history: why it must be this way, and what
  breaks otherwise. The history lives in git.

## Security and privacy

No credentials, databases, logs, recordings or personal memory are in this
repository; `var/` is ignored wholesale. Anything you configure through
`var/keys.json` stays on your machine. Non-loopback access to the backend is
denied unless you set `ARIA_LAN_TOKEN`.

## License

MIT — see [LICENSE](LICENSE).
