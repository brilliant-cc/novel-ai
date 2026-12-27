from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from .models import ChatSession


@dataclass
class RuntimeState:
    sessions: list[ChatSession]

    def to_dict(self) -> dict:
        return {"sessions": [session.to_dict() for session in self.sessions]}

    @classmethod
    def from_dict(cls, data: dict) -> "RuntimeState":
        return cls(sessions=[ChatSession.from_dict(item) for item in data.get("sessions", [])])


class SessionStore:
    def __init__(self, session_file: Path) -> None:
        self.session_file = session_file
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        tmp = self._tmp_path()
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    def _tmp_path(self) -> Path:
        return self.session_file.with_suffix(self.session_file.suffix + ".tmp")

    def load(self) -> RuntimeState:
        with self._lock:
            if not self.session_file.exists():
                return RuntimeState(sessions=[])
            raw = self.session_file.read_text(encoding="utf-8-sig")
            if not raw.strip():
                return RuntimeState(sessions=[])
            return RuntimeState.from_dict(json.loads(raw))

    def save(self, sessions: list[ChatSession]) -> None:
        payload = RuntimeState(sessions=sessions).to_dict()
        data = json.dumps(payload, ensure_ascii=False, indent=2)
        tmp = self._tmp_path()
        with self._lock:
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, self.session_file)
