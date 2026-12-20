"""Реестр учебных программ: несколько программ на одной библиотеке книг.

Основная программа `ai_ml` остаётся на прежних местах: `learning/program.json`
и `data/learning/progress.json`. Остальные лежат в `data/learning/programs/<id>/`
(`program.json`, `progress.json`). Список и активная программа хранятся в
`data/learning/programs.json`; без этого файла реестр виртуальный и содержит одну `ai_ml`.
Основная база здесь не используется.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, NamedTuple

DEFAULT_ID = "ai_ml"
DEFAULT_TITLE = "ИИ и машинное обучение"
STATUSES = ("active", "draft", "archived")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_LOCK = threading.Lock()


class ProgramError(Exception):
    """Ошибка реестра; `status` — код для HTTP-ответа."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProgramInfo:
    id: str
    title: str
    domain: str
    level: str
    status: str
    created_at: str | None
    available: bool

    def as_dict(self) -> dict:
        return asdict(self)


class ProgramPaths(NamedTuple):
    program: Path
    progress: Path


def valid_id(program_id: object) -> bool:
    return isinstance(program_id, str) and bool(_ID_RE.fullmatch(program_id))


def _check_id(program_id: str) -> str:
    if not valid_id(program_id):
        raise ProgramError("Некорректный id программы: латиница в нижнем регистре, цифры, «_» и «-», до 40 знаков")
    return program_id


class ProgramStore:
    def __init__(self, root: Path, default_program: Path):
        """root — data/learning; default_program — путь к learning/program.json."""
        self.root = Path(root)
        self.default_program = Path(default_program)
        self.registry_path = self.root / "programs.json"
        self.programs_dir = self.root / "programs"

    # -------------------------------------------------------------- файл реестра

    def _read(self) -> dict:
        if not self.registry_path.exists():
            return {}
        try:
            data = json.loads(self.registry_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise ProgramError(f"programs.json не читается, файл не изменён: {error}", 500) from None
        if not isinstance(data, dict):
            raise ProgramError("programs.json: ожидался объект, файл не изменён", 500)
        return data

    def _write(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        if self.registry_path.exists():
            shutil.copy2(self.registry_path, self.registry_path.with_suffix(".bak"))
        os.replace(tmp, self.registry_path)

    # ------------------------------------------------------------------- чтение

    def _program_file(self, program_id: str) -> Path:
        if program_id == DEFAULT_ID:
            return self.default_program
        return self.programs_dir / program_id / "program.json"

    def list(self) -> list[ProgramInfo]:
        data = self._read()
        items = [ProgramInfo(DEFAULT_ID, DEFAULT_TITLE, "ai", "начальный", "active", None,
                             self.default_program.is_file())]
        seen = {DEFAULT_ID}
        for entry in data.get("programs", []):
            program_id = entry.get("id") if isinstance(entry, dict) else None
            if not valid_id(program_id) or program_id in seen:
                continue
            status = entry.get("status")
            items.append(ProgramInfo(
                program_id, str(entry.get("title") or program_id), str(entry.get("domain") or ""),
                str(entry.get("level") or ""), status if status in STATUSES else "draft",
                entry.get("created_at"), self._program_file(program_id).is_file()))
            seen.add(program_id)
        if self.programs_dir.is_dir():
            for folder in sorted(self.programs_dir.iterdir()):
                if (folder.is_dir() and valid_id(folder.name) and folder.name not in seen
                        and (folder / "program.json").is_file()):
                    items.append(ProgramInfo(folder.name, folder.name, "", "", "active", None, True))
                    seen.add(folder.name)
        return items

    def active_id(self) -> str:
        """Активная программа; при неверной записи или пропавшем файле — основная."""
        wanted = self._read().get("active")
        for info in self.list():
            if info.id == wanted and info.available:
                return info.id
        return DEFAULT_ID

    def resolve(self, program: str | None = None) -> tuple[str, ProgramPaths]:
        """program=None — активная. Возвращает (id, пути программы и прогресса)."""
        program_id = _check_id(program) if program else self.active_id()
        if program_id not in {info.id for info in self.list()}:
            raise ProgramError("Программа не найдена", 404)
        return program_id, self.paths(program_id)

    def paths(self, program_id: str) -> ProgramPaths:
        _check_id(program_id)
        if program_id == DEFAULT_ID:
            return ProgramPaths(self.default_program, self.root / "progress.json")
        folder = self.programs_dir / program_id
        return ProgramPaths(folder / "program.json", folder / "progress.json")

    # ------------------------------------------------------------------- запись

    def activate(self, program_id: str) -> str:
        _check_id(program_id)
        with _LOCK:
            found = {info.id: info for info in self.list()}
            if program_id not in found:
                raise ProgramError("Программа не найдена", 404)
            if not found[program_id].available:
                raise ProgramError("Файл программы не найден", 404)
            data = self._read()
            data["active"] = program_id
            data.setdefault("programs", [])
            self._write(data)
        return program_id

    def remove(self, program_id: str, move: Callable[[Path], object]) -> None:
        """Убирает программу: папку переносит `move` (в карантин), запись уходит из реестра."""
        _check_id(program_id)
        if program_id == DEFAULT_ID:
            raise ProgramError("Основную программу нельзя удалить")
        with _LOCK:
            if program_id not in {info.id for info in self.list()}:
                raise ProgramError("Программа не найдена", 404)
            data = self._read()
            folder = self.programs_dir / program_id
            if folder.exists():
                move(folder)
            data["programs"] = [entry for entry in data.get("programs", [])
                                if not (isinstance(entry, dict) and entry.get("id") == program_id)]
            if data.get("active") == program_id:
                data["active"] = DEFAULT_ID
            self._write(data)

    def register(self, program_id: str, title: str, *, domain: str = "", level: str = "",
                 status: str = "draft", program: dict | None = None) -> ProgramInfo:
        """Добавляет программу в реестр; program.json пишется, только если его ещё нет."""
        _check_id(program_id)
        if program_id == DEFAULT_ID:
            raise ProgramError("id ai_ml занят основной программой")
        if status not in STATUSES:
            raise ProgramError(f"Статус должен быть один из: {', '.join(STATUSES)}")
        with _LOCK:
            if program_id in {info.id for info in self.list()}:
                raise ProgramError("Программа с таким id уже есть", 409)
            data = self._read()
            file = self._program_file(program_id)
            if program is not None:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(json.dumps(program, ensure_ascii=False, indent=1), encoding="utf-8")
            entry = {"id": program_id, "title": title, "domain": domain, "level": level,
                     "status": status, "created_at": datetime.now().isoformat(timespec="seconds")}
            data.setdefault("programs", []).append(entry)
            self._write(data)
        return ProgramInfo(program_id, title, domain, level, status, entry["created_at"], file.is_file())
