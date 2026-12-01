
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.extract import ConflictResolver, MemoryExtractor  # noqa: E402
from src.backend.llm import LlamaLLM  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402

CASES = ROOT / "eval" / "conflict_cases.json"
WORK = ROOT / "var" / "tmp"


def _has(contents: list[str], needle: str) -> bool:
    return any(needle.lower() in item.lower() for item in contents)


async def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    llm = LlamaLLM(temperature=0.0)
    passed = 0
    failures: list[str] = []

    for index, case in enumerate(cases, start=1):
        folder = pathlib.Path(tempfile.mkdtemp(prefix="conflict_", dir=WORK))
        try:
            memory = MemoryLayer(connect(folder / "aria.db"))
            for seed in case["seed"]:
                memory.add_memory(seed, confirmed_by_user=True)
            msg_id = memory.add_message("user", case["say"])
            extractor = MemoryExtractor(
                memory, llm, resolver=ConflictResolver(memory, llm)
            )
            await extractor.apply(case["say"], msg_id)

            active = [m["content"] for m in memory.list_memories(status="active")]
            superseded = [m["content"] for m in memory.list_memories(status="superseded")]
        finally:
            shutil.rmtree(folder, ignore_errors=True)

        missing = [w for w in case["active"] if not _has(active, w)]
        leaked = [w for w in case["gone"] if _has(active, w)]
        not_superseded = [w for w in case["gone"] if not _has(superseded, w)]
        ok = not missing and not leaked and not not_superseded
        passed += ok

        print(f"  {'ok  ' if ok else 'FAIL'} #{index:02d} {case['note']}")
        print(f"        active={active}")
        if not ok:
            detail = []
            if missing:
                detail.append(f"缺 {missing}")
            if leaked:
                detail.append(f"未替代 {leaked}")
            if not_superseded:
                detail.append(f"没进 superseded {not_superseded}")
            print(f"        {'；'.join(detail)}")
            failures.append(case["say"])

    print()
    print(f"通过 {passed}/{len(cases)}")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
