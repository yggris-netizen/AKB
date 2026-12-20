from pdfflow.metadata_extract import _meta_title_ok, _pick_title


def test_hex_title_rejected():
    assert not _meta_title_ok("<CAEEE1E5F0ED20C02E2DD1EEE2F0E5ECE5EDEDFB>", "")


def test_normal_title_still_ok():
    assert _meta_title_ok("Современные методы описания требований", "")


def test_hex_title_falls_back_to_title_page():
    cand = {"title": "Современные методы описания требований", "authors": None, "agree": True}
    field, _ = _pick_title("<CAEEE1E5F0ED20C02E2DD1EEE2F0E5ECE5EDEDFB>", "", cand)
    assert field["source"] == "title_page"
