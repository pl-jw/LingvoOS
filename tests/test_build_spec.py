"""Защита конфигурации сборки PyInstaller от тихих поломок.

История: в excludes был `numpy`, а `pandas` оставался в сборке. pandas без numpy
бросает «голый» ImportError, тогда как pytesseract ловит только
ModuleNotFoundError — из-за этого падал весь `import pytesseract`, и собранный exe
шесть недель сообщал «Tesseract OCR не установлен» при установленном Tesseract.
Этот тест ловит повторение такой связки.
"""
import ast
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[1] / "LingvoOS.spec"


def _excludes() -> list[str]:
    """Достаёт список excludes из .spec, разбирая его как Python-код."""
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Analysis":
            for kw in node.keywords:
                if kw.arg == "excludes":
                    return [el.value for el in kw.value.elts]
    pytest.fail("В LingvoOS.spec не найден Analysis(excludes=[...])")


def test_pandas_excluded_together_with_numpy():
    """pandas нельзя оставлять в сборке без numpy — он ломает import pytesseract."""
    ex = _excludes()
    if "numpy" in ex:
        assert "pandas" in ex, (
            "numpy исключён, а pandas нет: pandas без numpy бросает голый "
            "ImportError и ломает import pytesseract (OCR перестаёт работать)"
        )


def test_pytesseract_in_hiddenimports():
    """OCR работает только если pytesseract реально попадает в сборку."""
    assert "'pytesseract'" in SPEC.read_text(encoding="utf-8")
