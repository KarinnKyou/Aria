"""Memory about "the two of us": decidable milestones, not appraisals written by the model.

`architecture.md §6.2` defines `relationship` as "relationship nodes / milestone events /
no decay", but no write code existed from the first schema on (measured: 0 rows). This
module supplies the producer.

Three hard constraints, all learned when the reflection task was deleted (ADR 0040):

1. **Rule-triggered, not model-judged.** A model summarising "the relationship" produces
   unfalsifiable sentences such as "Master often reads silence as rejection", and they
   take up injection budget in the memory store.
2. **Record only the first occurrence.** A milestone means "the first time"; repeats only
   dilute it.
3. **Every row carries source_msg_id.** One click back to the original words: the
   enforcement point of "memory must have evidence".

Content comes from templates, never the model — numbers and dates are not its to write.
"""

from __future__ import annotations

import re

MILESTONES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "affection",
        re.compile(r"\b(?:i|i do)\s+(?:really\s+)?(?:like|love|trust|need)\s+you\b"
                   r"|我喜欢你|我爱你|我信你", re.I),
        "The user first expressed affection toward Aria.",
    ),
    (
        "gratitude",
        re.compile(r"\bthank(?:s|\s+you)\b|谢谢|多谢", re.I),
        "The user first thanked Aria.",
    ),
    (
        "correction",
        re.compile(r"\byou(?:'re| are)\s+wrong\b|\bthat(?:'s| is)\s+wrong\b"
                   r"|你错了|这不对|说错了", re.I),
        "The user first corrected Aria.",
    ),
)

KIND = "relationship"


def detect(text: str) -> tuple[str, str] | None:
    """Recognise one milestone, returning (name, content template); None if nothing matches.

    It returns on the first hit: a sentence that both thanks and confesses records only the
    earlier one, never both. MILESTONES order decides precedence.
    """
    if not text:
        return None
    for name, pattern, content in MILESTONES:
        if pattern.search(text):
            return name, content
    return None


def already_recorded(layer, content: str) -> bool:
    row = layer.conn.execute(
        "select 1 from memories where kind = ? and content = ? limit 1",
        (KIND, content),
    ).fetchone()
    return row is not None


def record(layer, text: str, source_msg_id: str | None) -> str | None:
    """Write a relationship memory for a recognised milestone and return its id, else None.

    None also when the milestone was already recorded. No source_msg_id means no row — a
    milestone must trace back to the original words, or it is just an assertion.
    """
    if source_msg_id is None:
        return None
    found = detect(text)
    if found is None:
        return None
    name, content = found
    if already_recorded(layer, content):
        return None
    return layer.add_memory(content, kind=KIND, source_msg_id=source_msg_id,
                            confidence=0.9, salience=0.7)
