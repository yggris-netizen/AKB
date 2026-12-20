"""Командная строка: python -m pdfflow run|status|report|probe."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from .config import Config
from .jobs import STATUS_FAILED, Job, JobStore
from .pipeline import run_job
from .stages import STAGE_NAMES
from .stages.quality import analyze_pdf
from . import report as report_mod


def _collect(paths: list[str], recursive: bool) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            pattern = "**/*" if recursive else "*"
            files.extend(p for p in sorted(path.glob(pattern)) if p.is_file() and p.suffix.lower() == ".pdf")
        elif path.is_file():
            files.append(path)
        else:
            print(f"не найдено: {path}", file=sys.stderr)
    return files


def _describe(job: Job) -> str:
    stages = job.manifest.get("stages", {})
    quality = stages.get("quality", {}).get("summary")
    if quality:
        flags = ",".join(quality.get("flags", [])) or "-"
        return f"{quality.get('class')}/{quality.get('verdict')} балл {quality.get('score')} [{flags}]"
    return job.manifest.get("reason", "") or ""


def _config(args: argparse.Namespace) -> Config:
    return Config.from_env(work_dir=args.work_dir)


def cmd_run(args: argparse.Namespace) -> int:
    config = _config(args)
    store = JobStore(config.work_dir)
    files = _collect(args.paths, args.recursive)
    if not files:
        print("PDF не найдены")
        return 1
    only = [s.strip() for s in args.stages.split(",")] if args.stages else None
    counts: Counter = Counter()
    failed = 0
    for i, path in enumerate(files, start=1):
        try:
            job, created = store.add(path, copy_mode=config.copy_source)
            outcome = run_job(job, config, only=only, force=args.force)
        except Exception as exc:
            print(f"[{i}/{len(files)}] {path.name} -> ОШИБКА {type(exc).__name__}: {exc}")
            failed += 1
            continue
        note = "новая" if created else "уже в очереди"
        if outcome.busy:
            note += ", занята другим процессом"
        elif not outcome.executed:
            note += ", без изменений"
        print(f"[{i}/{len(files)}] {job.label} ({note}) -> {job.status}: {_describe(job)}")
        counts[job.status] += 1
        if job.status == STATUS_FAILED:
            failed += 1
    print("Итого: " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 1 if failed else 0


def cmd_status(args: argparse.Namespace) -> int:
    config = _config(args)
    jobs = JobStore(config.work_dir).list()
    if args.json:
        print(json.dumps([j.manifest for j in jobs], ensure_ascii=False, indent=2))
        return 0
    if not jobs:
        print("Очередь пуста")
        return 0
    counts: Counter = Counter()
    for job in jobs:
        manifest = job.manifest
        counts[job.status] += 1
        progress = manifest.get("progress")
        where = ""
        if job.status == "running" and manifest.get("current_stage"):
            where = f" ({manifest['current_stage']}"
            if progress:
                where += f" {progress['done']}/{progress['total']}"
            where += ")"
        print(f"{job.job_id[:12]}  {job.status:<14}{where} {job.label}  {_describe(job)}")
    print("Итого: " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    config = _config(args)
    jobs = JobStore(config.work_dir).list()
    if not jobs:
        print("Очередь пуста")
        return 1
    if args.out:
        out = Path(args.out)
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out = config.work_dir / "reports" / f"quality_{stamp}.csv"
    count = report_mod.write_csv(jobs, out, sep=args.sep)
    print(f"Строк: {count}\nФайл: {out}")
    return 0


def _parse_pages(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    first, _, last = text.partition("-")
    try:
        start = int(first)
        end = int(last) if last else start
    except ValueError:
        raise SystemExit(f"неверный диапазон страниц: {text!r}, нужен вид 100-160")
    return start, end


def cmd_probe(args: argparse.Namespace) -> int:
    config = _config(args)
    result = analyze_pdf(Path(args.file), config, pages=_parse_pages(args.pages))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    metrics = result.get("metrics", {})
    print(f"Файл: {result['file']['name']}")
    print(f"Класс: {result['class']}, вердикт: {result['verdict']}, балл: {result['score']}")
    print(f"Флаги: {', '.join(result['flags']) or '-'}")
    if "pages" in result:
        if result.get("page_range"):
            print(f"Анализируются страницы {result['page_range'][0]}-{result['page_range'][1]}")
        print(
            f"Страниц: {result['pages']}, язык: {metrics.get('language')}, "
            f"доля страниц с текстом: {metrics.get('text_pages_ratio')}, "
            f"мусор: {metrics.get('garbage_ratio')}, "
            f"смесь алфавитов на 10 тыс. слов: {metrics.get('mixed_script_per_10k')}, "
            f"закладок: {result['toc']['entries']}"
        )
    samples = result.get("samples", {})
    if samples.get("mixed_words_top"):
        print(f"Доля слов со смесью, исправимых заменой двойников: {metrics.get('mixed_fixable_ratio')}")
        print("Примеры слов со смесью алфавитов (слово -> исправление, число):")
        for item in samples["mixed_words_top"]:
            print(f"  {item['word']} -> {item['fix'] or 'не исправляется'}  x{item['count']}")
    if samples.get("mixed_pages_top"):
        print("Страницы с наибольшим числом слов со смесью: " + ", ".join(
            f"{i['page']} ({i['count']})" for i in samples["mixed_pages_top"]))
    if samples.get("garbage_chars_top"):
        print("Частые «мусорные» знаки: " + ", ".join(f"{i['char']} x{i['count']}" for i in samples["garbage_chars_top"]))
    if result.get("error"):
        print(f"Причина: {result['error']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdfflow", description="Конвейер обработки PDF")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--work-dir", help="папка задач (по умолчанию PDFFLOW_WORK_DIR или ./pdfflow_work)")

    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", parents=[common], help="поставить PDF в очередь и обработать")
    run.add_argument("paths", nargs="+", help="файлы или папки")
    run.add_argument("-r", "--recursive", action="store_true", help="папки обходить рекурсивно")
    run.add_argument("--force", action="store_true", help="выполнить этапы заново")
    run.add_argument("--stages", help="этапы через запятую; доступны: " + ", ".join(STAGE_NAMES))
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", parents=[common], help="очередь и состояние задач")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)

    rep = sub.add_parser("report", parents=[common], help="CSV с показателями качества")
    rep.add_argument("--out", help="путь CSV (по умолчанию <work-dir>/reports/quality_<время>.csv)")
    rep.add_argument("--sep", default=";", help="разделитель (по умолчанию ';' для русского Excel)")
    rep.set_defaults(func=cmd_report)

    probe = sub.add_parser("probe", parents=[common], help="разовый анализ файла без очереди")
    probe.add_argument("file")
    probe.add_argument("--pages", help="диапазон страниц, например 100-160 (по умолчанию весь файл)")
    probe.add_argument("--json", action="store_true")
    probe.set_defaults(func=cmd_probe)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    return args.func(args)
