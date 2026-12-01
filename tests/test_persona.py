import asyncio

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from src.backend.prompts import compose


def test_persona_state_roundtrip(tmp_path):
    layer = MemoryLayer(connect(tmp_path / "aria.db"))
    assert layer.get_persona()["mood"] == ""

    layer.set_persona(mood="calm", relationship="familiar")
    state = layer.get_persona()
    assert state["mood"] == "calm"
    assert state["relationship"] == "familiar"
    assert state["updated_at"]

    layer.set_persona(mood="tired")
    state = layer.get_persona()
    assert state["mood"] == "tired"
    assert state["relationship"] == "familiar"


def test_scene_is_injected_into_system_prompt(tmp_path):
    layer = MemoryLayer(connect(tmp_path / "aria.db"))
    layer.set_persona(mood="calm", relationship="familiar")

    messages = compose("base", "", [], "hello", scene_text="- mood: calm")
    system = messages[0]["content"]
    assert "Current scene" in system
    assert "mood: calm" in system


def test_no_scene_means_no_header():
    messages = compose("base", "", [], "hello")
    assert "Current scene" not in messages[0]["content"]
