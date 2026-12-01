import json
import os

from src.backend import keys


def _write(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_file_fills_missing_keys(monkeypatch, tmp_path):
    path = _write(tmp_path / "keys.json", {"ARIA_TAVILY_KEY": "from-file"})
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    monkeypatch.delenv("ARIA_TAVILY_KEY", raising=False)

    loaded = keys.load_keys(force=True)

    assert "ARIA_TAVILY_KEY" in loaded
    assert os.environ["ARIA_TAVILY_KEY"] == "from-file"


def test_environment_wins_over_file(monkeypatch, tmp_path):
    path = _write(tmp_path / "keys.json", {"ARIA_TAVILY_KEY": "from-file"})
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    monkeypatch.setenv("ARIA_TAVILY_KEY", "from-env")

    loaded = keys.load_keys(force=True)

    assert "ARIA_TAVILY_KEY" not in loaded
    assert os.environ["ARIA_TAVILY_KEY"] == "from-env"


def test_missing_file_is_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("ARIA_KEYS_FILE", str(tmp_path / "nope.json"))
    assert keys.load_keys(force=True) == []


def test_malformed_file_is_not_an_error(monkeypatch, tmp_path):
    path = tmp_path / "keys.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    assert keys.load_keys(force=True) == []


def test_unknown_names_are_ignored(monkeypatch, tmp_path):
    path = _write(tmp_path / "keys.json", {"ARIA_TYPO_KEY": "x"})
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    monkeypatch.delenv("ARIA_TYPO_KEY", raising=False)

    keys.load_keys(force=True)

    assert "ARIA_TYPO_KEY" not in os.environ


def test_empty_and_non_string_values_are_skipped(monkeypatch, tmp_path):
    path = _write(tmp_path / "keys.json",
                  {"ARIA_TAVILY_KEY": "   ", "ARIA_GROQ_KEY": 42})
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    monkeypatch.delenv("ARIA_TAVILY_KEY", raising=False)
    monkeypatch.delenv("ARIA_GROQ_KEY", raising=False)

    assert keys.load_keys(force=True) == []
    assert "ARIA_TAVILY_KEY" not in os.environ
    assert "ARIA_GROQ_KEY" not in os.environ


def test_second_call_is_a_no_op(monkeypatch, tmp_path):
    path = _write(tmp_path / "keys.json", {"ARIA_TAVILY_KEY": "from-file"})
    monkeypatch.setenv("ARIA_KEYS_FILE", str(path))
    monkeypatch.delenv("ARIA_TAVILY_KEY", raising=False)

    assert keys.load_keys(force=True) == ["ARIA_TAVILY_KEY"]
    assert keys.load_keys() == []

