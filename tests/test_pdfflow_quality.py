import pytest

from pdfflow import Config, analyze_pdf

import pdfflow_samples as samples


@pytest.fixture
def config(tmp_path):
    return Config(work_dir=tmp_path / "work")


def test_text_pdf_is_ok(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "text.pdf"), config)
    assert result["class"] == "text"
    assert result["verdict"] == "ok"
    assert result["score"] >= 80
    assert result["pages"] == 12
    assert result["metrics"]["text_pages_ratio"] == 1.0
    assert result["metrics"]["language"] == "en"
    assert result["toc"]["entries"] == 3
    assert result["toc"]["out_of_range"] == 0
    assert "no_bookmarks" not in result["flags"]
    assert result["flags"] == []


def test_text_pdf_without_bookmarks_gets_flag(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "t.pdf", toc=False), config)
    assert "no_bookmarks" in result["flags"]
    assert result["penalties"]["no_bookmarks"] == 5


def test_scan_pdf_is_scan(tmp_path, config):
    result = analyze_pdf(samples.make_scan_pdf(tmp_path / "scan.pdf"), config)
    assert result["class"] == "scan"
    assert "no_text_layer" in result["flags"]
    assert result["verdict"] == "poor"
    assert result["metrics"]["image_only_ratio"] == 1.0
    assert result["pages_detail"]["image_only_total"] == 12
    assert result["pages_detail"]["image_only"][:3] == [1, 2, 3]


def test_mixed_pdf_is_mixed(tmp_path, config):
    result = analyze_pdf(samples.make_mixed_pdf(tmp_path / "mixed.pdf"), config)
    assert result["class"] == "mixed"
    assert "partly_scanned" in result["flags"]
    assert result["pages_detail"]["image_only"] == [7, 8, 9, 10]


def test_ocr_layer_is_detected(tmp_path, config):
    result = analyze_pdf(samples.make_ocr_layer_pdf(tmp_path / "ocr.pdf"), config)
    assert result["class"] == "text"
    assert "ocr_layer" in result["flags"]
    assert result["metrics"]["ocr_layer_ratio"] == 1.0


def test_sparse_pages_are_flagged(tmp_path, config):
    result = analyze_pdf(samples.make_sparse_pdf(tmp_path / "sparse.pdf"), config)
    assert result["class"] == "text"
    assert "many_sparse_pages" in result["flags"]
    assert result["pages_detail"]["sparse"] == [9, 10, 11, 12]


def test_encrypted_pdf_is_unreadable(tmp_path, config):
    result = analyze_pdf(samples.make_encrypted_pdf(tmp_path / "enc.pdf"), config)
    assert result["class"] == "unreadable"
    assert result["verdict"] == "unreadable"
    assert "зашифрован" in result["error"]


def test_corrupted_pdf_is_unreadable(tmp_path, config):
    result = analyze_pdf(samples.make_corrupted_pdf(tmp_path / "bad.pdf"), config)
    assert result["class"] == "unreadable"
    assert result["score"] == 0


def test_few_pages_flag(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "short.pdf", pages=3), config)
    assert "few_pages" in result["flags"]


def test_sampling_limits_analyzed_pages(tmp_path):
    cfg = Config(work_dir=tmp_path / "w", max_pages=5)
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "t.pdf", pages=20), cfg)
    assert result["pages"] == 20
    assert result["analyzed_pages"] == 5
    assert result["class"] == "text"


def test_analysis_does_not_modify_file(tmp_path, config):
    path = samples.make_text_pdf(tmp_path / "t.pdf")
    before = path.read_bytes()
    analyze_pdf(path, config)
    assert path.read_bytes() == before


def test_thresholds_are_configurable(tmp_path):
    path = samples.make_scan_pdf(tmp_path / "scan.pdf")
    lenient = Config(work_dir=tmp_path / "w", scan_text_ratio=0.0, mixed_text_ratio=0.0, mixed_image_ratio=2.0)
    result = analyze_pdf(path, lenient)
    assert result["class"] == "text"


def test_samples_block_is_present(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "t.pdf"), config)
    assert result["samples"] == {"mixed_words_top": [], "mixed_pages_top": [], "garbage_chars_top": []}
    assert result["metrics"]["mixed_fixable_ratio"] == 0.0


def test_page_range_limits_analysis(tmp_path, config):
    path = samples.make_mixed_pdf(tmp_path / "mixed.pdf")  # страницы 1-6 текст, 7-10 картинки
    text_part = analyze_pdf(path, config, pages=(1, 6))
    assert text_part["class"] == "text"
    assert text_part["analyzed_pages"] == 6
    assert text_part["page_range"] == [1, 6]
    scan_part = analyze_pdf(path, config, pages=(7, 10))
    assert scan_part["class"] == "scan"
    assert scan_part["pages_detail"]["image_only"] == [7, 8, 9, 10]


def test_page_range_out_of_file_is_reported(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "t.pdf", pages=12), config, pages=(50, 60))
    assert result["class"] == "unreadable"
    assert "диапазон" in result["error"]


def test_page_range_is_clamped_to_file_end(tmp_path, config):
    result = analyze_pdf(samples.make_text_pdf(tmp_path / "t.pdf", pages=12), config, pages=(10, 99))
    assert result["page_range"] == [10, 12]
    assert result["analyzed_pages"] == 3
