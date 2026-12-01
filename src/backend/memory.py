
from __future__ import annotations

from . import clock

import json
import math
import pathlib
import re
import sqlite3
import uuid

import numpy as np
from datetime import datetime, timezone

from .db import vec_ready

KINDS = ("fact", "preference", "episode", "commitment", "relationship")
SENSITIVITY = ("public", "personal", "secret")

CHARS_PER_TOKEN = 4
HISTORY_BUDGET = 800
MEMORY_BUDGET = 1500

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "do", "does", "did", "which", "what", "who", "whom", "whose", "when",
    "where", "why", "how", "much", "many", "of", "for", "to", "in", "on",
    "at", "by", "with", "and", "or", "but", "if", "then", "than", "that",
    "this", "these", "those", "it", "its", "i", "you", "my", "me", "we",
    "can", "could", "should", "would", "will", "shall", "may", "might",
    "have", "has", "had", "not", "no", "any", "some", "there", "here",
    "user", "aria",
}


RECALL = __import__("re").compile(
    r"\b(i|me|my|mine|we|us|our|remember|recall|last time|previously|used to)\b"
    r"|我|我的|我们|记得|上次|以前|之前|原来|刚才",
    __import__("re").I,
)


def wants_recall(text: str) -> bool:
    return RECALL.search(text) is not None


def normalize_content(text: str) -> str:
    """The single definition of "is this the same sentence".

    It does exactly three things: lowercase, collapse whitespace, strip trailing
    punctuation. Stronger normalisation (stop-word removal, lemmatisation) would merge two
    sentences that are not the same thing — that is a semantic judgement, left to the model
    in consolidation proposals. Write-time de-duplication and consolidation proposals must
    share this one implementation, or the two sides diverge on what "duplicate" means.
    """
    collapsed = " ".join(str(text).split()).lower()
    return collapsed.rstrip(".!?;,")


PROPOSITION_KINDS = ("fact", "preference", "commitment", "relationship")

_SUBJECT_ALIASES = {
    "i": "user", "me": "user", "my": "user", "mine": "user", "myself": "user",
    "your": "user", "yours": "user", "our": "user", "ours": "user",
    "user": "user", "master": "user",
    "aria": "aria",
}
_SUBJECT_UNKNOWN = {
    "it", "this", "that", "there", "these", "those", "here",
    "he", "she", "they", "we", "you", "one", "something", "nothing",
    "his", "her", "their", "its",
}


def derive_subject(content: str) -> str | None:
    """Extract the subject of a sentence, or None if there is none.

    It answers in two cases only: a known alias is hit (user / master / i / your / aria…), or
    the sentence starts with an article (`the hdd is…` → `hdd`, `a lease ends…` → `lease`).

    **Anything with no article and no alias stays empty.** An earlier version took the first
    word, so "Shifting focus from seeking approval…" got the subject `shifting` — a gerund
    opener is an aside, not a statement about an entity. A wrong subject is worse than none:
    it makes subject-filtered retrieval return unrelated rows.
    """
    lowered = " ".join(str(content or "").split()).lower()
    if not lowered:
        return None
    match = re.match(r"^(the |a |an )?([a-z][a-z'\-]*)", lowered)
    if match is None:
        return None
    determiner, word = match.group(1), match.group(2)
    head = re.sub(r"'s$", "", word).strip("'-")
    if not head or head in _SUBJECT_UNKNOWN:
        return None
    if head in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[head]
    return head if determiner else None




CONFLICT_PATTERNS = (    ("location", re.compile(
        r"\bThe user (?:lives?|is|is based|is currently) in "
        r"([A-Za-z][A-Za-z .'-]*?)(?:[.,]|$)", re.I)),
    ("name", re.compile(
        r"\bThe user(?:'s)? name is ([A-Za-z][A-Za-z .'-]*?)(?:[.,]|$)", re.I)),
    ("work tool", re.compile(
        r"\bThe user uses? ([A-Za-z0-9 .+#-]+?) for work\b", re.I)),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def term_variants(term: str) -> set[str]:
    out = {term}
    if term.endswith("ies") and len(term) > 4:
        out.add(term[:-3] + "y")
    if term.endswith("es") and len(term) > 3:
        out.add(term[:-2])
    if term.endswith("s") and len(term) > 3:
        out.add(term[:-1])
    if term.endswith("ing") and len(term) > 5:
        out.add(term[:-3])
        out.add(term[:-3] + "e")
    if term.endswith("ed") and len(term) > 4:
        out.add(term[:-2])
        out.add(term[:-1])

    for base in list(out):
        if base.endswith("y") and len(base) > 2:
            out.add(base[:-1] + "ies")
        if base.endswith(("s", "x", "z", "ch", "sh")):
            out.add(base + "es")
        else:
            out.add(base + "s")
    return out


def build_match_query(text: str) -> str | None:
    terms: set[str] = set()
    for raw in re.findall(r"[a-z0-9]+", text.lower()):
        if raw in STOPWORDS or len(raw) < 2:
            continue
        terms |= term_variants(raw)
    if not terms:
        return None
    return " OR ".join(f'"{t}"' for t in sorted(terms))


class MemoryError_(ValueError):
    pass


class MemoryLayer:
    def __init__(self, conn: sqlite3.Connection, conversation_id: str = "conv_main",
                 embedder=None) -> None:
        self.conn = conn
        self.conversation_id = conversation_id
        self.embedder = embedder
        self.trace = None
        self._vec = vec_ready(conn)
        if self._vec:
            self._ensure_vec_table()
        self._ensure_conversation()

    def _ensure_conversation(self) -> None:
        self.conn.execute(
            "insert or ignore into conversations(id, started_at, channel) values(?,?,'text')",
            (self.conversation_id, now_iso()),
        )
        self.conn.commit()


    def add_message(self, role: str, content: str, turn_id: str | None = None,
                    lang: str = "en") -> str:
        if role not in ("user", "aria", "tool", "system"):
            raise MemoryError_(f"未知角色：{role}")
        msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        self.conn.execute(
            "insert into messages(id, conversation_id, role, content, lang, "
            "created_at, turn_id) values(?,?,?,?,?,?,?)",
            (msg_id, self.conversation_id, role, content, lang, now_iso(), turn_id),
        )
        self.conn.commit()
        return msg_id

    def recent_messages(self, limit: int = 20, token_budget: int = HISTORY_BUDGET) -> list[dict]:
        rows = self.conn.execute(
            "select id, role, content, created_at from messages "
            "where conversation_id = ? order by created_at desc, rowid desc limit ?",
            (self.conversation_id, max(limit, 1)),
        ).fetchall()

        picked: list[dict] = []
        used = 0
        for row in rows:
            cost = estimate_tokens(row["content"])
            if used + cost > token_budget and picked:
                break
            picked.append({"role": row["role"], "content": row["content"]})
            used += cost
        return list(reversed(picked))

    def recent_turns(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "select turn_id, role, content, created_at from messages "
            "where conversation_id = ? order by created_at, rowid",
            (self.conversation_id,),
        ).fetchall()

        turns: list[dict] = []
        index: dict[str, dict] = {}
        for row in rows:
            key = row["turn_id"] or f"solo_{len(turns)}"
            turn = index.get(key)
            if turn is None:
                turn = {"turn_id": key, "user": "", "aria": "", "at": row["created_at"]}
                index[key] = turn
                turns.append(turn)
            if row["role"] == "user":
                turn["user"] = row["content"]
            elif row["role"] == "aria":
                turn["aria"] = row["content"]

        return turns[-limit:] if limit > 0 else turns


    def add_memory(
        self,
        content: str,
        kind: str = "fact",
        source_msg_id: str | None = None,
        sensitivity: str = "personal",
        salience: float = 0.5,
        confidence: float = 0.6,
        confirmed_by_user: bool = False,
        supersedes: str | None = None,
        episode_id: str | None = None,
    ) -> str:
        if kind not in KINDS:
            raise MemoryError_(f"未知记忆类型：{kind}")
        if sensitivity not in SENSITIVITY:
            raise MemoryError_(f"未知敏感级：{sensitivity}")
        if sensitivity == "secret":
            raise MemoryError_("secret 级内容禁止入库")
        if not content.strip():
            raise MemoryError_("空内容")
        if source_msg_id is None and not confirmed_by_user and episode_id is None:
            raise MemoryError_("记忆必须有出处，或由用户确认后再写入")

        existing = self.conn.execute(
            "select id from memories where source_msg_id is ? and kind = ? and content = ?",
            (source_msg_id, kind, content),
        ).fetchone()
        if existing:
            return existing["id"]

        if kind in PROPOSITION_KINDS:
            wanted = normalize_content(content)
            for row in self.conn.execute(
                "select id, content from memories where kind = ? and status = 'active'",
                (kind,),
            ):
                if normalize_content(row["content"]) == wanted:
                    return row["id"]

        mem_id = f"mem_{uuid.uuid4().hex[:12]}"
        stamp = now_iso()
        self.conn.execute(
            "insert into memories(id, kind, content, lang, subject, source_msg_id, "
            "episode_id, confidence, confirmed_by_user, sensitivity, salience, "
            "supersedes_id, created_at, valid_from) "
            "values(?,?,?,'en',?,?,?,?,?,?,?,?,?,?)",
            (mem_id, kind, content,
             derive_subject(content) if kind in PROPOSITION_KINDS else None,
             source_msg_id,
             episode_id, confidence, int(confirmed_by_user), sensitivity,
             salience, supersedes, stamp, stamp),
        )
        self._event(mem_id, "create", content)
        if supersedes:
            self.supersede(supersedes, mem_id)
        else:
            self.conn.commit()
        self._store_vector(mem_id, content)
        return mem_id

    def _ensure_vec_table(self) -> None:
        try:
            self.conn.execute(
                "create virtual table if not exists vec_memories"
                " using vec0(memory_id text, embedding float[384])"
            )
        except Exception:  # noqa: BLE001
            self._vec = False
            return
        if self.conn.execute("select count(*) from vec_memories").fetchone()[0]:
            return
        rows = self.conn.execute(
            "select v.memory_id, v.embedding, m.seq from memory_vectors v"
            " join memories m on m.id = v.memory_id"
        ).fetchall()
        for row in rows:
            vector = np.frombuffer(row["embedding"], dtype="<f4")
            if vector.shape[0] != 384:
                continue
            self.conn.execute(
                "insert into vec_memories(rowid, memory_id, embedding) values (?,?,?)",
                (row["seq"], row["memory_id"], sqlite3.Binary(vector.tobytes())),
            )
        self.conn.commit()

    def _store_vector(self, mem_id: str, content: str) -> None:
        if self.embedder is None:
            return
        vectors = self.embedder.encode([content])
        if vectors is None or len(vectors) == 0:
            return
        vector = np.asarray(vectors[0], dtype="<f4")
        norm = float(np.linalg.norm(vector)) or 1.0
        vector = (vector / norm).astype("<f4")
        self.conn.execute(
            "insert or replace into memory_vectors(memory_id, dim, embedding, created_at)"
            " values(?,?,?,?)",
            (mem_id, int(vector.shape[0]), sqlite3.Binary(vector.tobytes()), now_iso()),
        )
        if self._vec and vector.shape[0] == 384:
            row = self.conn.execute(
                "select seq from memories where id = ?", (mem_id,)).fetchone()
            if row is not None:
                self.conn.execute(
                    "delete from vec_memories where rowid = ?", (row["seq"],))
                self.conn.execute(
                    "insert into vec_memories(rowid, memory_id, embedding) values (?,?,?)",
                    (row["seq"], mem_id, sqlite3.Binary(vector.tobytes())),
                )
        self.conn.commit()

    def has_vector(self, mem_id: str) -> bool:
        row = self.conn.execute(
            "select 1 from memory_vectors where memory_id = ?", (mem_id,)).fetchone()
        return row is not None

    def supersede(self, old_id: str, new_id: str, actor: str = "aria") -> None:
        row = self.conn.execute("select id from memories where id=?", (old_id,)).fetchone()
        if row is None:
            raise MemoryError_(f"找不到被替代的记忆：{old_id}")
        self.conn.execute(
            "update memories set status='superseded', valid_to=? where id=?",
            (now_iso(), old_id),
        )
        self.conn.execute("update memories set supersedes_id=? where id=?", (old_id, new_id))
        self._event(new_id, "supersede", f"supersedes {old_id}", actor=actor)
        self.conn.commit()

    def chain(self, mem_id: str) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        current: str | None = mem_id
        while current and current not in seen:
            seen.add(current)
            out.append(current)
            row = self.conn.execute(
                "select supersedes_id from memories where id=?", (current,)
            ).fetchone()
            current = row["supersedes_id"] if row else None
        return list(reversed(out))

    def list_memories(self, status: str = "active", kind: str | None = None,
                      limit: int = 50) -> list[dict]:
        sql = ("select id, kind, content, salience, sensitivity, confirmed_by_user, "
               "supersedes_id, status, created_at from memories where status = ?")
        args: list = [status]
        if kind:
            sql += " and kind = ?"
            args.append(kind)
        sql += " order by created_at desc, rowid desc limit ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def has_active(self, content: str) -> bool:
        row = self.conn.execute(
            "select 1 from memories where status='active' and lower(content) = lower(?) limit 1",
            (content.strip(),),
        ).fetchone()
        return row is not None


    def get_memory(self, mem_id: str) -> dict | None:
        row = self.conn.execute("select * from memories where id = ?", (mem_id,)).fetchone()
        return dict(row) if row else None

    def edit_memory(self, mem_id: str, content: str | None = None,
                    salience: float | None = None,
                    confirmed_by_user: bool | None = None) -> str:
        row = self.get_memory(mem_id)
        if row is None:
            raise MemoryError_(f"找不到记忆：{mem_id}")

        if content is not None and content.strip() and content.strip() != row["content"]:
            new_id = self.add_memory(
                content.strip(), kind=row["kind"],
                source_msg_id=row["source_msg_id"],
                sensitivity=row["sensitivity"],
                salience=row["salience"] if salience is None else salience,
                confidence=row["confidence"],
                confirmed_by_user=bool(row["confirmed_by_user"]) if confirmed_by_user is None
                else confirmed_by_user,
                supersedes=mem_id,
                episode_id=row["episode_id"],
            )
            self.conn.commit()
            return new_id

        updates: dict[str, object] = {}
        if salience is not None:
            updates["salience"] = salience
        if confirmed_by_user is not None:
            updates["confirmed_by_user"] = int(confirmed_by_user)
        if updates:
            sets = ", ".join(f"{name} = ?" for name in updates)
            self.conn.execute(f"update memories set {sets} where id = ?",
                              [*updates.values(), mem_id])
            self._event(mem_id, "update", json.dumps(updates, ensure_ascii=False), actor="user")
            self.conn.commit()
        return mem_id

    def archive_memory(self, mem_id: str, actor: str = "user") -> None:
        """Archiving means the fact no longer holds, so valid_to is written.

        It used to only change status, leaving records that were "archived yet still valid" and
        turning valid_to into a field nobody ever wrote. reject writes nothing: a rejected
        memory never held, so it did not expire.
        """
        if self.get_memory(mem_id) is None:
            raise MemoryError_(f"找不到记忆：{mem_id}")
        self.conn.execute(
            "update memories set valid_to = coalesce(valid_to, ?) where id = ?",
            (now_iso(), mem_id),
        )
        self._set_status(mem_id, "archived", "archive", actor=actor)

    def reject_memory(self, mem_id: str, actor: str = "user") -> None:
        self._set_status(mem_id, "rejected", "reject", actor=actor)

    def _set_status(self, mem_id: str, status: str, action: str,
                    actor: str = "user") -> None:
        if self.get_memory(mem_id) is None:
            raise MemoryError_(f"找不到记忆：{mem_id}")
        self.conn.execute("update memories set status = ? where id = ?", (status, mem_id))
        self._event(mem_id, action, status, actor=actor)
        self.conn.commit()


    def export_jsonl(self, folder: pathlib.Path) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        counts = {}
        for table in ("conversations", "messages", "episodes", "memories",
                      "memory_events"):
            rows = self.conn.execute(f"select * from {table}").fetchall()
            lines = [json.dumps(dict(row), ensure_ascii=False) for row in rows]
            (folder / f"{table}.jsonl").write_text(
                "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            counts[table] = len(rows)
        (folder / "manifest.json").write_text(
            json.dumps({"counts": counts, "at": now_iso()}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return {"folder": str(folder), "counts": counts}

    def restore_jsonl(self, folder: pathlib.Path) -> dict:
        existing = self.conn.execute("select count(*) from messages").fetchone()[0]
        if existing:
            raise MemoryError_("目标库不是空的，拒绝恢复")
        counts = {}
        for table in ("conversations", "messages", "episodes", "memories",
                      "memory_events"):
            path = folder / f"{table}.jsonl"
            if not path.exists():
                counts[table] = 0
                continue
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            if rows:
                columns = list(rows[0])
                placeholders = ", ".join("?" for _ in columns)
                prefix = "insert or ignore" if table == "conversations" else "insert"
                self.conn.executemany(
                    f"{prefix} into {table} ({', '.join(columns)}) values ({placeholders})",
                    [[row[column] for column in columns] for row in rows],
                )
            counts[table] = len(rows)
        self.conn.commit()
        return counts


    def add_turn_episode(self, user_text: str, reply_text: str,
                         turn_id: str | None = None,
                         source_msg_id: str | None = None) -> str:
        episode_id = self.add_episode(
            title=user_text[:60],
            summary=f"Master: {user_text[:300]}\nAria: {reply_text[:300]}",
            key_moments={"turn_id": turn_id} if turn_id else None,
        )
        if source_msg_id is not None:
            self.add_memory(
                content=f"Master said: {user_text[:200]} / Aria answered: {reply_text[:200]}",
                kind="episode",
                source_msg_id=source_msg_id,
                salience=0.3,
                confidence=0.9,
                episode_id=episode_id,
            )
        return episode_id

    def add_episode(self, title: str, summary: str, salience: float = 0.3,
                    callback_eligible: bool = False,
                    key_moments: dict | None = None) -> str:
        episode_id = f"ep_{uuid.uuid4().hex[:12]}"
        stamp = now_iso()
        self.conn.execute(
            "insert into episodes(id, title, summary, started_at, ended_at, "
            "conversation_id, salience, callback_eligible, key_moments_json, created_at) "
            "values(?,?,?,?,?,?,?,?,?,?)",
            (episode_id, title[:120], summary, stamp, stamp, self.conversation_id,
             salience, int(callback_eligible),
             json.dumps(key_moments, ensure_ascii=False) if key_moments else None,
             stamp),
        )
        self.conn.commit()
        return episode_id

    def recent_episodes(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "select id, title, summary, started_at, salience, callback_eligible, "
            "key_moments_json from episodes where conversation_id = ? "
            "order by started_at desc, rowid desc limit ?",
            (self.conversation_id, max(1, limit)),
        ).fetchall()
        out = []
        for row in rows:
            moments = {}
            if row["key_moments_json"]:
                try:
                    moments = json.loads(row["key_moments_json"])
                except json.JSONDecodeError:
                    moments = {}
            out.append({
                "id": row["id"],
                "title": row["title"],
                "summary": row["summary"],
                "at": row["started_at"],
                "salience": row["salience"],
                "callback_eligible": bool(row["callback_eligible"]),
                "turn_id": moments.get("turn_id"),
            })
        return out


    def _bm25(self, query: str, kinds: set[str] | None = None,
              limit: int = 50, include_expired: bool = False) -> list[dict]:
        match = build_match_query(query)
        if match is None:
            return []
        filter_sql = ""
        params: list = [match]
        if kinds:
            filter_sql = f" and m.kind in ({','.join('?' * len(kinds))})"
            params.extend(sorted(kinds))
            if "episode" in kinds:
                pass
                filter_sql += (" and (m.kind <> 'episode' or e.conversation_id is null"
                               " or e.conversation_id = ?)")
                params.append(self.conversation_id)
        status_clause = ("m.status in ('active','superseded')" if include_expired
                         else "m.status = 'active'")
        rows = self.conn.execute(
            f"""
            select m.id, m.content, m.kind, m.salience, m.created_at, m.valid_to,
                   coalesce(e.callback_eligible, 0) as callback_eligible,
                   bm25(memories_fts) as rank
            from memories_fts
            join memories m on m.seq = memories_fts.rowid
            left join episodes e on e.id = m.episode_id
            where memories_fts match ? and {status_clause}{filter_sql}
            order by rank limit 50
            """,
            params,
        ).fetchall()
        if not rows:
            return []

        total = len(rows)
        scored = []
        for index, row in enumerate(rows):
            relevance = 1.0 if total == 1 else 1.0 - index / (total - 1)
            recency = math.exp(-self._age_days(row["created_at"]) / 30.0)
            score = (0.5 * relevance + 0.2 * float(row["salience"])
                     + 0.2 * recency + 0.1 * float(row["callback_eligible"]))
            scored.append({
                "id": row["id"],
                "content": row["content"],
                "kind": row["kind"],
                "created_at": row["created_at"],
                "valid_to": row["valid_to"],
                "score": round(score, 4),
                "tokens": estimate_tokens(row["content"]),
            })
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:limit]

    def _semantic(self, query: str, kinds: set[str] | None = None,
                  limit: int = 50, include_expired: bool = False) -> list[dict]:
        if self.embedder is None:
            return []
        if self.conn.execute("select 1 from memory_vectors limit 1").fetchone() is None:
            return []
        vectors = self.embedder.encode([query])
        if vectors is None or len(vectors) == 0:
            return []
        q = np.asarray(vectors[0], dtype="f4")
        q_norm = float(np.linalg.norm(q)) or 1.0
        status_sql = ("status in ('active','superseded')" if include_expired
                      else "status = 'active'")

        if self._vec and q.shape[0] == 384:
            unit = (q / q_norm).astype("<f4")
            try:
                nearest = self.conn.execute(
                    "select rowid, distance from vec_memories"
                    " where embedding match ? and k = ?",
                    (sqlite3.Binary(unit.tobytes()), max(limit * 4, 20)),
                ).fetchall()
            except Exception:  # noqa: BLE001
                nearest = []
            if nearest:
                seqs = [row["rowid"] for row in nearest]
                marks = ",".join("?" * len(seqs))
                info = {
                    row["seq"]: row for row in self.conn.execute(
                        "select seq, id, content, kind, created_at, valid_to from memories"
                        f" where seq in ({marks}) and {status_sql}", seqs)
                }
                scored = []
                for row in nearest:
                    item = info.get(row["rowid"])
                    if item is None:
                        continue
                    if kinds and item["kind"] not in kinds:
                        continue
                    distance = float(row["distance"])
                    cos = 1.0 - (distance * distance) / 2.0
                    scored.append({
                        "id": item["id"],
                        "content": item["content"],
                        "kind": item["kind"],
                        "created_at": item["created_at"],
                        "valid_to": item["valid_to"],
                        "score": round((cos + 1.0) / 2.0, 4),
                        "tokens": estimate_tokens(item["content"]),
                    })
                scored.sort(key=lambda item: item["score"], reverse=True)
                return scored[:limit]

        rows = self.conn.execute(
            "select v.memory_id, v.embedding, m.content, m.kind, m.created_at,"
            " m.valid_to, e.conversation_id as episode_conversation"
            " from memory_vectors v join memories m on m.id = v.memory_id"
            " left join episodes e on e.id = m.episode_id"
            f" where m.{status_sql}"
        ).fetchall()
        scored = []
        for row in rows:
            if kinds and row["kind"] not in kinds:
                continue
            if (row["kind"] == "episode"
                    and row["episode_conversation"] is not None
                    and row["episode_conversation"] != self.conversation_id):
                continue
            vector = np.frombuffer(row["embedding"], dtype="<f4")
            if vector.shape[0] != q.shape[0]:
                continue
            cos = float(np.dot(q, vector) / (q_norm * (float(np.linalg.norm(vector)) or 1.0)))
            scored.append({
                "id": row["memory_id"],
                "content": row["content"],
                "kind": row["kind"],
                "created_at": row["created_at"],
                "valid_to": row["valid_to"],
                "score": round((cos + 1.0) / 2.0, 4),
                "tokens": estimate_tokens(row["content"]),
            })
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:limit]

    @staticmethod
    def _merge(bm25: list[dict], semantic: list[dict]) -> list[dict]:
        merged: dict[str, dict] = {}
        for item in bm25:
            merged[item["id"]] = dict(item, score=0.5 * item["score"])
        for item in semantic:
            entry = merged.setdefault(item["id"], dict(item))
            entry["score"] = round(entry.get("score", 0.0) + 0.5 * item["score"], 4)
        return sorted(merged.values(), key=lambda item: item["score"], reverse=True)

    def search(self, query: str, limit: int = 8,
               token_budget: int = MEMORY_BUDGET,
               kinds: set[str] | None = None,
               include_expired: bool = False) -> list[dict]:
        bm25 = self._bm25(query, kinds=kinds, include_expired=include_expired)
        semantic = self._semantic(query, kinds=kinds,
                                  include_expired=include_expired)
        scored = self._merge(bm25, semantic) if (bm25 and semantic) else (semantic or bm25)

        picked, used = [], 0
        for item in scored:
            if used + item["tokens"] > token_budget:
                break
            picked.append(item)
            used += item["tokens"]
            if len(picked) >= limit:
                break
        self._touch([item["id"] for item in picked])
        if self.trace is not None:
            try:
                self.trace(
                    label="/".join(sorted(kinds)) if kinds else "all",
                    injected=len(picked),
                    tokens=used,
                    candidates=len(scored),
                    dropped=max(0, len(scored) - len(picked)),
                    budget=token_budget,
                )
            except Exception:  # noqa: BLE001
                pass
        return picked

    def memory_block(self, query: str, limit: int = 8,
                     token_budget: int = MEMORY_BUDGET,
                     kinds: set[str] | None = None,
                     include_expired: bool = False) -> str:
        hits = self.search(query, limit=limit, token_budget=token_budget,
                           kinds=kinds, include_expired=include_expired)
        if not hits:
            return ""
        lines = []
        for item in hits:
            if item["kind"] == "episode":
                pass
                lines.append(f"- (episode {clock.local_date(item['created_at'])}) {item['content']}")
            else:
                if item.get("valid_to"):
                    stamp = clock.local_date(item["valid_to"])
                    lines.append(
                        f"- ({item['kind']}, past, until {stamp}) {item['content']}")
                else:
                    lines.append(f"- ({item['kind']}) {item['content']}")
        return "\n".join(lines)

    def get_persona(self) -> dict:
        row = self.conn.execute(
            "select mood, relationship, note, updated_at from persona_state where id=1"
        ).fetchone()
        if row is None:
            return {"mood": "", "relationship": "", "note": "", "updated_at": ""}
        return dict(row)

    def set_persona(self, mood: str | None = None,
                    relationship: str | None = None,
                    note: str | None = None) -> None:
        current = self.get_persona()
        self.conn.execute(
            "insert into persona_state(id, mood, relationship, note, updated_at)"
            " values(1, ?, ?, ?, ?)"
            " on conflict(id) do update set mood=excluded.mood,"
            " relationship=excluded.relationship, note=excluded.note,"
            " updated_at=excluded.updated_at",
            (current["mood"] if mood is None else mood,
             current["relationship"] if relationship is None else relationship,
             current["note"] if note is None else note,
             now_iso()),
        )
        self.conn.commit()

    def _touch(self, ids: list[str]) -> None:
        if not ids:
            return
        self.conn.executemany(
            "update memories set last_accessed_at = ?, access_count = access_count + 1 "
            "where id = ?",
            [(now_iso(), mem_id) for mem_id in ids],
        )
        self.conn.commit()

    def _age_days(self, iso: str) -> float:
        try:
            moment = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
        except ValueError:
            return 0.0
        return max(0.0, (datetime.now(timezone.utc) - moment).total_seconds() / 86400)


    def conflicts(self) -> list[dict]:
        groups: dict[str, list[dict]] = {}
        for memory in self.list_memories(status="active", limit=1000):
            content = str(memory["content"])
            for attribute, pattern in CONFLICT_PATTERNS:
                match = pattern.search(content)
                if not match:
                    continue
                value = match.group(1).strip().strip(".").strip()
                if not value:
                    continue
                groups.setdefault(attribute, []).append({
                    "id": memory["id"],
                    "content": content,
                    "value": value,
                })
                break

        found: list[dict] = []
        for attribute, items in groups.items():
            values = sorted({item["value"] for item in items}, key=str.lower)
            if len(values) > 1:
                found.append({
                    "attribute": attribute,
                    "values": values,
                    "memories": items,
                })
        return found

    def audit(self) -> dict[str, list[str]]:
        issues: dict[str, list[str]] = {}

        def check(kind: str, sql: str) -> None:
            rows = self.conn.execute(sql).fetchall()
            if rows:
                issues[kind] = [r[0] for r in rows]

        check("missing_source_message",
              "select m.id from memories m left join messages s on s.id=m.source_msg_id "
              "where m.source_msg_id is not null and s.id is null")
        check("dangling_supersedes",
              "select m.id from memories m left join memories p on p.id=m.supersedes_id "
              "where m.supersedes_id is not null and p.id is null")
        check("superseded_without_successor",
              "select m.id from memories m where m.status='superseded' and not exists "
              "(select 1 from memories c where c.supersedes_id = m.id)")
        check("active_with_supersedes",
              "select c.id from memories c join memories p on p.id = c.supersedes_id "
              "where c.status='active' and p.status <> 'superseded'")
        check("orphan_memory",
              "select id from memories where source_msg_id is null and confirmed_by_user = 0")
        semantic = [
            item["id"] for conflict in self.conflicts() for item in conflict["memories"]
        ]
        if semantic:
            issues["semantic_conflict"] = semantic
        return issues

    def _event(self, mem_id: str, action: str, detail: str,
               actor: str = "aria") -> None:
        self.conn.execute(
            "insert into memory_events(memory_id, action, actor, after_json, at) "
            "values(?,?,?,?,?)",
            (mem_id, action, actor, detail, now_iso()),
        )
