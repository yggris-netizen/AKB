"""Строки страницы по координате y: для оглавлений, где номер стоит отдельным блоком.

PyMuPDF отдаёт блоки текста; у части книг название и номер страницы оглавления лежат в разных
блоках (номер строкой ниже или отдельной колонкой), и разбор по порядку блоков их не связывает.
Здесь строки собираются по вертикальной позиции: название и номер с одной линии становятся
одной строкой вида «название  номер». Только чтение.
"""

from __future__ import annotations

import re

_HEADING_ROW = re.compile(
    r"(?i)^\s*(оглавление|содержание|краткое содержание|contents|table of contents|brief contents)"
    r"(\s+\d{1,4})?\s*$")


def toc_rows(page) -> list[str]:
    """Строки страницы сверху вниз; слова с одной линии объединены через два пробела.

    Колонтитул «Содержание 7» и заголовок оглавления в результат не входят."""
    items = []
    try:
        blocks = page.get_text("dict").get("blocks", [])
    except Exception:
        return []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
            if not text:
                continue
            x0, y0, _x1, y1 = line["bbox"]
            items.append((x0, (y0 + y1) / 2, max(y1 - y0, 1.0), text))
    items.sort(key=lambda i: (i[1], i[0]))
    groups: list[list] = []
    for item in items:
        if groups and abs(item[1] - groups[-1][-1][1]) <= 0.5 * max(item[2], groups[-1][-1][2]):
            groups[-1].append(item)
        else:
            groups.append([item])
    rows = []
    for group in groups:
        row = "  ".join(i[3] for i in sorted(group, key=lambda i: i[0]))
        if _HEADING_ROW.match(row):
            continue
        rows.append(row)
    return rows
