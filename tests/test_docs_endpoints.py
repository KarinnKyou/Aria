
import pathlib
import re

from src.backend import main

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOC = ROOT / "contracts" / "events.md"

ENDPOINT = re.compile(r"`(GET|POST|PATCH|DELETE)\s+(/[^`\s]+)`")
PARAM = re.compile(r"\{[^}]+\}")


def _norm(path: str) -> str:
    return PARAM.sub("{}", path)


def _routes() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for route in main.app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if not methods or not path:
            continue
        for method in methods:
            if method in ("GET", "POST", "PATCH", "DELETE"):
                found.add((method, _norm(path)))
    return found


def test_documented_endpoints_exist():
    text = DOC.read_text(encoding="utf-8")
    documented = ENDPOINT.findall(text)
    assert documented, "contracts/events.md 里没有解析到任何端点"

    implemented = _routes()
    missing = [
        f"{method} {path}"
        for method, path in documented
        if (method, _norm(path)) not in implemented
    ]
    assert not missing, "说明书列了但代码没有：" + "、".join(missing)
