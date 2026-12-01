
from __future__ import annotations

import io
import os
import pathlib
import re
import time
import wave

ROOT = pathlib.Path(__file__).resolve().parents[2]
AUDIO_DIR = pathlib.Path(os.environ.get("ARIA_AUDIO_DIR", str(ROOT / "var" / "audio")))
KOKORO_MODEL = ROOT / "var" / "models" / "kokoro-v1.0.onnx"
KOKORO_VOICES = ROOT / "var" / "models" / "voices-isabella.npz"

SAMPLE_RATE = 24000
DEFAULT_MS_PER_CHAR = int(os.environ.get("ARIA_TTS_MS_PER_CHAR", "60"))
MIN_MS = 300

VOICE_ID = "kokoro.bf_isabella"
VOICE_KEY = "bf_isabella"
VOICE_LANG = "en-gb"

UTTERANCE_ID = re.compile(r"^utt_[0-9a-z_]+$")

SPEECH_ALIASES = (
    (re.compile(r"\bAria('s)?\b"), r"Areeah\1"),
)


def speakable(text: str) -> str:
    for pattern, replacement in SPEECH_ALIASES:
        text = pattern.sub(replacement, text)
    return text

DEFAULT_AUDIO_KEEP_DAYS = float(os.environ.get("ARIA_AUDIO_KEEP_DAYS", "3"))

SENTENCE = re.compile(r"[^.!?]+[.!?]*")


def prune_audio(folder: pathlib.Path = AUDIO_DIR,
                keep_days: float = DEFAULT_AUDIO_KEEP_DAYS,
                now: float | None = None) -> dict:
    root = pathlib.Path(folder)
    if not root.exists():
        return {"deleted": 0, "bytes": 0}

    cutoff = (time.time() if now is None else now) - keep_days * 86400
    deleted = 0
    freed = 0
    for path in root.glob("*.wav"):
        if not UTTERANCE_ID.match(path.stem):
            continue
        try:
            stat = path.stat()
            if stat.st_mtime >= cutoff:
                continue
            freed += stat.st_size
            path.unlink()
            deleted += 1
        except OSError:
            continue
    return {"deleted": deleted, "bytes": freed}


def split_sentences(text: str) -> list[str]:
    parts = SENTENCE.findall(text)
    return [part.strip() for part in parts if part.strip()]


def _silence(duration_ms: int) -> bytes:
    frames = int(SAMPLE_RATE * duration_ms / 1000)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


class FakeTTS:
    def __init__(self, out_dir: pathlib.Path = AUDIO_DIR,
                 ms_per_char: int | None = None) -> None:
        self.out_dir = out_dir
        self.ms_per_char = DEFAULT_MS_PER_CHAR if ms_per_char is None else ms_per_char
        self.out_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def split(text: str) -> list[str]:
        return split_sentences(text)

    def duration_ms(self, sentence: str) -> int:
        return max(MIN_MS, len(sentence) * self.ms_per_char)

    def path(self, utterance_id: str) -> pathlib.Path | None:
        if not UTTERANCE_ID.match(utterance_id):
            return None
        target = self.out_dir / f"{utterance_id}.wav"
        return target if target.exists() else None

    def synth(self, utterance_id: str, sentence: str) -> tuple[str, int]:
        duration = self.duration_ms(sentence)
        target = self.out_dir / f"{utterance_id}.wav"
        target.write_bytes(_silence(duration))
        return f"/audio/{utterance_id}", duration


class KokoroTTS:

    def __init__(self, out_dir: pathlib.Path = AUDIO_DIR,
                 model_path: pathlib.Path = KOKORO_MODEL,
                 voices_path: pathlib.Path = KOKORO_VOICES,
                 voice: str = VOICE_KEY, lang: str = VOICE_LANG,
                 speed: float = 1.0) -> None:
        self.out_dir = out_dir
        self.model_path = pathlib.Path(model_path)
        self.voices_path = pathlib.Path(voices_path)
        self.voice = voice
        self.lang = lang
        self.speed = speed
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._engine = None

    @staticmethod
    def split(text: str) -> list[str]:
        return split_sentences(text)

    def engine(self):
        if self._engine is None:
            if not self.model_path.exists():
                raise FileNotFoundError(f"缺少模型：{self.model_path}")
            from kokoro_onnx import Kokoro

            self._engine = Kokoro(str(self.model_path), str(self.voices_path))
        return self._engine

    def path(self, utterance_id: str) -> pathlib.Path | None:
        if not UTTERANCE_ID.match(utterance_id):
            return None
        target = self.out_dir / f"{utterance_id}.wav"
        return target if target.exists() else None

    def synth(self, utterance_id: str, sentence: str) -> tuple[str, int]:
        import soundfile as sf

        samples, rate = self.engine().create(
            speakable(sentence), voice=self.voice, speed=self.speed, lang=self.lang
        )
        target = self.out_dir / f"{utterance_id}.wav"
        sf.write(str(target), samples, rate, subtype="PCM_16")
        duration = int(round(1000 * len(samples) / rate))
        return f"/audio/{utterance_id}", duration

    def warmup(self) -> None:
        self.engine().create("Warming up.", voice=self.voice,
                             speed=self.speed, lang=self.lang)
