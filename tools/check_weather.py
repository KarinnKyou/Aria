
from __future__ import annotations

import asyncio
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend import weather  # noqa: E402

TEXT = "What is the weather in Wuhan tomorrow?"


async def main() -> int:
    print("key set:", bool(weather.OPENWEATHER_KEY))
    print("place:", weather.extract_place(TEXT))
    print("answer:", await weather.answer(TEXT))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
