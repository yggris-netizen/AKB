"""Перенос в карантин вместо удаления: файлы проекта не удаляются (правило AKB).

Всё, что владелец «удаляет» в интерфейсе, переезжает в `<карантин>/<дата>/<вид>/`; восстановить можно,
переместив обратно. Каждое действие дописывается в `<карантин>/<дата>/actions.log` (одна JSON-строка:
время, вид, откуда, куда, адрес клиента, пометка).
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path


class QuarantineError(Exception):
    """Не удалось перенести: карантин недоступен или объект пропал."""


def move(path: Path, kind: str, root: Path, *, actor: str = "", note: str = "") -> Path:
    src = Path(path)
    if not src.exists():
        raise QuarantineError(f"Нечего переносить: {src.name}")
    day_dir = Path(root) / datetime.now().strftime("%Y-%m-%d")
    folder = day_dir / kind
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise QuarantineError(f"Карантин недоступен ({root}): {error}") from None
    target = folder / src.name
    n = 2
    while target.exists():
        target = folder / f"{src.name}_{n}"
        n += 1
    try:
        shutil.move(str(src), str(target))
    except OSError as error:
        raise QuarantineError(f"Не удалось перенести {src.name} в карантин: {error}") from None
    record = {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind,
              "from": str(src), "to": str(target), "actor": actor, "note": note}
    try:
        with open(day_dir / "actions.log", "a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass  # журнал вспомогательный: сам перенос уже выполнен
    return target


def get_quarantine_dir() -> Path:
    """Quarantine root (FastAPI dependency): AKB_QUARANTINE_DIR, default ~/akb_quarantine."""
    return Path(os.getenv("AKB_QUARANTINE_DIR", str(Path.home() / "akb_quarantine")))
