
from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGES = ("fastapi", "uvicorn", "httpx", "jsonschema", "pytest",
            "kokoro_onnx", "onnxruntime", "soundfile")


def _http(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'ok' if ok else 'FAIL'}] {name}{('  ' + detail) if detail else ''}")
        if not ok:
            failures += 1

    check("Python", sys.version_info >= (3, 13), sys.version.split()[0])
    for package in PACKAGES:
        check(f"包 {package}", importlib.util.find_spec(package) is not None)
    check("requirements.txt", (ROOT / "requirements.txt").exists())
    check("前端依赖", (ROOT / "frontend" / "node_modules").exists())
    check("git 版本库", (ROOT / ".git").exists())

    keys_path = ROOT / "var" / "keys.json"
    wanted = ("ARIA_TAVILY_KEY", "ARIA_OPENWEATHER_KEY", "ARIA_GROQ_KEY")
    if not keys_path.exists():
        check("密钥文件", False, f"缺 {keys_path}")
    else:
        try:
            data = json.loads(keys_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            check("密钥文件", False, f"{keys_path}（{error}）")
        else:
            if not isinstance(data, dict):
                check("密钥文件", False, "顶层必须是对象")
            else:
                present = [name for name in wanted
                           if isinstance(data.get(name), str) and data[name].strip()]
                missing = [name for name in wanted if name not in present]
                detail = f"{len(present)}/3 已配置"
                if missing:
                    detail += f"；缺 {', '.join(missing)}"
                check("密钥文件", not missing, detail)

    proc = subprocess.run([sys.executable, "-m", "pip", "check"],
                          capture_output=True, text=True)
    check("pip check", proc.returncode == 0,
          ((proc.stdout or "") + (proc.stderr or "")).strip()[:200])

    if _http("http://127.0.0.1:8420/health"):
        check("后端 8420", True)
    else:
        print("[--] 后端 8420 未运行（本地检查不要求）")

    print()
    print(f"失败项：{failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
