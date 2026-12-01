
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

STATES = ("idle", "thinking", "speaking")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Machine:
    state: str = "idle"
    pending_notices: list[str] = field(default_factory=list)
    turn: str | None = None
    history: list[tuple[str, str, str]] = field(default_factory=list)


    def _to(self, new: str, reason: str, effects: list[str]) -> list[str]:
        self.history.append((self.state, new, reason))
        self.state = new
        return effects


    def user_input(self, text: str = "") -> list[str]:
        effects: list[str] = []
        if self.state == "speaking":
            effects.append("stop_audio")
        if self.state == "thinking" and self.turn:
            effects.append("cancel_turn")

        self.turn = f"turn_{len(self.history)}"
        effects.append("start_turn")
        return self._to("thinking", "收到输入", effects)

    def text_done(self) -> list[str]:
        if self.state != "thinking":
            return []
        return self._to("speaking", "文本生成完成", ["speak"])

    def speech_done(self) -> list[str]:
        if self.state != "speaking":
            return []
        if self.pending_notices:
            self.pending_notices.pop(0)
            return self._to("speaking", "播报排队的通知", ["speak_notice"])
        return self._to("idle", "播放结束", ["stop_audio"])

    def task_done(self, task_id: str) -> list[str]:
        if self.state == "speaking":
            self.pending_notices.append(task_id)
            return ["enqueue_notice"]
        return self._to("speaking", f"任务 {task_id} 完成，主动汇报", ["speak_notice"])

    def turn_failed(self) -> list[str]:
        if self.state != "thinking":
            return []
        return self._to("idle", "本轮回合失败", ["report_error"])


    def transitions(self) -> list[tuple[str, str, str]]:
        return list(self.history)


class Session:

    def __init__(self, bus=None, machine: Machine | None = None) -> None:
        self.bus = bus
        self.machine = machine if machine is not None else Machine()
        self.since = now_iso()
        self.reason = "boot"
        self.effects: list[str] = []

    @property
    def state(self) -> str:
        return self.machine.state

    def snapshot(self) -> dict:
        return {"state": self.machine.state, "since": self.since, "reason": self.reason}

    def emit(self) -> dict:
        payload = self.snapshot()
        if self.bus is not None:
            self.bus.publish("aria.state", payload)
        return payload

    def dispatch(self, action: str, *args) -> list[str]:
        before = self.machine.state
        self.effects = list(getattr(self.machine, action)(*args))
        if self.machine.state != before:
            self.since = now_iso()
            self.reason = self.machine.history[-1][2]
            self.emit()
        return self.effects

    def reset(self) -> None:
        self.machine = Machine()
        self.since = now_iso()
        self.reason = "boot"
        self.effects = []
