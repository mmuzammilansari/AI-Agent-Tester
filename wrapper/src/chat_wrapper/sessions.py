"""In-memory conversation memory for session_id callers: last N turns, expires after a while,
at most max_sessions kept (least recently used dropped first). One process only, like the
tester's demo bot; a restart forgets everything, which is fine for testing."""
import time
from collections import OrderedDict

Message = dict[str, str]


class SessionStore:
    def __init__(self, max_turns: int, ttl_s: float, max_sessions: int):
        self.max_msgs = max_turns * 2
        self.ttl = ttl_s
        self.max_sessions = max_sessions
        self._data: OrderedDict[str, tuple[float, list[Message]]] = OrderedDict()

    def _expire(self) -> None:
        now = time.monotonic()
        for sid in [s for s, (t, _) in self._data.items() if now - t > self.ttl]:
            del self._data[sid]

    def get(self, sid: str) -> list[Message]:
        self._expire()
        if sid not in self._data:
            return []
        self._data.move_to_end(sid)
        return list(self._data[sid][1])

    def add(self, sid: str, user: str, assistant: str) -> None:
        if self.max_msgs == 0:
            return
        msgs = self.get(sid) + [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
        self._data[sid] = (time.monotonic(), msgs[-self.max_msgs:])
        self._data.move_to_end(sid)
        while len(self._data) > self.max_sessions:
            self._data.popitem(last=False)

    def __len__(self) -> int:
        return len(self._data)
