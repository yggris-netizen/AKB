"""Optional Cyrillic RapidOCR models: how extract finds them."""
import pytest

from akb.extract import _ocr_kwargs

VARS = ("AKB_OCR_MODELS_DIR", "AKB_OCR_REC_MODEL", "AKB_OCR_REC_KEYS", "AKB_OCR_DET_MODEL")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in VARS:
        monkeypatch.delenv(name, raising=False)


def test_no_models_means_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("AKB_OCR_MODELS_DIR", str(tmp_path))
    assert _ocr_kwargs() == {}


def test_rec_and_keys_are_enough(tmp_path, monkeypatch):
    (tmp_path / "rec.onnx").write_bytes(b"x")
    (tmp_path / "dict.txt").write_text("a", encoding="utf-8")
    monkeypatch.setenv("AKB_OCR_MODELS_DIR", str(tmp_path))
    kwargs = _ocr_kwargs()
    assert set(kwargs) == {"rec_model_path", "rec_keys_path"}


def test_detector_is_added_when_present(tmp_path, monkeypatch):
    for name in ("rec.onnx", "dict.txt", "det.onnx"):
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setenv("AKB_OCR_MODELS_DIR", str(tmp_path))
    assert set(_ocr_kwargs()) == {"rec_model_path", "rec_keys_path", "det_model_path"}


def test_rec_without_keys_falls_back_to_defaults(tmp_path, monkeypatch):
    (tmp_path / "rec.onnx").write_bytes(b"x")
    monkeypatch.setenv("AKB_OCR_MODELS_DIR", str(tmp_path))
    assert _ocr_kwargs() == {}


def test_explicit_files_override_folder(tmp_path, monkeypatch):
    rec = tmp_path / "my_rec.onnx"
    keys = tmp_path / "my_keys.txt"
    rec.write_bytes(b"x")
    keys.write_text("a", encoding="utf-8")
    monkeypatch.setenv("AKB_OCR_MODELS_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("AKB_OCR_REC_MODEL", str(rec))
    monkeypatch.setenv("AKB_OCR_REC_KEYS", str(keys))
    kwargs = _ocr_kwargs()
    assert kwargs["rec_model_path"] == str(rec) and kwargs["rec_keys_path"] == str(keys)
