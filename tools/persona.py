
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["show", "set"])
    parser.add_argument("--mood")
    parser.add_argument("--relationship")
    parser.add_argument("--note")
    args = parser.parse_args()

    layer = MemoryLayer(connect(ROOT / "var" / "aria.db"))
    if args.action == "set":
        layer.set_persona(mood=args.mood, relationship=args.relationship,
                          note=args.note)
    for key, value in layer.get_persona().items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
