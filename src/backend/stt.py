
from __future__ import annotations

import math
import os
import pathlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODEL_ROOT = pathlib.Path(os.environ.get(
    "ARIA_STT_MODEL_ROOT", str(ROOT / "var" / "models" / "whisper")))
MODEL_SIZE = os.environ.get("ARIA_STT_MODEL", "base.en")
PARAKEET_DIR = pathlib.Path(os.environ.get(
    "ARIA_PARAKEET_DIR",
    str(ROOT / "var" / "models" / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8")))

SAMPLE_RATE = 16000
MIN_SECONDS = 0.3
MAX_SECONDS = 60.0


class STTError(ValueError):
    pass


def pcm_to_float(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    if not pcm:
        raise STTError("空音频")
    if len(pcm) % 2:
        raise STTError("PCM 字节数必须是偶数")
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if sample_rate != SAMPLE_RATE:
        if sample_rate <= 0:
            raise STTError(f"非法采样率：{sample_rate}")
        n = int(round(len(audio) * SAMPLE_RATE / sample_rate))
        if n <= 1:
            raise STTError("音频太短")
        audio = np.interp(
            np.linspace(0.0, 1.0, n), np.linspace(0.0, 1.0, len(audio)), audio
        ).astype(np.float32)
    seconds = len(audio) / SAMPLE_RATE
    if seconds < MIN_SECONDS:
        raise STTError(f"录音太短（{seconds:.2f} 秒）")
    if seconds > MAX_SECONDS:
        raise STTError(f"录音太长（{seconds:.1f} 秒）")
    return audio


class FakeSTT:

    def __init__(self, text: str = "This is a voice input test.") -> None:
        self.text = text

    def warmup(self) -> None:
        return None

    def transcribe(self, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> dict:
        audio = pcm_to_float(pcm, sample_rate)
        return {
            "text": self.text,
            "confidence": 0.99,
            "duration_ms": int(round(len(audio) / SAMPLE_RATE * 1000)),
        }


class WhisperSTT:

    def __init__(self, model_size: str = MODEL_SIZE,
                 download_root: pathlib.Path = MODEL_ROOT) -> None:
        self.model_size = model_size
        self.download_root = pathlib.Path(download_root)
        self._model = None

    def engine(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
                download_root=str(self.download_root),
            )
        return self._model

    def warmup(self) -> None:
        self.engine()

    def transcribe(self, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> dict:
        audio = pcm_to_float(pcm, sample_rate)
        try:
            segments, _info = self.engine().transcribe(
                audio, language="en", beam_size=5, vad_filter=False
            )
            segs = list(segments)
        except Exception as exc:  # noqa: BLE001
            raise STTError(f"转写失败：{exc}") from exc

        text = " ".join(seg.text.strip() for seg in segs).strip()
        logprob = min((seg.avg_logprob for seg in segs), default=-10.0)
        confidence = 0.0 if not text else max(0.0, min(1.0, math.exp(logprob)))
        return {
            "text": text,
            "confidence": round(confidence, 3),
            "duration_ms": int(round(len(audio) / SAMPLE_RATE * 1000)),
        }


class ParakeetSTT:

    def __init__(self, model_dir: pathlib.Path = PARAKEET_DIR,
                 num_threads: int = 4) -> None:
        self.model_dir = pathlib.Path(model_dir)
        self.num_threads = num_threads
        self._recognizer = None

    def engine(self):
        if self._recognizer is None:
            import sherpa_onnx

            model = self.model_dir
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(model / "encoder.int8.onnx"),
                decoder=str(model / "decoder.int8.onnx"),
                joiner=str(model / "joiner.int8.onnx"),
                tokens=str(model / "tokens.txt"),
                num_threads=self.num_threads,
                sample_rate=SAMPLE_RATE,
                model_type="nemo_transducer",
                provider="cpu",
            )
        return self._recognizer

    def warmup(self) -> None:
        self.engine()

    def transcribe(self, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> dict:
        audio = pcm_to_float(pcm, sample_rate)
        try:
            recognizer = self.engine()
            stream = recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, audio)
            recognizer.decode_stream(stream)
            result = stream.result
        except Exception as exc:  # noqa: BLE001
            raise STTError(f"转写失败：{exc}") from exc

        text = str(result.text or "").strip()
        logs = [float(value) for value in (getattr(result, "ys_log_probs", None) or [])]
        confidence = 0.0
        if text and logs:
            confidence = max(0.0, min(1.0, math.exp(sum(logs) / len(logs))))
        return {
            "text": text,
            "confidence": round(confidence, 3),
            "duration_ms": int(round(len(audio) / SAMPLE_RATE * 1000)),
        }
