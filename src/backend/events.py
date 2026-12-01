
from __future__ import annotations

import asyncio
import collections
import json

HEARTBEAT_S = 15
DEFAULT_CAPACITY = 256
QUEUE_MAX = 1024

Message = tuple[str, str, dict]


def frame(msg: Message) -> str:
    eid, event, data = msg
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"id: {eid}\nevent: {event}\ndata: {body}\n\n"


class EventBus:
    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        self._log: collections.deque[Message] = collections.deque(maxlen=capacity)
        self._subs: set[asyncio.Queue[Message]] = set()
        self._next_id = 1
        self.dropped = 0


    def publish(self, event: str, data: dict) -> str:
        msg = self.allocate(event, data)
        for queue in list(self._subs):
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                queue.put_nowait(msg)
                self.dropped += 1
        return msg[0]

    def allocate(self, event: str, data: dict) -> Message:
        msg: Message = (str(self._next_id), event, data)
        self._next_id += 1
        self._log.append(msg)
        return msg


    def subscribe(self, last_event_id: str | None = None) -> tuple[asyncio.Queue[Message], list[Message]]:
        queue: asyncio.Queue[Message] = asyncio.Queue(maxsize=QUEUE_MAX)
        self._subs.add(queue)
        return queue, self.replay(last_event_id)

    def unsubscribe(self, queue: asyncio.Queue[Message]) -> None:
        self._subs.discard(queue)

    def replay(self, last_event_id: str | None) -> list[Message]:
        if not last_event_id:
            return []
        try:
            last = int(last_event_id)
        except ValueError:
            return []
        return [m for m in self._log if int(m[0]) > last]

    def history(self) -> list[Message]:
        return list(self._log)


    def reset(self) -> None:
        self._log.clear()
        self._next_id = 1
        self.dropped = 0
