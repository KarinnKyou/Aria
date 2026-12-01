
from __future__ import annotations

import os
import pathlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODEL_NAME = "BAAI/bge-small-en-v1.5"
CACHE = pathlib.Path(os.environ.get(
    "ARIA_EMBED_CACHE", str(ROOT / "var" / "models" / "fastembed")))
ENABLED = os.environ.get("ARIA_EMBED", "1") != "0"


class Embedder:
    def __init__(self, model_name: str = MODEL_NAME,
                 cache_dir: pathlib.Path = CACHE) -> None:
        self.model_name = model_name
        self.cache_dir = pathlib.Path(cache_dir)
        self._model = None
        self._failed = False

    def _load(self):
        if self._model is not None or self._failed:
            return self._model
        if not ENABLED:
            self._failed = True
            return None
        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.model_name,
                                        cache_dir=str(self.cache_dir))
        except Exception:  # noqa: BLE001
            self._failed = True
        return self._model

    def available(self) -> bool:
        return self._load() is not None

    def encode(self, texts: list[str]) -> np.ndarray | None:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        model = self._load()
        if model is None:
            return None
        try:
            out = np.asarray(list(model.embed(list(texts))), dtype=np.float32)
        except Exception:  # noqa: BLE001
            return None
        if out.ndim != 2 or out.shape[0] != len(texts):
            return None
        return out
