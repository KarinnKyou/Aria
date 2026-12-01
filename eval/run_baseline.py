
from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
PY = sys.executable


def _model_up() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=2) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def run(name: str, args: list[str], timeout: int = 300) -> dict:
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                          timeout=timeout)
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    print(f"[{'ok' if proc.returncode == 0 else 'FAIL'}] {name}")
    return {"name": name, "code": proc.returncode, "output": output}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-model", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "eval" / "baseline.md"))
    args = parser.parse_args()

    checks: list[dict] = [
        run("契约与 DDL", [PY, "verify.py"]),
        run("后端测试", [PY, "-m", "pytest", "tests", "-q"]),
        run("备份恢复演练", [PY, "tools/backup_restore_drill.py"]),
        run("依赖一致性", [PY, "-m", "pip", "check"]),
    ]

    model = not args.skip_model and _model_up()
    if model:
        checks.append(run("记忆提取", [PY, "eval/run_extraction.py"], timeout=600))
        checks.append(run("矛盾消解", [PY, "eval/run_conflict.py"], timeout=600))
    else:
        checks.append({"name": "记忆提取", "code": None,
                       "output": "skipped：8080 上没有模型"})
        checks.append({"name": "矛盾消解", "code": None,
                       "output": "skipped：8080 上没有模型"})

    stamp = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
    lines = [f"# 评测基线 {stamp}", "",
             "| 检查 | 退出码 | 摘要 |", "|---|---|---|"]
    failed = 0
    for check in checks:
        code = check["code"]
        if code is None:
            summary = "skipped"
        elif code == 0:
            summary = "通过"
        else:
            summary = "失败"
            failed += 1
        lines.append(f"| {check['name']} | {code if code is not None else '—'} | {summary} |")
    lines += ["", "## 原始输出", ""]
    for check in checks:
        lines += [f"### {check['name']}", "", "```",
                  check["output"][-6000:] or "(空)", "```", ""]

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"基线写入：{out}")
    print(f"失败项：{failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
