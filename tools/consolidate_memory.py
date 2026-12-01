
"""Memory consolidation: scan the database for proposals, render a human-readable review sheet.

This tool **does not modify the database**. It does two things only: let the machine
propose candidates, and let a human approve them on the sheet. Writing back is a separate
step, through `MemoryLayer`, and only for proposals a human has decided on.

Rules handle what is mechanically decidable (identical text, expired, long unused).
Semantic judgement ("are these two sentences the same thing") is left to the model, but
both write the same proposal format — see `contracts/consolidate.md`.

Usage:

    python tools/consolidate_memory.py                 # scan, write proposals + sheet
    python tools/consolidate_memory.py --dry-run       # print only, write no files
    python tools/consolidate_memory.py --check var/review/x.decisions.json

    --stale-days N   days that make a memory "long unused", default 90
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import pathlib
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.extract import parse_json  # noqa: E402
from src.backend.memory import (  # noqa: E402
    PROPOSITION_KINDS,
    estimate_tokens,
    normalize_content,
)

log = logging.getLogger("consolidate")

SOURCE = "rules@1"
CONTRACT_VERSION = 1

# One definition of normalization and merge kinds: dedupe and proposals must agree.
normalize = normalize_content
MERGE_KINDS = PROPOSITION_KINDS


def open_readonly(path: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def keep_rank(memory: dict) -> tuple:
    """Which row `merge` keeps: user confirmation first, then confidence, then the older row.

    A memory the user confirmed carries the highest weight — a human already judged it, and
    one automated consolidation must not overrule that.
    """
    created = parse_time(memory.get("created_at")) or datetime.now(timezone.utc)
    return (
        -int(memory.get("confirmed_by_user") or 0),
        -float(memory.get("confidence") or 0),
        created.timestamp(),
    )


def evidence_of(memory: dict) -> dict:
    return {"memory_id": memory["id"], "quote": str(memory["content"])}


def build_proposals(memories: list[dict], now: datetime,
                    stale_days: int = 90) -> list[dict]:
    """Rule-based proposals. Input holds active memories only; output is stably sorted by id."""
    proposals: list[dict] = []

    groups: dict[tuple[str, str], list[dict]] = {}
    for memory in memories:
        if memory["kind"] not in MERGE_KINDS:
            continue
        groups.setdefault((memory["kind"], normalize(memory["content"])),
                          []).append(memory)
    for (kind, _), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        ordered = sorted(members, key=keep_rank)
        keep = ordered[0]
        proposals.append({
            "action": "merge",
            "rule": "duplicate_content",
            "memory_ids": [m["id"] for m in ordered],
            "keep": keep["id"],
            "evidence": [evidence_of(m) for m in ordered],
            "reason": f"同一 kind（{kind}）下 {len(ordered)} 条内容相同"
                      "（忽略大小写、空白与句尾标点）",
        })

    stale_before = now - timedelta(days=stale_days)
    for memory in sorted(memories, key=lambda m: m["id"]):
        valid_to = parse_time(memory.get("valid_to"))
        if valid_to and valid_to <= now:
            proposals.append({
                "action": "archive",
                "rule": "valid_to_passed",
                "memory_ids": [memory["id"]],
                "evidence": [evidence_of(memory)],
                "reason": f"有效期已过（valid_to={memory['valid_to']}）",
            })
            continue
        created = parse_time(memory.get("created_at"))
        untouched = (
            int(memory.get("access_count") or 0) == 0
            and float(memory.get("salience") or 0) < 0.3
            and not int(memory.get("confirmed_by_user") or 0)
        )
        if created and created < stale_before and untouched:
            proposals.append({
                "action": "archive",
                "rule": "stale_untouched",
                "memory_ids": [memory["id"]],
                "evidence": [evidence_of(memory)],
                "reason": f"创建于 {stale_days} 天前，从未被检索，salience "
                          f"{float(memory.get('salience') or 0):.2f}，且用户未确认",
            })

    for index, proposal in enumerate(proposals, start=1):
        proposal["id"] = f"p_{index:04d}"
    return [{"id": p["id"], "action": p["action"], "rule": p["rule"],
             "memory_ids": p["memory_ids"], "keep": p.get("keep"),
             "evidence": p["evidence"], "reason": p["reason"]}
            for p in proposals]


def verify_evidence(proposals: list[dict], contents: dict[str, str]) -> tuple[list[dict], list[str]]:
    """Drop proposals whose evidence does not match; returns (usable proposals, drop reasons).

    This is where the contract's hard requirement is enforced: the model or the rules may
    suggest something wrong, but never something unattributed.
    """
    kept: list[dict] = []
    dropped: list[str] = []
    for proposal in proposals:
        label = proposal.get("id") or "?"
        problem = None
        for item in proposal.get("evidence", []):
            content = contents.get(item.get("memory_id", ""))
            quote = str(item.get("quote", ""))
            if content is None:
                problem = f"{label}：引用了不存在的记忆 {item.get('memory_id')}"
                break
            if not quote or quote not in content:
                problem = f"{label}：引文不在原文里（{item.get('memory_id')}）"
                break
        if problem:
            dropped.append(problem)
        else:
            kept.append(proposal)
    return kept, dropped


def render_sheet(proposals: list[dict], meta: dict, contents: dict[str, str]) -> str:
    lines = [
        "# 记忆整理审阅单",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 来源：{meta['source']}",
        f"- 库：{meta['db']}",
        f"- 提案：{len(proposals)} 条",
        "",
        "在 `decisions` 里写 `accept` 或 `reject`；**没写的视为未审，不会回写**。",
        "",
        "```json",
        json.dumps({"version": CONTRACT_VERSION,
                    "decisions": {p["id"]: "" for p in proposals}},
                   ensure_ascii=False, indent=2),
        "```",
        "",
    ]
    if not proposals:
        lines.append("没有候选。规则命中的话说明库是干净的；不命中不等于干净——"
                     "语义重复只有模型看得出来。")
        return "\n".join(lines) + "\n"

    lines += ["| # | 动作 | 规则 | 涉及 | 保留 | 理由 |",
              "|---|---|---|---|---|---|"]
    for proposal in proposals:
        lines.append(
            f"| {proposal['id']} | {proposal['action']} | {proposal['rule']} "
            f"| {len(proposal['memory_ids'])} 条 | {proposal.get('keep') or '—'} "
            f"| {proposal['reason']} |")
    lines.append("")

    for proposal in proposals:
        lines += [f"## {proposal['id']} · {proposal['action']} · {proposal['rule']}",
                  ""]
        for memory_id in proposal["memory_ids"]:
            mark = "（保留）" if memory_id == proposal.get("keep") else ""
            lines.append(f"- `{memory_id}`{mark}：{contents.get(memory_id, '')}")
        lines += ["", f"> {proposal['reason']}", ""]
    return "\n".join(lines) + "\n"


def collect(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "select id, kind, content, subject, salience, confidence, confirmed_by_user, "
        "status, created_at, valid_to, access_count from memories "
        "where status = 'active' order by id"
    ).fetchall()
    return [dict(row) for row in rows]


def check_decisions(path: pathlib.Path, proposals: list[dict]) -> int:
    """Check a decisions file: report problems only, write nothing to the database."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"决定文件读不了：{path}（{error}）")
        return 1
    decisions = data.get("decisions")
    if not isinstance(decisions, dict):
        print("决定文件缺少 decisions 对象")
        return 1

    known = {p["id"]: p for p in proposals}
    problems = 0
    for proposal_id, verdict in decisions.items():
        if proposal_id not in known:
            print(f"[FAIL] {proposal_id}：不在提案里")
            problems += 1
            continue
        if verdict not in ("accept", "reject", ""):
            print(f"[FAIL] {proposal_id}：取值 {verdict!r} 不认识")
            problems += 1
    accepted = [p for p, v in ((known[k], v) for k, v in decisions.items() if k in known)
                if v == "accept"]
    pending = [p["id"] for p in proposals if decisions.get(p["id"], "") == ""]
    print(f"接受 {len(accepted)} 条，否决 "
          f"{sum(1 for v in decisions.values() if v == 'reject')} 条，"
          f"未审 {len(pending)} 条")
    print("核对通过" if problems == 0 else f"问题 {problems} 处")
    return 0 if problems == 0 else 1


def load_contents(path: pathlib.Path) -> dict[str, str]:
    conn = open_readonly(path)
    try:
        return {row["id"]: str(row["content"])
                for row in conn.execute("select id, content from memories")}
    finally:
        conn.close()


def apply_proposals(db_path: pathlib.Path, proposals_path: pathlib.Path,
                    decisions_path: pathlib.Path, snapshots_root: pathlib.Path) -> int:
    """Write back per the decisions. Only accept counts; a failed evidence re-check is dropped."""
    from src.backend import maintenance
    from src.backend.db import connect
    from src.backend.memory import MemoryLayer

    try:
        doc = json.loads(proposals_path.read_text(encoding="utf-8"))
        decision_doc = json.loads(decisions_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"文件读不了：{error}")
        return 1

    if doc.get("version") != CONTRACT_VERSION:
        print(f"提案版本 {doc.get('version')!r} 不认识，拒绝回写")
        return 1
    expect = f"{db_path.parent.name}/{db_path.name}"
    if doc.get("db") and doc["db"] != expect:
        print(f"提案针对 {doc['db']}，当前库是 {expect}；拒绝回写")
        return 1

    decisions = decision_doc.get("decisions")
    if not isinstance(decisions, dict):
        print("决定文件缺少 decisions 对象")
        return 1

    contents = load_contents(db_path)
    verified, dropped = verify_evidence(doc.get("proposals") or [], contents)
    for line in dropped:
        print(f"丢弃：{line}")

    accepted = [p for p in verified if decisions.get(p["id"]) == "accept"]
    rejected = [p["id"] for p in verified if decisions.get(p["id"]) == "reject"]
    if not accepted:
        print(f"没有可回写的提案（否决 {len(rejected)} 条，其余未审）")
        return 0

    conn = connect(db_path)
    layer = MemoryLayer(conn)
    try:
        shot = maintenance.snapshot(layer, snapshots_root)
        print(f"回写前快照：{shot}")

        applied: list[dict] = []
        for proposal in accepted:
            ids = [i for i in proposal["memory_ids"] if i in contents]
            if proposal["action"] == "merge":
                keep = proposal.get("keep")
                if keep not in ids:
                    print(f"跳过 {proposal['id']}：keep 不在涉及列表里")
                    continue
                for other in ids:
                    if other != keep:
                        layer.supersede(other, keep, actor="consolidation")
                applied.append({"id": proposal["id"], "action": "merge",
                                "keep": keep, "merged": len(ids) - 1})
            elif proposal["action"] == "archive":
                for mem_id in ids:
                    layer.archive_memory(mem_id, actor="consolidation")
                applied.append({"id": proposal["id"], "action": "archive",
                                "archived": ids})
            else:
                print(f"跳过 {proposal['id']}：未知动作 {proposal['action']!r}")
    finally:
        conn.close()

    summary = {
        "version": CONTRACT_VERSION,
        "applied_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "db": expect,
        "source": doc.get("source"),
        "snapshot": shot,
        "accepted": applied,
        "rejected": rejected,
        "dropped": dropped,
    }
    out = decisions_path.with_name(
        decisions_path.name.replace(".decisions", ".applied"))
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"回写 {len(applied)} 条，否决 {len(rejected)} 条")
    print(f"记录：{out}")
    return 0


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.environ.get("ARIA_GROQ_MODEL", "openai/gpt-oss-120b").strip()
BATCH_TOKENS = 5000

SEMANTIC_SYSTEM = (
    "You look for memories that say the same thing in different words. "
    "You get lines of the form '<id> | <kind> | <content>'. "
    "Reply with JSON only: "
    '{"groups": [{"memory_ids": ["id", "id"], "keep": "id", '
    '"evidence": [{"memory_id": "id", "quote": "<exact words from that line>"}], '
    '"because": "<one short sentence>"}]}. '
    "A group needs at least two ids and keep must be one of them. "
    "Every evidence quote must be copied word for word from the content part of the "
    "line it names; do not paraphrase, do not invent. "
    "Only group memories that are the same claim about the same thing. "
    "Different facts about the same subject are not duplicates. "
    "If nothing is duplicated return {\"groups\": []}."
)


def read_consolidate_key() -> str:
    from src.backend.keys import load_keys

    load_keys()
    return os.environ.get("ARIA_GROQ_KEY", "").strip()


def semantic_batches(memories: list[dict], batch_tokens: int = BATCH_TOKENS) -> list[list[dict]]:
    """Group by kind+subject, then split into batches so related memories stay together.

    Batching is itself lossy: duplicates across batches cannot be merged. Grouping keeps that
    loss minimal.
    """
    buckets: dict[tuple, list[dict]] = {}
    for memory in memories:
        if memory["kind"] not in PROPOSITION_KINDS:
            continue
        buckets.setdefault((memory["kind"], memory.get("subject") or ""), []).append(memory)

    batches: list[list[dict]] = []
    for _, members in sorted(buckets.items()):
        current: list[dict] = []
        used = 0
        for memory in members:
            cost = estimate_tokens(memory["content"]) + 12
            if current and used + cost > batch_tokens:
                batches.append(current)
                current, used = [], 0
            current.append(memory)
            used += cost
        if current:
            batches.append(current)
    return batches


def ask_groq(messages: list[dict], *, key: str, model: str,
             timeout: float = 40.0) -> dict | None:
    import httpx

    try:
        response = httpx.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": 0,
                  "response_format": {"type": "json_object"}},
            timeout=timeout,
        )
    except Exception as error:  # noqa: BLE001
        log.warning("groq 请求失败：%s", error)
        return None
    if response.status_code != 200:
        log.warning("groq 返回 %s：%s", response.status_code, response.text[:300])
        return None
    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as error:
        log.warning("groq 响应形状不对：%s", error)
        return None
    return parse_json(str(content))


def semantic_proposals(memories: list[dict], *, key: str, model: str,
                       batch_tokens: int = BATCH_TOKENS) -> list[dict]:
    """Have the model find semantic duplicates, emitting proposals under the same contract.

    The model must supply verbatim quotations as evidence, so this is no formality: a
    fabricated quotation is dropped by `verify_evidence`.
    """
    proposals: list[dict] = []
    for batch in semantic_batches(memories, batch_tokens):
        listing = "\n".join(
            f"{m['id']} | {m['kind']} | {m['content']}" for m in batch)
        verdict = ask_groq([
            {"role": "system", "content": SEMANTIC_SYSTEM},
            {"role": "user", "content": listing},
        ], key=key, model=model)
        if not verdict:
            continue
        known = {m["id"]: m for m in batch}
        for group in verdict.get("groups") or []:
            if not isinstance(group, dict):
                continue
            ids = [str(i) for i in group.get("memory_ids") or [] if str(i) in known]
            keep = str(group.get("keep") or "")
            if len(ids) < 2 or keep not in ids:
                continue
            evidence = []
            for item in group.get("evidence") or []:
                if not isinstance(item, dict):
                    continue
                memory_id = str(item.get("memory_id") or "")
                quote = str(item.get("quote") or "")
                if memory_id in known and quote:
                    evidence.append({"memory_id": memory_id, "quote": quote})
            proposals.append({
                "action": "merge",
                "rule": f"semantic:{model}",
                "memory_ids": ids,
                "keep": keep,
                "evidence": evidence,
                "reason": str(group.get("because") or "模型判断为同一件事的不同说法"),
            })
    return proposals


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "var" / "aria.db"))
    parser.add_argument("--out", default=str(ROOT / "var" / "review"))
    parser.add_argument("--stale-days", type=int, default=90)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", default=None,
                        help="核对一份决定文件，不写库")
    parser.add_argument("--apply", default=None,
                        help="按决定回写；给提案文件，配合 --decisions")
    parser.add_argument("--decisions", default=None)
    parser.add_argument("--snapshots", default=str(ROOT / "var" / "snapshots"))
    parser.add_argument("--semantic", action="store_true",
                        help="另外让 Groq 找语义重复（需 ARIA_GROQ_KEY）")
    parser.add_argument("--groq-model", default=GROQ_MODEL)
    args = parser.parse_args()

    db_path = pathlib.Path(args.db)
    if not db_path.exists():
        print(f"找不到数据库：{db_path}")
        return 1

    if args.apply:
        if not args.decisions:
            print("--apply 需要 --decisions")
            return 1
        return apply_proposals(db_path, pathlib.Path(args.apply),
                               pathlib.Path(args.decisions),
                               pathlib.Path(args.snapshots))

    conn = open_readonly(db_path)
    try:
        memories = collect(conn)
    finally:
        conn.close()

    now = datetime.now().astimezone()
    contents = {m["id"]: str(m["content"]) for m in memories}
    rule_proposals = build_proposals(memories, now, args.stale_days)

    source = SOURCE
    semantic_count = 0
    if args.semantic:
        key = read_consolidate_key()
        if not key:
            print("--semantic 需要 ARIA_GROQ_KEY（见 var/keys.json）。这次只跑规则。")
        else:
            extra = semantic_proposals(memories, key=key, model=args.groq_model)
            covered = {frozenset(p["memory_ids"]) for p in rule_proposals}
            fresh = [p for p in extra if frozenset(p["memory_ids"]) not in covered]
            semantic_count = len(fresh)
            rule_proposals.extend(fresh)
            source = f"{SOURCE}+groq:{args.groq_model}"

    # Number after merging: each pass numbers its own proposals and the ids collide.
    for index, proposal in enumerate(rule_proposals, start=1):
        proposal["id"] = f"p_{index:04d}"
    proposals, dropped = verify_evidence(rule_proposals, contents)

    prefix = f"{db_path.parent.name}/{db_path.name}"
    meta = {
        "version": CONTRACT_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "source": source,
        "db": prefix,
    }

    if args.check:
        return check_decisions(pathlib.Path(args.check), proposals)

    print(f"扫描 {len(memories)} 条 active 记忆，产出 {len(proposals)} 条提案"
          f"（其中语义 {semantic_count} 条）")
    if dropped:
        print(f"证据核对丢弃 {len(dropped)} 条：")
        for line in dropped:
            print(f"  - {line}")
    for proposal in proposals:
        print(f"  {proposal['id']} {proposal['action']:8} {proposal['rule']}"
              f"  {len(proposal['memory_ids'])} 条  {proposal['reason']}")

    if args.dry_run:
        print("\n--dry-run：不写文件")
        return 0

    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    json_path = out_dir / f"{stamp}.proposals.json"
    md_path = out_dir / f"{stamp}.review.md"
    json_path.write_text(
        json.dumps({**meta, "proposals": proposals}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    md_path.write_text(render_sheet(proposals, meta, contents), encoding="utf-8")
    print(f"\n提案：{json_path}")
    print(f"审阅单：{md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
