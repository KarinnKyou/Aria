from datetime import datetime, timedelta, timezone

import json

import pytest

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from tools.consolidate_memory import (
    apply_proposals,
    build_proposals,
    check_decisions,
    normalize,
    render_sheet,
    verify_evidence,
)

NOW = datetime(2026, 11, 22, 15, 0, tzinfo=timezone.utc)


def memory(mem_id, content, kind="fact", **over):
    row = {
        "id": mem_id,
        "kind": kind,
        "content": content,
        "salience": 0.5,
        "confidence": 0.8,
        "confirmed_by_user": 0,
        "status": "active",
        "created_at": (NOW - timedelta(days=1)).isoformat(),
        "valid_to": None,
        "access_count": 1,
    }
    row.update(over)
    return row


def test_normalize_ignores_case_space_and_trailing_punctuation():
    assert normalize("The HDD  is a 4TB Seagate.") == "the hdd is a 4tb seagate"
    assert normalize("the hdd is a 4TB Seagate") == normalize(
        "The HDD is a 4TB Seagate.")


def test_duplicate_facts_merge_and_keep_the_oldest():
    rows = [
        memory("mem_new", "The hdd is a 4TB Seagate."),
        memory("mem_old", "the hdd is a 4TB Seagate"),
    ]
    rows[0]["created_at"] = (NOW - timedelta(days=1)).isoformat()
    rows[1]["created_at"] = (NOW - timedelta(days=9)).isoformat()

    proposals = build_proposals(rows, NOW)

    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal["action"] == "merge"
    assert proposal["rule"] == "duplicate_content"
    assert proposal["keep"] == "mem_old"
    assert sorted(proposal["memory_ids"]) == ["mem_new", "mem_old"]


def test_user_confirmed_memory_wins_over_newer_and_higher_confidence():
    rows = [
        memory("mem_auto", "the hdd is a 4TB Seagate", confidence=0.95),
        memory("mem_user", "The HDD is a 4TB Seagate.", confirmed_by_user=1),
    ]
    proposals = build_proposals(rows, NOW)
    assert proposals[0]["keep"] == "mem_user"


def test_episodes_are_never_merged():
    rows = [
        memory("ep_a", "Master said: Hello / Aria answered: Master, I am here.",
               kind="episode"),
        memory("ep_b", "Master said: Hello / Aria answered: Master, I am here.",
               kind="episode"),
    ]
    assert build_proposals(rows, NOW) == []


def test_expired_memory_is_archived():
    rows = [memory("mem_x", "the lease ends in June",
                   valid_to=(NOW - timedelta(days=2)).isoformat())]
    proposals = build_proposals(rows, NOW)
    assert [p["rule"] for p in proposals] == ["valid_to_passed"]
    assert proposals[0]["action"] == "archive"
    assert proposals[0]["memory_ids"] == ["mem_x"]


def test_stale_untouched_memory_is_archived():
    rows = [memory("mem_x", "a vague thing I said once", salience=0.1,
                   access_count=0, created_at=(NOW - timedelta(days=200)).isoformat())]
    proposals = build_proposals(rows, NOW, stale_days=90)
    assert [p["rule"] for p in proposals] == ["stale_untouched"]


def test_stale_rule_respects_confirmation_and_access():
    old = (NOW - timedelta(days=200)).isoformat()
    rows = [
        memory("mem_confirmed", "a", salience=0.1, access_count=0,
               confirmed_by_user=1, created_at=old),
        memory("mem_used", "b", salience=0.1, access_count=5, created_at=old),
        memory("mem_salient", "c", salience=0.9, access_count=0, created_at=old),
    ]
    assert build_proposals(rows, NOW) == []


def test_proposal_ids_are_stable_and_ordered():
    rows = [
        memory("mem_1", "alpha", valid_to=(NOW - timedelta(days=1)).isoformat()),
        memory("mem_2", "beta", valid_to=(NOW - timedelta(days=1)).isoformat()),
    ]
    ids = [p["id"] for p in build_proposals(rows, NOW)]
    assert ids == ["p_0001", "p_0002"]


def test_evidence_that_is_not_in_the_source_is_dropped():
    rows = [memory("mem_a", "the hdd is a 4TB Seagate"),
            memory("mem_b", "The HDD is a 4TB Seagate.")]
    proposals = build_proposals(rows, NOW)
    contents = {"mem_a": "the hdd is a 4TB Seagate",
                "mem_b": "The HDD is a 4TB Seagate."}

    kept, dropped = verify_evidence(proposals, contents)
    assert kept and not dropped

    forged = [dict(proposals[0], evidence=[
        {"memory_id": "mem_a", "quote": "the hdd is a 8TB Seagate"}])]
    kept, dropped = verify_evidence(forged, contents)
    assert not kept
    assert "引文不在原文里" in dropped[0]


def test_review_sheet_lists_every_proposal_and_a_decision_skeleton():
    rows = [memory("mem_a", "the hdd is a 4TB Seagate"),
            memory("mem_b", "The HDD is a 4TB Seagate.")]
    proposals = build_proposals(rows, NOW)
    contents = {r["id"]: r["content"] for r in rows}
    meta = {"generated_at": NOW.isoformat(), "source": "rules@1",
            "db": "var/aria.db"}

    sheet = render_sheet(proposals, meta, contents)

    assert proposals[0]["id"] in sheet
    assert "the hdd is a 4TB Seagate" in sheet
    assert '"decisions"' in sheet


def test_review_sheet_says_nothing_when_there_is_nothing(tmp_path):
    meta = {"generated_at": NOW.isoformat(), "source": "rules@1",
            "db": "var/aria.db"}
    sheet = render_sheet([], meta, {})
    assert "没有候选" in sheet


def _decisions(tmp_path, payload):
    import json
    path = tmp_path / "decisions.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_check_decisions_accepts_known_ids(tmp_path):
    proposals = [{"id": "p_0001"}, {"id": "p_0002"}]
    path = _decisions(tmp_path, {"version": 1, "decisions": {
        "p_0001": "accept", "p_0002": "reject"}})
    assert check_decisions(path, proposals) == 0


def test_check_decisions_rejects_unknown_ids_and_values(tmp_path):
    proposals = [{"id": "p_0001"}]
    assert check_decisions(
        _decisions(tmp_path, {"decisions": {"p_9999": "accept"}}), proposals) == 1
    assert check_decisions(
        _decisions(tmp_path, {"decisions": {"p_0001": "maybe"}}), proposals) == 1


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


def _proposal_files(tmp_path, db_path, proposals, keep=None):
    doc = {
        "version": 1,
        "generated_at": NOW.isoformat(),
        "source": "rules@1",
        "db": f"{db_path.parent.name}/{db_path.name}",
        "proposals": proposals,
    }
    path = tmp_path / "x.proposals.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def _status(layer, mem_id):
    return layer.conn.execute(
        "select status, supersedes_id from memories where id = ?", (mem_id,)
    ).fetchone()


def _seed(layer, mem_id, content, kind="fact"):
    """Seed a memory row directly, bypassing add_memory's cross-turn de-duplication.

    Consolidation proposals face **historical duplicates already in the database**, so the
    test has to start from that state; going through add_memory would let the new
    de-duplication merge the second row and the cleanup itself would go untested.
    """
    layer.conn.execute(
        "insert into memories(id, kind, content, lang, confidence, confirmed_by_user, "
        "status, salience, sensitivity, created_at) "
        "values(?,?,?,'en',0.8,1,'active',0.5,'personal','2026-11-22T00:00:00Z')",
        (mem_id, kind, content))
    layer.conn.commit()


def test_apply_merge_supersedes_and_records_consolidation_actor(tmp_path, layer):
    a, b = "mem_aaa", "mem_bbb"
    _seed(layer, a, "the hdd is a 4TB Seagate")
    _seed(layer, b, "The HDD is a 4TB Seagate.")
    db_path = tmp_path / "aria.db"
    proposals = _proposal_files(tmp_path, db_path, [{
        "id": "p_0001", "action": "merge", "rule": "duplicate_content",
        "memory_ids": [a, b], "keep": a,
        "evidence": [{"memory_id": a, "quote": "the hdd is a 4TB Seagate"},
                     {"memory_id": b, "quote": "The HDD is a 4TB Seagate."}],
        "reason": "同文",
    }])
    decisions = _decisions(tmp_path, {"version": 1, "decisions": {"p_0001": "accept"}})

    code = apply_proposals(db_path, proposals, decisions, tmp_path / "snapshots")

    assert code == 0
    assert _status(layer, a)["status"] == "active"
    assert _status(layer, b)["status"] == "superseded"
    assert _status(layer, a)["supersedes_id"] == b
    event = layer.conn.execute(
        "select actor from memory_events where action = 'supersede'").fetchone()
    assert event["actor"] == "consolidation"
    assert list((tmp_path / "snapshots").iterdir()), "回写前必须留下快照"


def test_apply_archive_marks_archived(tmp_path, layer):
    mem = layer.add_memory("an old fact", confirmed_by_user=True)
    db_path = tmp_path / "aria.db"
    proposals = _proposal_files(tmp_path, db_path, [{
        "id": "p_0001", "action": "archive", "rule": "valid_to_passed",
        "memory_ids": [mem], "keep": None,
        "evidence": [{"memory_id": mem, "quote": "an old fact"}],
        "reason": "过期",
    }])
    decisions = _decisions(tmp_path, {"decisions": {"p_0001": "accept"}})

    assert apply_proposals(db_path, proposals, decisions,
                           tmp_path / "snapshots") == 0
    assert _status(layer, mem)["status"] == "archived"


def test_apply_leaves_rejected_and_unreviewed_alone(tmp_path, layer):
    mem = layer.add_memory("an old fact", confirmed_by_user=True)
    db_path = tmp_path / "aria.db"
    proposals = _proposal_files(tmp_path, db_path, [{
        "id": "p_0001", "action": "archive", "rule": "valid_to_passed",
        "memory_ids": [mem], "keep": None,
        "evidence": [{"memory_id": mem, "quote": "an old fact"}],
        "reason": "过期",
    }])
    decisions = _decisions(tmp_path, {"decisions": {"p_0001": "reject"}})

    assert apply_proposals(db_path, proposals, decisions,
                           tmp_path / "snapshots") == 0
    assert _status(layer, mem)["status"] == "active"


def test_apply_refuses_proposals_aimed_at_another_db(tmp_path, layer):
    mem = layer.add_memory("an old fact", confirmed_by_user=True)
    db_path = tmp_path / "aria.db"
    doc = {
        "version": 1, "generated_at": NOW.isoformat(), "source": "rules@1",
        "db": "somewhere/else.db",
        "proposals": [{
            "id": "p_0001", "action": "archive", "rule": "valid_to_passed",
            "memory_ids": [mem], "keep": None,
            "evidence": [{"memory_id": mem, "quote": "an old fact"}],
            "reason": "过期",
        }],
    }
    proposals = tmp_path / "x.proposals.json"
    proposals.write_text(json.dumps(doc), encoding="utf-8")
    decisions = _decisions(tmp_path, {"decisions": {"p_0001": "accept"}})

    assert apply_proposals(db_path, proposals, decisions,
                           tmp_path / "snapshots") == 1
    assert _status(layer, mem)["status"] == "active"


def test_apply_drops_proposals_whose_evidence_is_forged(tmp_path, layer):
    mem = layer.add_memory("an old fact", confirmed_by_user=True)
    db_path = tmp_path / "aria.db"
    proposals = _proposal_files(tmp_path, db_path, [{
        "id": "p_0001", "action": "archive", "rule": "valid_to_passed",
        "memory_ids": [mem], "keep": None,
        "evidence": [{"memory_id": mem, "quote": "这句原文里根本没有"}],
        "reason": "过期",
    }])
    decisions = _decisions(tmp_path, {"decisions": {"p_0001": "accept"}})

    assert apply_proposals(db_path, proposals, decisions,
                           tmp_path / "snapshots") == 0
    assert _status(layer, mem)["status"] == "active"




def _row(mem_id, content, kind="fact", subject=None):
    return {"id": mem_id, "content": content, "kind": kind,
            "subject": subject, "salience": 0.5, "confidence": 0.6,
            "confirmed_by_user": 0, "status": "active",
            "created_at": "2026-11-20T00:00:00Z", "valid_to": None,
            "access_count": 1}


def test_semantic_batches_group_by_kind_and_subject():
    from tools import consolidate_memory as tool

    rows = [_row("a", "one", subject="user"),
            _row("b", "two", subject="user"),
            _row("c", "three", subject="hdd"),
            _row("d", "an event", kind="episode")]

    batches = tool.semantic_batches(rows)

    flat = [[m["id"] for m in batch] for batch in batches]
    assert ["a", "b"] in flat
    assert ["c"] in flat
    assert not any("d" in batch for batch in flat)


def test_semantic_batches_split_on_the_token_budget():
    from tools import consolidate_memory as tool

    rows = [_row(f"m{i}", "x" * 400, subject="user") for i in range(6)]
    batches = tool.semantic_batches(rows, batch_tokens=300)
    assert len(batches) > 1
    assert sorted(m["id"] for batch in batches for m in batch) == [f"m{i}" for i in range(6)]


def test_semantic_proposals_follow_the_contract(monkeypatch):
    from tools import consolidate_memory as tool

    rows = [_row("mem_a", "The user likes tea."),
            _row("mem_b", "Master enjoys tea.")]

    def fake_ask(messages, *, key, model, timeout=40.0):
        return {"groups": [{
            "memory_ids": ["mem_a", "mem_b"], "keep": "mem_a",
            "evidence": [
                {"memory_id": "mem_a", "quote": "The user likes tea."},
                {"memory_id": "mem_b", "quote": "Master enjoys tea."},
            ],
            "because": "两者都在说喜欢茶",
        }]}

    monkeypatch.setattr(tool, "ask_groq", fake_ask)
    proposals = tool.semantic_proposals(rows, key="k", model="m")

    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal["action"] == "merge"
    assert proposal["keep"] == "mem_a"
    assert proposal["rule"] == "semantic:m"
    contents = {row["id"]: row["content"] for row in rows}
    kept, dropped = tool.verify_evidence(proposals, contents)
    assert kept and not dropped


def test_semantic_rejects_a_forged_quote(monkeypatch):
    from tools import consolidate_memory as tool

    rows = [_row("mem_a", "The user likes tea."),
            _row("mem_b", "Master enjoys tea.")]

    def fake_ask(messages, *, key, model, timeout=40.0):
        return {"groups": [{
            "memory_ids": ["mem_a", "mem_b"], "keep": "mem_a",
            "evidence": [{"memory_id": "mem_a", "quote": "用户喜欢咖啡"}],
            "because": "编的",
        }]}

    monkeypatch.setattr(tool, "ask_groq", fake_ask)
    proposals = tool.semantic_proposals(rows, key="k", model="m")
    contents = {row["id"]: row["content"] for row in rows}

    kept, dropped = tool.verify_evidence(proposals, contents)

    assert not kept
    assert "引文不在原文里" in dropped[0]


def test_semantic_ignores_malformed_groups(monkeypatch):
    from tools import consolidate_memory as tool

    rows = [_row("mem_a", "a"), _row("mem_b", "b")]

    def fake_ask(messages, *, key, model, timeout=40.0):
        return {"groups": [
            {"memory_ids": ["mem_a"], "keep": "mem_a"},
            {"memory_ids": ["mem_a", "mem_b"], "keep": "mem_zzz"},
            {"memory_ids": ["mem_a", "mem_unknown"], "keep": "mem_a"},
            "not a dict",
        ]}

    monkeypatch.setattr(tool, "ask_groq", fake_ask)
    assert tool.semantic_proposals(rows, key="k", model="m") == []


def test_semantic_survives_a_failed_request(monkeypatch):
    from tools import consolidate_memory as tool

    rows = [_row("mem_a", "a"), _row("mem_b", "b")]
    monkeypatch.setattr(tool, "ask_groq", lambda *a, **k: None)
    assert tool.semantic_proposals(rows, key="k", model="m") == []

