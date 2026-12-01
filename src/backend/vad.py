
from __future__ import annotations

import os
import pathlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
VAD_MODEL = pathlib.Path(os.environ.get(
    "ARIA_VAD_MODEL", str(ROOT / "var" / "models" / "silero_vad.onnx")))

SAMPLE_RATE = 16000
THRESHOLD = float(os.environ.get("ARIA_VAD_THRESHOLD", "0.5"))
MIN_SILENCE = float(os.environ.get("ARIA_VAD_MIN_SILENCE", "0.6"))
MIN_SPEECH = float(os.environ.get("ARIA_VAD_MIN_SPEECH", "0.35"))
MAX_SPEECH = float(os.environ.get("ARIA_VAD_MAX_SPEECH", "20.0"))
MIN_SEGMENT_SECONDS = 0.35
PREROLL_SECONDS = float(os.environ.get("ARIA_VAD_PREROLL", "0.3"))
HISTORY_SECONDS = 25.0


class VadSegmenter:

    def __init__(self, model_path: pathlib.Path = VAD_MODEL) -> None:
        import sherpa_onnx

        if not pathlib.Path(model_path).exists():
            raise FileNotFoundError(f"缺少 VAD 模型：{model_path}")
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(model_path)
        config.silero_vad.threshold = THRESHOLD
        config.silero_vad.min_silence_duration = MIN_SILENCE
        config.silero_vad.min_speech_duration = MIN_SPEECH
        config.silero_vad.max_speech_duration = MAX_SPEECH
        config.sample_rate = SAMPLE_RATE
        config.num_threads = 1
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
        self._fed = 0
        self._history = np.zeros(0, dtype=np.float32)
        self._history_start = 0

    @property
    def speech(self) -> bool:
        return bool(self._vad.is_speech_detected())

    def accept(self, pcm: bytes) -> list[tuple[np.ndarray, float]]:
        if not pcm:
            return []
        if len(pcm) % 2:
            pcm = pcm[:-1]
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        self._remember(audio)
        self._vad.accept_waveform(audio)
        return self._drain()

    def flush(self) -> list[tuple[np.ndarray, float]]:
        self._vad.flush()
        return self._drain()

    def reset(self) -> None:
        self._vad.reset()
        self._fed = 0
        self._history = np.zeros(0, dtype=np.float32)
        self._history_start = 0

    def _remember(self, audio: np.ndarray) -> None:
        self._fed += len(audio)
        self._history = np.concatenate([self._history, audio])
        limit = int(HISTORY_SECONDS * SAMPLE_RATE)
        if len(self._history) > limit:
            self._history = self._history[-limit:]
        self._history_start = self._fed - len(self._history)

    def _with_preroll(self, samples: np.ndarray, start: float) -> np.ndarray:
        extra = int(PREROLL_SECONDS * SAMPLE_RATE)
        if extra <= 0:
            return samples
        end = int(start)
        begin = max(self._history_start, end - extra)
        low = max(0, begin - self._history_start)
        high = min(len(self._history), end - self._history_start)
        if high <= low:
            return samples
        return np.concatenate([self._history[low:high], samples])

    def _drain(self) -> list[tuple[np.ndarray, float]]:
        out: list[tuple[np.ndarray, float]] = []
        while not self._vad.empty():
            segment = self._vad.front
            samples = np.asarray(segment.samples, dtype=np.float32)
            padded = self._with_preroll(samples, segment.start)
            out.append((padded, len(padded) / SAMPLE_RATE))
            self._vad.pop()
        return out


def segments_to_pcm(segments: list[tuple[np.ndarray, float]]) -> list[tuple[bytes, float]]:
    out: list[tuple[bytes, float]] = []
    for samples, seconds in segments:
        clipped = np.clip(samples, -1.0, 1.0)
        out.append(((clipped * 32767).astype("<i2").tobytes(), seconds))
    return out
