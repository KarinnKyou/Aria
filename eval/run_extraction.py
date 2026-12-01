
from __future__ import annotations

import asyncio
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend.extract import MemoryExtractor, should_extract  # noqa: E402
from src.backend.llm import LlamaLLM  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402

CASES = ROOT / "eval" / "extraction_cases.json"


class _Layer:

    def __init__(self) -> None:
        self.contents: list[str] = []

    def has_active(self, content: str) -> bool:
        return content.lower() in {c.lower() for c in self.contents}

    def add_memory(self, content: str, **_: object) -> str:
        self.contents.append(content)
        return content


async def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    llm = LlamaLLM(temperature=0.0)
    layer = _Layer()
    extractor = MemoryExtractor(memory=layer, llm=llm)  # type: ignore[arg-type]

    passed = leaked = 0
    total_facts = 0
    failures: list[str] = []

    for index, case in enumerate(cases, start=1):
        text = case["text"]
        facts: list[str] = []
        if should_extract(text):
            facts = await extractor.extract(text)
        total_facts += len(facts)

        joined = " ".join(facts).lower()
        missing = [w for w in case.get("want", []) if w.lower() not in joined]
        bad = [w for w in case.get("forbid", []) if w.lower() in joined]
        leaked += len(bad)

        ok = not missing and not bad
        passed += ok
        mark = "ok  " if ok else "FAIL"
        detail = ""
        if missing:
            detail += f" 缺：{missing}"
        if bad:
            detail += f" 泄漏：{bad}"
        print(f"  {mark} #{index:02d} {case.get('note', ''):12s} {facts}")
        if detail:
            print(f"        {detail}")
            failures.append(f"#{index} {text}")

    print()
    print(f"通过 {passed}/{len(cases)}，泄漏 {leaked}，共抽出 {total_facts} 条 "
          f"（平均 {total_facts / len(cases):.2f} 条/句）")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
