"""Разбор и пересборка book.md по маркерам страниц (без потерь)."""
import re

PAGE_RE = re.compile(r"<!-- PAGE (\d+) -->")


def parse_pages(md: str):
    """(голова файла до первого маркера, [(номер, текст после маркера), ...])."""
    parts = PAGE_RE.split(md)
    pages = [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
    return parts[0], pages


def build_markdown(head: str, pages) -> str:
    return head + "".join(f"<!-- PAGE {n} -->{t}" for n, t in pages)


def page_body(new_text: str) -> str:
    return "\n\n" + new_text.strip() + "\n\n"


def parse_page_spec(spec: str) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out