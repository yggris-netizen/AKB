import hashlib
import json
from types import SimpleNamespace

import pymupdf
import pytest

from akb.acquisition import manual
from akb.acquisition.manual import ManualUpload, UploadError, safe_name

TEXT = "Gradient descent is an optimization method used to train models. " * 25


def text_pdf(pages=6) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_textbox(pymupdf.Rect(30, 30, 560, 810), TEXT, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


def blank_pdf(pages=3) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


class FakeReader:
    def __init__(self, known=None):
        self.known = known or {}

    def book_id_by_sha(self, sha):
        return self.known.get(sha)

    def book(self, book_id):
        return SimpleNamespace(title="Книга в базе", authors="Автор")


@pytest.fixture
def env(tmp_path):
    return ManualUpload(tmp_path / "acquisition", tmp_path / "inbox"), FakeReader(), tmp_path


def upload(mu, reader, data, name="Автор - Книга.pdf", limit=manual.UPLOAD_LIMIT):
    sink = mu.sink(limit)
    for i in range(0, len(data), 4096):
        sink.write(data[i:i + 4096])
    return sink.finish(name, reader)


def sha_of(data):
    return hashlib.sha256(data).hexdigest()


def test_ready_file_is_staged_then_committed_to_inbox(env):
    mu, reader, tmp = env
    data = text_pdf()
    item = upload(mu, reader, data)
    sha = sha_of(data)
    assert item["sha256"] == sha and item["status"] == "ready" and item["route"] == "ready_text"
    assert item["pages"] == 6 and item["duplicate_of"] is None
    assert (mu.staging / f"{sha}.pdf").read_bytes() == data
    assert json.loads((mu.staging / f"{sha}.json").read_text(encoding="utf-8"))["original_name"] == "Автор - Книга.pdf"

    done = mu.commit(sha, True, reader)
    assert done["status"] == "sent_to_inbox" and done["inbox_name"] == "Автор - Книга.pdf"
    assert (tmp / "inbox" / "Автор - Книга.pdf").read_bytes() == data
    assert not (mu.staging / f"{sha}.pdf").exists()
    with pytest.raises(UploadError) as error:
        mu.commit(sha, True, reader)
    assert error.value.status == 409


def test_commit_requires_rights_confirmation(env):
    mu, reader, tmp = env
    data = text_pdf()
    upload(mu, reader, data)
    with pytest.raises(UploadError) as error:
        mu.commit(sha_of(data), False, reader)
    assert error.value.status == 422
    assert not (tmp / "inbox").exists() or not list((tmp / "inbox").iterdir())
    assert (mu.staging / f"{sha_of(data)}.pdf").exists()


def test_same_file_twice_is_not_duplicated(env):
    mu, reader, _ = env
    data = text_pdf()
    first = upload(mu, reader, data, "a.pdf")
    second = upload(mu, reader, data, "b.pdf")
    assert first["sha256"] == second["sha256"]
    assert second["original_name"] == "a.pdf"
    assert len(list(mu.staging.glob("*.pdf"))) == 1 and len(mu.list(reader)) == 1
    assert not list(mu.staging.glob(".upload-*"))


def test_library_duplicate_cannot_be_committed(env):
    mu, _, _ = env
    data = text_pdf()
    reader = FakeReader({sha_of(data): "b1"})
    item = upload(mu, reader, data)
    assert item["status"] == "duplicate"
    assert item["duplicate_of"] == {"book_id": "b1", "title": "Книга в базе", "authors": "Автор"}
    with pytest.raises(UploadError) as error:
        mu.commit(item["sha256"], True, reader)
    assert error.value.status == 409


def test_scan_goes_to_needs_ocr(env):
    mu, reader, _ = env
    data = blank_pdf()
    item = upload(mu, reader, data, "scan.pdf")
    assert item["status"] == "needs_ocr" and item["route"] == "deferred_no_text"
    assert (mu.needs_ocr / f"{item['sha256']}.pdf").exists()
    assert not (mu.staging / f"{item['sha256']}.pdf").exists()
    assert item["facts"]["file_name"].endswith(".pdf")
    with pytest.raises(UploadError) as error:
        mu.commit(item["sha256"], True, reader)
    assert error.value.status == 409


def test_not_pdf_and_empty_are_refused_without_leftovers(env):
    mu, reader, _ = env
    for data in (b"hello world, not a pdf", b""):
        with pytest.raises(UploadError) as error:
            upload(mu, reader, data)
        assert error.value.status == 422
    assert not list(mu.staging.glob("*"))


def test_broken_pdf_is_unreadable_and_kept_in_rejected(env):
    mu, reader, _ = env
    item = upload(mu, reader, b"%PDF-1.4\nthis is garbage\n")
    assert item["status"] == "unreadable"
    assert (mu.rejected / f"{item['sha256']}.pdf").exists()


def test_size_limit(env):
    mu, reader, _ = env
    sink = mu.sink(10)
    with pytest.raises(UploadError) as error:
        sink.write(b"x" * 11)
    assert error.value.status == 413
    assert not list(mu.staging.glob(".upload-*"))


def test_reject_moves_files_without_deleting(env):
    mu, reader, _ = env
    data = text_pdf()
    sha = upload(mu, reader, data)["sha256"]
    item = mu.reject(sha, reader)
    assert item["status"] == "rejected"
    assert (mu.rejected / f"{sha}.pdf").read_bytes() == data
    assert not (mu.staging / f"{sha}.pdf").exists() and not (mu.staging / f"{sha}.json").exists()
    with pytest.raises(UploadError) as error:
        mu.commit(sha, True, reader)
    assert error.value.status == 409


def test_cannot_reject_after_commit(env):
    mu, reader, _ = env
    sha = upload(mu, reader, text_pdf())["sha256"]
    mu.commit(sha, True, reader)
    with pytest.raises(UploadError) as error:
        mu.reject(sha, reader)
    assert error.value.status == 409


def test_inbox_name_collision_gets_hash_suffix(env):
    mu, reader, tmp = env
    (tmp / "inbox").mkdir()
    (tmp / "inbox" / "Автор - Книга.pdf").write_bytes(b"other")
    data = text_pdf()
    sha = upload(mu, reader, data)["sha256"]
    done = mu.commit(sha, True, reader)
    assert done["inbox_name"] == f"Автор - Книга__{sha[:8]}.pdf"
    assert (tmp / "inbox" / "Автор - Книга.pdf").read_bytes() == b"other"


def test_get_validates_id(env):
    mu, reader, _ = env
    with pytest.raises(UploadError) as error:
        mu.get("../x", reader)
    assert error.value.status == 422
    with pytest.raises(UploadError) as error:
        mu.get("a" * 64, reader)
    assert error.value.status == 404


@pytest.mark.parametrize("raw, expected", [
    ("../../etc/passwd.pdf", "passwd.pdf"),
    ("C:\\Users\\x\\Автор - Книга [2020].PDF", "Автор - Книга _2020.pdf"),
    ("", "book.pdf"),
    ("...pdf", "book.pdf"),
    ("a&b'c.pdf", "a_b_c.pdf"),
])
def test_safe_name(raw, expected):
    assert safe_name(raw) == expected


def test_list_is_newest_first(env):
    mu, reader, _ = env
    a = upload(mu, reader, text_pdf(5), "a.pdf")
    b = upload(mu, reader, text_pdf(7), "b.pdf")
    path = mu.staging / f"{a['sha256']}.json"
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["uploaded_at"] = "2020-01-01T00:00:00"
    path.write_text(json.dumps(rec), encoding="utf-8")
    assert [i["original_name"] for i in mu.list(reader)] == ["b.pdf", "a.pdf"]
    assert b["sha256"] != a["sha256"]
