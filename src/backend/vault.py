
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sqlite3

from . import clock
from .memory import PROPOSITION_KINDS

GENERATOR = "aria/vault@1"
ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_VAULT = ROOT / "var" / "vault"
MANIFEST_PATH = pathlib.Path(".aria") / "manifest.json"
ENTITIES_PATH = pathlib.Path(".aria") / "entities.json"
DISPLAY_LIMIT = 60

_FENCES = re.compile(r"`{3,}")

_STOPWORDS = {
    "a", "an", "and", "aria", "but", "english", "i", "if", "it", "master",
    "no", "or", "the", "user", "yes", "master,",
}
_PROPER = re.compile(r"(?<![\w.])([A-Z][A-Za-z0-9]*(?: [A-Z][A-Za-z0-9]*)*)")
_FILELIKE = re.compile(r"(?<![\w.])([A-Za-z0-9_-]+\.[A-Za-z0-9]{2,5})(?!\w)")

_LINK_PATTERN = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")


def vault_root(explicit: str | os.PathLike | None = None) -> pathlib.Path:
    raw = explicit or os.environ.get("ARIA_VAULT") or DEFAULT_VAULT
    return pathlib.Path(raw)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _dicts(cursor) -> list[dict]:
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "entity"


def entities_path(root: str | os.PathLike) -> pathlib.Path:
    return pathlib.Path(root) / ENTITIES_PATH


def load_entities(root: str | os.PathLike) -> list[dict]:
    try:
        data = json.loads(entities_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("entities") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []

    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        aliases = item.get("aliases") or []
        out.append({
            "name": name,
            "slug": str(item.get("slug") or slugify(name)),
            "kind": str(item.get("kind") or "topic"),
            "aliases": [str(a).strip() for a in aliases if str(a).strip()]
            if isinstance(aliases, list) else [],
            "enabled": bool(item.get("enabled", True)),
        })
    return out


def write_entities(root: str | os.PathLike, items: list[dict], *,
                   force: bool = False) -> bool:
    path = entities_path(root)
    if path.exists() and not force:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "entities": items}
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n",
    )
    return True


def propose_entities(conn) -> list[dict]:
    rows = _dicts(conn.execute(
        "select content from memories where status in ('active','superseded')"
    ))
    counts: dict[str, int] = {}
    kinds: dict[str, str] = {}

    for row in rows:
        content = row["content"]
        for match in _PROPER.finditer(content):
            name = match.group(1).strip()
            if len(name) < 2 or name.lower() in _STOPWORDS:
                continue
            counts[name] = counts.get(name, 0) + 1
            kinds.setdefault(name, "topic")
        for match in _FILELIKE.finditer(content):
            name = match.group(1)
            counts[name] = counts.get(name, 0) + 1
            kinds[name] = "file"

    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    return [
        {
            "name": name,
            "slug": slugify(name),
            "kind": kinds.get(name, "topic"),
            "aliases": [],
            "enabled": True,
        }
        for name in ranked
    ]


def _clip(text: str, limit: int = DISPLAY_LIMIT) -> str:
    flat = " ".join(text.split())
    if len(flat) > limit:
        flat = flat[: limit - 1] + "…"
    return flat.replace("|", "/").replace("]]", ")")


def _mentions(content: str, name: str) -> bool:
    pattern = r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])"
    return re.search(pattern, content, re.IGNORECASE) is not None


def _quote(text: str) -> str:
    text = _FENCES.sub(lambda m: "\\" + m.group(0), text)
    lines = text.splitlines() or [""]
    return "\n".join("> " + line if line.strip() else ">" for line in lines)


def _frontmatter(pairs: list[tuple[str, object]]) -> list[str]:
    return ["---", *[f"{key}: {value}" for key, value in pairs], "---"]


def _render_journal(day: str, episodes: list[dict], facts: list[dict],
                    prev_day: str | None, next_day: str | None,
                    diary: str | None = None) -> str:
    pairs: list[tuple[str, object]] = [
        ("aria", "true"),
        ("derived", "true"),
        ("generator", GENERATOR),
        ("kind", "journal"),
        ("date", day),
        ("sessions", len(episodes)),
    ]
    lines = _frontmatter(pairs)
    lines += ["", f"# {day}", ""]

    nav = []
    if prev_day:
        nav.append(f"[[{prev_day}|← {prev_day}]]")
    if next_day:
        nav.append(f"[[{next_day}|→ {next_day}]]")
    if nav:
        lines += [" · ".join(nav), ""]

    if diary:
        lines += ["## Diary", "", diary.strip(), ""]

    lines += ["## Sessions", ""]
    for episode in episodes:
        stamp = clock.local_stamp(episode["started_at"], "%H:%M")
        title = _clip(episode["title"], 80)
        heading = f"### {stamp} · {title}" if stamp else f"### {title}"
        lines += [heading, "", _quote(episode["summary"]), ""]

    if facts:
        lines += ["## Recorded", ""]
        for fact in facts:
            lines.append(f"- [[{fact['id']}|{_clip(fact['content'])}]]")
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


def _render_fact(fact: dict, day: str | None, replaces: dict | None,
                 replaced_by: dict | None, mentions: list[dict] | None = None,
                 successor_withheld: bool = False) -> str:
    pairs: list[tuple[str, object]] = [
        ("aria", "true"),
        ("derived", "true"),
        ("generator", GENERATOR),
        ("kind", fact["kind"]),
        ("memory_id", fact["id"]),
        ("state", fact["status"]),
        ("confidence", f"{fact['confidence']:.2f}"),
        ("confirmed", "true" if fact["confirmed_by_user"] else "false"),
        ("recorded", clock.local_date(fact["created_at"])),
    ]
    if fact.get("episode_id"):
        pairs.append(("episode", fact["episode_id"]))

    lines = _frontmatter(pairs)
    lines += ["", f"# {_clip(fact['content'])}", ""]
    lines.append(f"- State: {fact['status']}")
    lines.append(f"- Kind: {fact['kind']}")
    lines.append(f"- Recorded: {clock.local_date(fact['created_at'])}")
    lines.append(f"- Confidence: {fact['confidence']:.2f}")
    lines.append(f"- Confirmed by user: {'yes' if fact['confirmed_by_user'] else 'no'}")
    lines.append(f"- Session: [[{day}|{day}]]" if day else "- Session: —")
    lines.append(
        f"- Replaces: [[{replaces['id']}|{_clip(replaces['content'])}]]"
        if replaces else "- Replaces: —"
    )
    if replaced_by:
        lines.append(f"- Replaced by: [[{replaced_by['id']}|{_clip(replaced_by['content'])}]]")
    elif successor_withheld:
        lines.append("- Replaced by: — (successor not published)")
    else:
        lines.append("- Replaced by: —")
    if mentions:
        lines.append("- Mentions: " + ", ".join(
            f"[[{entity['slug']}|{entity['name']}]]" for entity in mentions
        ))
    else:
        lines.append("- Mentions: —")
    return "\n".join(lines) + "\n"


def _render_entity(entity: dict, facts: list[dict], days: list[str]) -> str:
    aliases = [alias.replace(",", " ").replace("[", " ").replace("]", " ")
               for alias in entity["aliases"]]
    pairs: list[tuple[str, object]] = [
        ("aria", "true"),
        ("derived", "true"),
        ("generator", GENERATOR),
        ("kind", "entity"),
        ("slug", entity["slug"]),
        ("entity_kind", entity["kind"]),
    ]
    if aliases:
        pairs.append(("aliases", "[" + ", ".join(aliases) + "]"))
    pairs.append(("enabled", "true"))

    lines = _frontmatter(pairs)
    lines += ["", f"# {entity['name']}", ""]
    if aliases:
        lines += [f"Aliases: {', '.join(aliases)}", ""]

    lines += ["## Facts", ""]
    for fact in facts:
        lines.append(f"- [[{fact['id']}|{_clip(fact['content'])}]]")
    lines.append("")

    if days:
        lines += ["## Days", ""]
        for day in days:
            lines.append(f"- [[{day}|{day}]]")
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


def build_files(conn, entities: list[dict] | None = None) -> dict[str, str]:
    episodes = _dicts(conn.execute(
        "select id, title, summary, started_at from episodes "
        "order by started_at, rowid"
    ))
    facts = _dicts(conn.execute(
        "select id, kind, content, status, confidence, confirmed_by_user, "
        "created_at, episode_id, supersedes_id from memories "
        "where status in ('active','superseded') "
        f"and kind in ({','.join('?' for _ in PROPOSITION_KINDS)}) "
        "order by created_at, rowid", PROPOSITION_KINDS
    ))

    day_of_episode = {e["id"]: clock.local_date(e["started_at"]) for e in episodes}
    days = sorted({clock.local_date(e["started_at"]) for e in episodes})
    diaries = _load_diaries(conn)

    by_day: dict[str, list[dict]] = {day: [] for day in days}
    for episode in episodes:
        by_day[clock.local_date(episode["started_at"])].append(episode)

    by_id = {fact["id"]: fact for fact in facts}
    withheld_successors = {
        row["supersedes_id"] for row in _dicts(conn.execute(
            "select supersedes_id from memories "
            "where status in ('rejected','archived') and supersedes_id is not null"
        ))
    }
    active_by_episode: dict[str, list[dict]] = {}
    for fact in facts:
        if fact["status"] == "active" and fact["episode_id"]:
            active_by_episode.setdefault(fact["episode_id"], []).append(fact)

    entities = [entity for entity in (entities or []) if entity["enabled"]]
    mentions_by_fact: dict[str, list[dict]] = {}
    facts_by_entity: dict[str, list[dict]] = {}
    for fact in facts:
        hits = [entity for entity in entities if _mentions(fact["content"], entity["name"])]
        mentions_by_fact[fact["id"]] = hits
        for entity in hits:
            facts_by_entity.setdefault(entity["slug"], []).append(fact)

    files: dict[str, str] = {}

    for index, day in enumerate(days):
        day_episodes = by_day[day]
        recorded: list[dict] = []
        for episode in day_episodes:
            recorded.extend(active_by_episode.get(episode["id"], []))
        recorded.sort(key=lambda f: (f["created_at"], f["id"]))
        prev_day = days[index - 1] if index > 0 else None
        next_day = days[index + 1] if index + 1 < len(days) else None
        files[f"Journal/{day}.md"] = _render_journal(
            day, day_episodes, recorded, prev_day, next_day,
            diary=diaries.get(day),
        )

    for fact in facts:
        day = day_of_episode.get(fact["episode_id"] or "")
        if day not in by_day:
            day = None
        replaces = by_id.get(fact["supersedes_id"] or "")
        replaced_by = next(
            (item for item in facts if item["supersedes_id"] == fact["id"]), None
        )
        files[f"Facts/{fact['id']}.md"] = _render_fact(
            fact, day, replaces, replaced_by,
            mentions=mentions_by_fact[fact["id"]],
            successor_withheld=(
                replaced_by is None
                and fact["status"] == "superseded"
                and fact["id"] in withheld_successors
            ),
        )

    for entity in entities:
        related = facts_by_entity.get(entity["slug"], [])
        if not related:
            continue
        days = sorted({
            day_of_episode.get(fact["episode_id"] or "") for fact in related
        } - {None})
        files[f"Entities/{entity['slug']}.md"] = _render_entity(entity, related, days)

    return files


def _load_diaries(conn) -> dict[str, str]:
    try:
        rows = _dicts(conn.execute("select date, text from diaries"))
    except sqlite3.OperationalError:
        return {}
    return {row["date"]: row["text"] for row in rows}


def _load_manifest(root: pathlib.Path) -> dict[str, str]:
    path = root / MANIFEST_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = data.get("files")
    return files if isinstance(files, dict) else {}


def _save_manifest(root: pathlib.Path, files: dict[str, str]) -> None:
    path = root / MANIFEST_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"generator": GENERATOR, "files": dict(sorted(files.items()))}
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n",
    )


def export(conn, root: str | os.PathLike | None = None, *,
           force: bool = False, entities: list[dict] | None = None) -> dict:
    target_root = vault_root(root)
    if entities is None:
        entities = load_entities(target_root)
    files = build_files(conn, entities)
    manifest = _load_manifest(target_root)

    written: list[str] = []
    unchanged: list[str] = []
    skipped: list[str] = []
    failed: list[dict] = []

    for relative in sorted(files):
        content = files[relative]
        digest = _sha(content)
        target = target_root / relative

        try:
            if target.exists():
                on_disk = _sha(target.read_text(encoding="utf-8"))
                if on_disk == digest:
                    unchanged.append(relative)
                    manifest[relative] = digest
                    continue
                if not force and manifest.get(relative) != on_disk:
                    skipped.append(relative)
                    continue

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
            written.append(relative)
            manifest[relative] = digest
        except OSError as exc:
            failed.append({"path": relative, "error": str(exc)})

    _save_manifest(target_root, manifest)
    return {
        "root": str(target_root),
        "written": written,
        "unchanged": unchanged,
        "skipped": skipped,
        "failed": failed,
        "files": files,
        "entities": len(entities),
    }
