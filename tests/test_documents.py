"""Тесты чтения/записи документов (src.core.documents)."""
import pytest

from src.core import documents


def test_extract_txt_utf8(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("Привет\nмир", encoding="utf-8")
    assert documents.extract_text(str(f)) == "Привет\nмир"


def test_extract_markdown_as_text(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("# Заголовок\n\n- пункт списка", encoding="utf-8")
    assert ".md" in documents.SUPPORTED_SUFFIXES
    # Markdown читается как обычный текст — разметка сохраняется
    assert documents.extract_text(str(f)) == "# Заголовок\n\n- пункт списка"


def test_extract_txt_cp1251_fallback(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes("Привет".encode("cp1251"))
    assert documents.extract_text(str(f)) == "Привет"


def test_extract_docx_paragraphs(tmp_path):
    import docx
    f = tmp_path / "a.docx"
    d = docx.Document()
    d.add_paragraph("Первый абзац")
    d.add_paragraph("Второй абзац")
    d.save(str(f))
    text = documents.extract_text(str(f))
    assert "Первый абзац" in text and "Второй абзац" in text


def test_extract_unsupported_raises(tmp_path):
    f = tmp_path / "a.rtf"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="не поддерживается"):
        documents.extract_text(str(f))


def test_save_txt_roundtrip(tmp_path):
    f = tmp_path / "out.txt"
    documents.save_text(str(f), "Строка 1\nСтрока 2")
    # Пишем с BOM, чтобы Windows-редакторы не показывали кириллицу «кракозябрами»,
    # и наш же extract_text читает файл обратно без BOM-символа.
    assert f.read_bytes().startswith(b"\xef\xbb\xbf")
    assert documents.extract_text(str(f)) == "Строка 1\nСтрока 2"


def test_save_docx_roundtrip(tmp_path):
    f = tmp_path / "out.docx"
    documents.save_text(str(f), "Абзац A\nАбзац B")
    # читаем обратно нашим же извлекателем
    text = documents.extract_text(str(f))
    assert "Абзац A" in text and "Абзац B" in text
