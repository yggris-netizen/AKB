import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb import pagefix

MD = "<!-- PAGE 1 -->\n\nодин\n\n<!-- PAGE 2 -->\n\n\n\n<!-- PAGE 3 -->\n\nтри"


def test_roundtrip_is_lossless():
    head, pages = pagefix.parse_pages(MD)
    assert pagefix.build_markdown(head, pages) == MD
    assert [n for n, _ in pages] == [1, 2, 3]


def test_replace_one_page_keeps_markers_and_other_pages():
    head, pages = pagefix.parse_pages(MD)
    pages = [(n, pagefix.page_body("новый текст") if n == 2 else t) for n, t in pages]
    out = pagefix.build_markdown(head, pages)
    h2, p2 = pagefix.parse_pages(out)
    assert [n for n, _ in p2] == [1, 2, 3]
    assert "новый текст" in dict(p2)[2]
    assert dict(p2)[1] == dict(pagefix.parse_pages(MD)[1])[1]
    assert dict(p2)[3] == dict(pagefix.parse_pages(MD)[1])[3]


def test_page_spec():
    assert pagefix.parse_page_spec("1-3, 7") == {1, 2, 3, 7}
    assert pagefix.parse_page_spec("") == set()


def test_text_before_first_marker_is_kept():
    md = "шапка\n" + MD
    head, pages = pagefix.parse_pages(md)
    assert head == "шапка\n"
    assert pagefix.build_markdown(head, pages) == md