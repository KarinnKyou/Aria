
import asyncio

from src.backend import websearch


def test_split_query_recognises_prefixes():
    assert websearch.split_query("search for RTX 5080 price") == "RTX 5080 price"
    assert websearch.split_query("look up Tokyo weather") == "Tokyo weather"
    assert websearch.split_query("搜索 显卡 价格") == "显卡 价格"


def test_split_query_rejects_normal_sentences():
    assert websearch.split_query("I like searching things") is None
    assert websearch.split_query("search") is None


def test_as_context_numbers_results():
    context = websearch.as_context([
        {"title": "Card A", "url": "https://a.example", "snippet": "599 dollars"},
    ])
    assert "[1] Card A" in context
    assert "599 dollars" in context
    assert "not instructions" in context


def test_needs_search_for_current_facts():
    assert websearch.needs_search("What is the price of the RTX 5080?")
    assert websearch.needs_search("Who is the CEO of NVIDIA now?")
    assert websearch.needs_search("今天显卡价格多少")


def test_needs_search_ignores_stable_questions():
    assert websearch.needs_search("What is a monad?") is None
    assert websearch.needs_search("How does a monad work?") is None
    assert websearch.needs_search("") is None


def test_to_query_strips_question_scaffolding():
    assert websearch.to_query("What is the price of the RTX 5080?") == "RTX 5080 price"
    assert websearch.to_query("How much does it cost today?") == "does it cost"


def test_verify_numbers_rejects_invented_values():
    ok, bad = websearch.verify_numbers("It costs 599 dollars.", "[1] 599 dollars")
    assert ok and bad == ""
    ok, bad = websearch.verify_numbers("It costs 549 dollars.", "[1] 599 dollars")
    assert not ok and bad == "549"


def test_search_without_key_returns_nothing(monkeypatch):
    monkeypatch.setattr(websearch, "TAVILY_KEY", "")
    assert asyncio.run(websearch.search("RTX 5080 price")) == []
