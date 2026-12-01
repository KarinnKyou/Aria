
import numpy as np

from src.backend.db import connect
from src.backend.memory import MemoryLayer


class FakeEmbedder:

    def encode(self, texts):
        out = []
        for text in texts:
            lowered = text.lower()
            if "fruit" in lowered or "pineapple" in lowered:
                out.append([1.0, 0.0])
            elif "server" in lowered:
                out.append([0.0, 1.0])
            else:
                out.append([0.5, 0.5])
        return np.asarray(out, dtype=np.float32)


def _layer(tmp_path):
    conn = connect(tmp_path / "aria.db")
    return MemoryLayer(conn, embedder=FakeEmbedder())


def test_semantic_hit_without_keyword_overlap(tmp_path):
    layer = _layer(tmp_path)
    msg = layer.add_message("user", "I like fruit")
    layer.add_memory("Master likes fruit.", kind="fact", source_msg_id=msg)
    layer.add_memory("The server is down.", kind="fact", source_msg_id=msg)

    hits = layer.search("pineapple")
    assert hits[0]["content"] == "Master likes fruit."


def test_vectors_are_stored_on_write(tmp_path):
    layer = _layer(tmp_path)
    msg = layer.add_message("user", "I like fruit")
    mem_id = layer.add_memory("Master likes fruit.", kind="fact", source_msg_id=msg)
    assert layer.has_vector(mem_id)


def test_without_embedder_falls_back_to_bm25(tmp_path):
    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn)
    msg = layer.add_message("user", "I like fruit")
    layer.add_memory("Master likes fruit.", kind="fact", source_msg_id=msg)

    assert layer.search("fruit")[0]["content"] == "Master likes fruit."
    assert layer.search("pineapple") == []


class WideFakeEmbedder:

    def encode(self, texts):
        out = []
        for text in texts:
            lowered = text.lower()
            vector = np.zeros(384, dtype=np.float32)
            if "fruit" in lowered or "pineapple" in lowered:
                vector[0] = 1.0
            elif "server" in lowered:
                vector[1] = 1.0
            else:
                vector[2] = 1.0
            out.append(vector)
        return np.asarray(out, dtype=np.float32)


def test_sqlite_vec_path(tmp_path):
    pytest_ = __import__("pytest")
    pytest_.importorskip("sqlite_vec")
    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn, embedder=WideFakeEmbedder())
    msg = layer.add_message("user", "I like fruit")
    layer.add_memory("Master likes fruit.", kind="fact", source_msg_id=msg)
    layer.add_memory("The server is down.", kind="fact", source_msg_id=msg)

    assert conn.execute("select count(*) from vec_memories").fetchone()[0] >= 2
    hits = layer.search("pineapple")
    assert hits[0]["content"] == "Master likes fruit."
