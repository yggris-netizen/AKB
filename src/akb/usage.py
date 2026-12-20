"""Дневной лимит облачных запросов. Локальные модели лимитом не ограничиваются."""
from __future__ import annotations

import json
import os
import threading
from datetime import date
from pathlib import Path

DEFAULT_LIMIT = 20
_LOCK = threading.Lock()


def limit_from_env() -> int:
    try:
        return max(0, int(os.environ.get("AKB_CLOUD_DAILY_LIMIT", DEFAULT_LIMIT)))
    except ValueError:
        return DEFAULT_LIMIT


class DailyBudget:
    def __init__(self, path: Path, limit: int, today=date.today):
        self.path, self.limit, self._today = Path(path), limit, today

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def used(self) -> int:
        data = self._read()
        return int(data.get("count", 0)) if data.get("day") == self._today().isoformat() else 0

    def left(self) -> int:
        return max(0, self.limit - self.used())

    def spend(self) -> None:
        """Записывает один облачный запрос (после успешного обращения)."""
        with _LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"day": self._today().isoformat(), "count": self.used() + 1}), encoding="utf-8")
            os.replace(tmp, self.path)
