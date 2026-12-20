"""Упаковка книги: готовый к загрузке пакет `<задача>/ready/` (шаг 6). В базу ничего не пишет.

Из результатов этапов собирается манифест `ready/package.json`; при статусе `ready` рядом лежит
копия файла книги `ready/book.pdf` (исходный PDF задачи не меняется). Статус `blocked` означает,
что загружать рано: в `blockers` причины. Предупреждения (`warnings`) загрузку не блокируют.

Решения владельца: `package_override.json` в папке задачи:
  selection    accept | replace | keep_existing   решение по возможному дублю
  accept_poor  true                               принять файл с вердиктом качества `poor`
Метаданные и оглавление берутся с уже наложенными решениями (`metadata_override.json`,
`structure_override.json`). Идентификатор книги здесь не создаётся: это делает шаг 8.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .jobs import atomic_write_json, file_sha256, now_iso
from .metadata_extract import effective_metadata
from .structure_extract import effective_structure

SCHEMA = 1
OVERRIDE_NAME = "package_override.json"
OVERRIDE_KEYS = ("selection", "accept_poor")
SELECTION_CHOICES = ("accept", "replace", "keep_existing")
READY_DIR = "ready"
BOOK_NAME = "book.pdf"
STALE_NAME = "book.stale.pdf"
MANIFEST_NAME = "package.json"


def read_override(job_dir) -> dict:
    path = Path(job_dir) / OVERRIDE_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{OVERRIDE_NAME}: неверный JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{OVERRIDE_NAME}: ожидается объект с ключами {', '.join(OVERRIDE_KEYS)}")
    if "selection" in data and data["selection"] not in SELECTION_CHOICES:
        raise ValueError(f"{OVERRIDE_NAME}: selection должен быть одним из {', '.join(SELECTION_CHOICES)}")
    if "accept_poor" in data and not isinstance(data["accept_poor"], bool):
        raise ValueError(f"{OVERRIDE_NAME}: accept_poor должен быть true или false")
    return data


def _blocker(code: str, message: str) -> dict:
    return {"code": code, "message": message}


def _quality(job) -> tuple[dict, bool]:
    """Оценка качества итогового файла: после распознавания, если оно было."""
    quality = job.read_artifact("quality") or {}
    ocr = job.read_artifact("ocr") or {}
    performed = bool(ocr.get("performed"))
    stage = "source"
    if performed and ocr.get("after"):
        quality, stage = ocr["after"], "after_ocr"
    return {
        "stage": stage, "class": quality.get("class"), "verdict": quality.get("verdict"),
        "score": quality.get("score"), "flags": quality.get("flags") or [],
    }, performed


def _metadata_blockers(fields: dict) -> list[dict]:
    result = []
    title = fields.get("title") or {}
    if not title.get("value"):
        result.append(_blocker("title_missing", "нет названия: задать в metadata_override.json"))
    elif title.get("source") != "override" and title.get("confidence") != "high":
        result.append(_blocker("title_unconfirmed",
                               "название найдено с низкой уверенностью: подтвердить в metadata_override.json"))
    if not (fields.get("language") or {}).get("value"):
        result.append(_blocker("language_missing", "не определён язык: задать в metadata_override.json"))
    authors = fields.get("authors") or {}
    if not (authors.get("value") and authors.get("source") == "override"):
        result.append(_blocker("authors_missing", "авторов подтверждает владелец: задать в metadata_override.json"))
    return result


def _metadata_warnings(reasons, fields) -> list[str]:
    """Причины сомнений шага metadata без тех полей, что задал владелец (override)."""
    out = []
    for reason in reasons:
        field = fields.get(str(reason).split(":", 1)[0])
        if isinstance(field, dict) and field.get("source") == "override":
            continue
        out.append(f"metadata:{reason}")
    return out


def build_manifest(job) -> tuple[dict, Path | None]:
    """Манифест пакета и путь к файлу книги (None, если файла нет). Файлы не пишет."""
    override = read_override(job.dir)
    blockers: list[dict] = []
    warnings: list[str] = []

    dedup = job.read_artifact("dedup") or {}
    selection = job.read_artifact("selection") or {}
    method = job.read_artifact("method") or {}
    metadata_art = job.read_artifact("metadata") or {}
    structure_art = job.read_artifact("structure") or {}
    quality, performed = _quality(job)

    if dedup.get("exact"):
        blockers.append(_blocker("duplicate_exact", "точный дубль книги из базы"))

    owner = override.get("selection")
    decision = selection.get("decision")
    if decision is None:
        blockers.append(_blocker("no_selection", "нет результата этапа selection"))
    elif owner == "keep_existing":
        blockers.append(_blocker("owner_keep_existing", "владелец решил оставить имеющуюся книгу"))
    elif decision == "review_duplicate" and owner not in ("accept", "replace"):
        blockers.append(_blocker("selection_needs_decision",
                                 "возможный дубль: нужно решение (package_override.json, ключ selection)"))
    elif owner == "replace":
        warnings.append("selection:replace (заменить имеющуюся книгу: решение владельца)")

    if quality["verdict"] == "poor":
        if override.get("accept_poor") is True:
            warnings.append("quality:poor принят владельцем")
        else:
            blockers.append(_blocker("quality_poor",
                                     "качество poor: исправить файл или accept_poor в package_override.json"))

    fields = effective_metadata(job)
    if not metadata_art:
        blockers.append(_blocker("no_metadata", "нет результата этапа metadata"))
    else:
        blockers.extend(_metadata_blockers(fields))
    warnings.extend(_metadata_warnings(metadata_art.get("review_reasons") or [], fields))

    structure = effective_structure(job)
    reasons = structure_art.get("review_reasons") or []
    if "file:unreadable" in reasons:
        blockers.append(_blocker("file_unreadable", "файл не читается"))
    warnings.extend(f"structure:{r}" for r in reasons if r != "file:unreadable")

    if performed:
        source, origin = job.dir / "ocr" / "result.pdf", "ocr/result.pdf"
    else:
        source, origin = job.source_path, "source/source.pdf"
    if not source.exists():
        blockers.append(_blocker("book_missing", f"нет файла книги: {origin}"))
        source = None

    pages = structure_art.get("pages_total") or (job.read_artifact("quality") or {}).get("pages")
    manifest = {
        "schema": SCHEMA,
        "job_id": job.job_id,
        "packed_at": now_iso(),
        "status": "blocked" if blockers else "ready",
        "blockers": blockers,
        "warnings": warnings,
        "source": {
            "name": job.manifest.get("name"), "sha256": job.manifest.get("sha256"),
            "size": job.manifest.get("size"), "origins": job.manifest.get("origins", []),
        },
        "book": None,
        "origin_file": origin,
        "method": method.get("decision"),
        "quality": quality,
        "pages": pages,
        "metadata": fields,
        "structure": structure,
        "selection": {
            "decision": decision, "recommendation": selection.get("recommendation"),
            "owner_decision": owner,
            "candidates": [c.get("book_id") for c in selection.get("candidates") or []],
        },
        "override_ignored": sorted(k for k in override if k not in OVERRIDE_KEYS),
    }
    return manifest, source


def pack(job) -> dict:
    """Собирает пакет в `<задача>/ready/`: манифест всегда, `book.pdf` только при `ready`."""
    manifest, source = build_manifest(job)
    ready = job.dir / READY_DIR
    ready.mkdir(parents=True, exist_ok=True)
    target = ready / BOOK_NAME

    if manifest["status"] == "ready" and source is not None:
        sha = file_sha256(source)
        if not (target.exists() and target.stat().st_size == source.stat().st_size
                and file_sha256(target) == sha):
            part = ready / (BOOK_NAME + ".part")
            shutil.copyfile(source, part)
            os.replace(part, target)
        manifest["book"] = {"file": BOOK_NAME, "sha256": sha, "size": target.stat().st_size}
    elif target.exists():  # раньше был готов, теперь нет: копия не должна выглядеть готовой
        os.replace(target, ready / STALE_NAME)

    atomic_write_json(ready / MANIFEST_NAME, manifest)
    return manifest
