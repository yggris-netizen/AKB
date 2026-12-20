from pdfflow.package_build import _metadata_warnings


def test_override_fields_not_in_warnings():
    fields = {"title": {"value": "X", "source": "override"},
              "authors": {"value": None, "source": "none"}}
    got = _metadata_warnings(["title:medium", "authors:none", "file:unreadable"], fields)
    assert got == ["metadata:authors:none", "metadata:file:unreadable"]


def test_no_reasons():
    assert _metadata_warnings([], {}) == []
