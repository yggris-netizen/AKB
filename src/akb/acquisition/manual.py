"""Ручная загрузка PDF: предпроверка и передача в обычный приём.

Основная база только читается (через переданный reader). Загруженный файл в базу не попадает:
подтверждённый переносится в data/inbox, дальше обычный `akb ingest` с пробным прогоном и
вашим «да». Ничего не удаляется: отклонённое уходит в rejected/, сканы ждут в needs_ocr/.

Папки в data/acquisition/: manual_staging (годные к приёму и дубли), needs_ocr, rejected.
Рядом с файлом `<sha256>.pdf` лежит `<sha256>.json` с результатом проверки.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol

from .. import routing

UPLOAD_LIMIT = 1024 ** 3  # байт, один файл
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_BAD_CHARS = re.compile(r"[^\w .,()\-]")
_LOCK = threading.Lock()

STAGED, SENT, REJECTED = "staged", "sent_to_inbox", "rejected"

# почему файл нельзя передать дальше (на приём или в inbox)
NOT_READY = {
    "sent_to_inbox": "Файл уже передан в приём",
    "rejected": "Файл отклонён",
    "duplicate": "Такая книга уже есть в базе",
    "needs_ocr": "Нужен скан-OCR: в приём передаются только файлы с текстовым слоем",
    "unreadable": "Файл не читается",
}


class UploadError(Exception):
    """Ошибка загрузки; `status` — код для HTTP-ответа."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class Reader(Protocol):
    def book_id_by_sha(self, sha: str) -> str | None: ...
    def book(self, book_id: str) -> Any: ...


def safe_name(name: str) -> str:
    """Имя файла для inbox: без путей и опасных знаков, всегда .pdf (имя помогает приёму угадать автора)."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    stem = base[:-4] if base.lower().endswith(".pdf") else base
    stem = _BAD_CHARS.sub("_", stem).strip(" ._") or "book"
    return stem[:150].rstrip(" ._") + ".pdf"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class UploadSink:
    """Приёмник потока: пишет во временный файл, считает sha256, следит за размером."""

    def __init__(self, owner: "ManualUpload", limit: int):
        self._owner = owner
        self._limit = limit
        owner.staging.mkdir(parents=True, exist_ok=True)
        self.path = owner.staging / f".upload-{uuid.uuid4().hex}.tmp"
        self._file = self.path.open("wb")
        self._hash = hashlib.sha256()
        self._head = b""
        self.size = 0

    def write(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.size += len(chunk)
        if self.size > self._limit:
            self.abort()
            raise UploadError("Файл слишком большой", 413)
        if len(self._head) < 5:
            self._head = (self._head + chunk)[:5]
        self._hash.update(chunk)
        self._file.write(chunk)

    def abort(self) -> None:
        """Убирает только собственный временный файл загрузки."""
        if not self._file.closed:
            self._file.close()
        self.path.unlink(missing_ok=True)

    def finish(self, filename: str, reader: Reader) -> dict:
        self._file.close()
        if self.size == 0:
            self.abort()
            raise UploadError("Файл пустой")
        if not self._head.startswith(b"%PDF"):
            self.abort()
            raise UploadError("Это не PDF-файл")
        try:
            return self._owner._store(self.path, self._hash.hexdigest(), self.size, filename, reader)
        except BaseException:
            self.path.unlink(missing_ok=True)
            raise


class ManualUpload:
    def __init__(self, root: Path, inbox: Path):
        """root — data/acquisition; inbox — data/inbox."""
        self.root = Path(root)
        self.inbox = Path(inbox)
        self.staging = self.root / "manual_staging"
        self.needs_ocr = self.root / "needs_ocr"
        self.rejected = self.root / "rejected"

    def sink(self, limit: int = UPLOAD_LIMIT) -> UploadSink:
        return UploadSink(self, limit)

    # ------------------------------------------------------------ записи

    def _dirs(self) -> tuple[Path, Path, Path]:
        return self.staging, self.needs_ocr, self.rejected

    def _find(self, sha: str) -> tuple[Path, dict] | None:
        for folder in self._dirs():
            meta = folder / f"{sha}.json"
            if meta.is_file():
                try:
                    return folder, json.loads(meta.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    raise UploadError(f"Запись {sha[:12]} не читается", 500) from None
        return None

    @staticmethod
    def _duplicate(reader: Reader, sha: str) -> dict | None:
        book_id = reader.book_id_by_sha(sha)
        if not book_id:
            return None
        try:
            book = reader.book(book_id)
            return {"book_id": book_id, "title": book.title, "authors": book.authors}
        except LookupError:
            return {"book_id": book_id, "title": book_id, "authors": ""}

    @staticmethod
    def _status(rec: dict, duplicate: dict | None) -> str:
        if rec["state"] == SENT:
            return "sent_to_inbox"
        if rec["state"] == REJECTED:
            return "rejected"
        if duplicate:
            return "duplicate"
        if rec["route"] == routing.ROUTE_READY:
            return "ready"
        if rec["route"] == routing.ROUTE_UNREADABLE:
            return "unreadable"
        return "needs_ocr"

    def _describe(self, sha: str, rec: dict, reader: Reader) -> dict:
        duplicate = None if rec["state"] != STAGED else self._duplicate(reader, sha)
        return {
            "sha256": sha, "original_name": rec["original_name"], "size": rec["size"],
            "uploaded_at": rec["uploaded_at"], "status": self._status(rec, duplicate),
            "route": rec["route"], "reason": rec["reason"], "pages": rec.get("pages", 0),
            "text_ratio": rec.get("text_ratio", 0.0), "facts": rec.get("facts", {}),
            "duplicate_of": duplicate, "inbox_name": rec.get("inbox_name"),
        }

    def _store(self, tmp: Path, sha: str, size: int, filename: str, reader: Reader) -> dict:
        with _LOCK:
            found = self._find(sha)
            if found:  # тот же файл уже загружали: ничего не дублируем
                tmp.unlink(missing_ok=True)
                return self._describe(sha, found[1], reader)
            self.staging.mkdir(parents=True, exist_ok=True)
            first = self.staging / f"{sha}.pdf"
            os.replace(tmp, first)
            decision = routing.classify_pdf(first)
            if decision.route == routing.ROUTE_READY:
                folder = self.staging
            elif decision.route == routing.ROUTE_UNREADABLE:
                folder = self.rejected
            else:
                folder = self.needs_ocr
            if folder != self.staging:
                folder.mkdir(parents=True, exist_ok=True)
                shutil.move(str(first), str(folder / f"{sha}.pdf"))
            rec = {"sha256": sha, "original_name": safe_name(filename), "size": size,
                   "uploaded_at": _now(), "state": STAGED, "route": decision.route,
                   "reason": decision.reason, "pages": decision.pages,
                   "text_ratio": decision.text_ratio, "facts": decision.facts}
            _write_json(folder / f"{sha}.json", rec)
            return self._describe(sha, rec, reader)

    # ------------------------------------------------------------ действия

    def get(self, sha: str, reader: Reader) -> dict:
        found = self._require(sha)
        return self._describe(sha, found[1], reader)

    def _require(self, sha: str) -> tuple[Path, dict]:
        if not SHA_RE.match(sha):
            raise UploadError("Некорректный идентификатор файла")
        found = self._find(sha)
        if not found:
            raise UploadError("Файл не найден", 404)
        return found

    def list(self, reader: Reader) -> list[dict]:
        items = []
        for folder in self._dirs():
            if not folder.is_dir():
                continue
            for meta in folder.glob("*.json"):
                if SHA_RE.match(meta.stem):
                    found = self._find(meta.stem)
                    if found:
                        items.append(self._describe(meta.stem, found[1], reader))
        return sorted(items, key=lambda item: item["uploaded_at"], reverse=True)

    def remove(self, sha: str, reader: Reader, move: Callable[[Path], object]) -> dict:
        """Убирает ненужную запись: `<sha>.pdf` и `<sha>.json` переносит `move` (в карантин)."""
        with _LOCK:
            folder, rec = self._require(sha)
            status = self._status(rec, None if rec["state"] != STAGED else self._duplicate(reader, sha))
            if status == "sent_to_inbox":
                raise UploadError("Файл уже передан в приём", 409)
            if status == "ready":
                raise UploadError("Файл годен к приёму: сначала отклоните его", 409)
            for suffix in (".pdf", ".json"):
                source = folder / f"{sha}{suffix}"
                if source.exists():
                    move(source)
            return {"removed": sha}

    def ready_file(self, sha: str, reader: Reader) -> tuple[Path, str]:
        """Путь и имя годного к приёму файла; сам файл остаётся на месте."""
        with _LOCK:
            folder, rec = self._require(sha)
            status = self._status(rec, None if rec["state"] != STAGED else self._duplicate(reader, sha))
            if status != "ready":
                raise UploadError(NOT_READY[status], 409)
            return folder / f"{sha}.pdf", safe_name(rec["original_name"])

    def commit(self, sha: str, rights_confirmed: bool, reader: Reader) -> dict:
        """Переносит годный файл в inbox. В базу ничего не пишет: дальше обычный `ingest`."""
        with _LOCK:
            folder, rec = self._require(sha)
            status = self._status(rec, None if rec["state"] != STAGED else self._duplicate(reader, sha))
            if status != "ready":
                raise UploadError(NOT_READY[status], 409)
            if not rights_confirmed:
                raise UploadError("Подтвердите права на материал")
            self.inbox.mkdir(parents=True, exist_ok=True)
            target = self.inbox / safe_name(rec["original_name"])
            if target.exists():
                target = self.inbox / f"{target.stem}__{sha[:8]}.pdf"
            if target.exists():
                raise UploadError("Файл с таким именем уже лежит в inbox", 409)
            shutil.move(str(folder / f"{sha}.pdf"), str(target))
            rec.update(state=SENT, inbox_name=target.name, sent_at=_now())
            _write_json(folder / f"{sha}.json", rec)
            return self._describe(sha, rec, reader)

    def reject(self, sha: str, reader: Reader) -> dict:
        """Отклоняет файл: переносит в rejected/, ничего не удаляя."""
        with _LOCK:
            folder, rec = self._require(sha)
            if rec["state"] == SENT:
                raise UploadError("Файл уже передан в приём", 409)
            if folder != self.rejected:
                self.rejected.mkdir(parents=True, exist_ok=True)
                for suffix in (".pdf", ".json"):
                    source = folder / f"{sha}{suffix}"
                    if source.exists():
                        shutil.move(str(source), str(self.rejected / source.name))
            rec["state"] = REJECTED
            _write_json(self.rejected / f"{sha}.json", rec)
            return self._describe(sha, rec, reader)
