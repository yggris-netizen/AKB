import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))
import appearance  # noqa: E402


def test_base_values_add_no_rules():
    assert appearance.css({}) == ""
    assert appearance.css(dict(appearance.DEFAULTS)) == ""


def test_rules_follow_values():
    rules = appearance.css({"ui_font": 120, "ui_button": 150, "ui_margin": 1,
                            "ui_field": 200, "ui_border": 2})
    for part in ("font-size: 120%", "min-height: 3.75rem", "padding-left: 1rem",
                 "height: 200px", "border: 2px"):
        assert part in rules
    assert "padding-left" not in appearance.css({"ui_font": 120})


def test_bad_values_are_clamped_and_cannot_inject():
    rules = appearance.css({"ui_font": 9999, "ui_border": "1px;}</style><script>",
                            "ui_margin": None, "ui_button": True})
    assert rules == "html { font-size: 160% !important; }"


def test_reset_restores_appearance_only(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_font": 140, "dpi": 200, "group": "Неделя 1",
                                "tutor_local": True}), encoding="utf-8")
    state = {"ui_font": 140, "dpi": 200}
    monkeypatch.setattr(appearance, "st", SimpleNamespace(session_state=state))
    appearance.reset(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert state["ui_font"] == 100 and saved["ui_font"] == 100 and saved["dpi"] == 130
    assert saved["group"] == "Неделя 1" and saved["tutor_local"] is True
