"""pdfflow не должен зависеть от проекта AKB (условие для будущего выноса)."""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "pdfflow"


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_package_exists():
    assert (PACKAGE / "__init__.py").exists()


def test_pdfflow_does_not_import_akb():
    offenders = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "akb" in _imported_roots(path):
            offenders.append(str(path.relative_to(PACKAGE)))
    assert offenders == [], f"pdfflow импортирует akb: {offenders}"


def test_pdfflow_has_no_project_specific_paths():
    for path in sorted(PACKAGE.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "C:\\Users" not in text, path
        assert "yggri" not in text, path
