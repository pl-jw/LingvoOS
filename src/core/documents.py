"""
Чтение и запись текстовых документов для вкладки «Файлы».

Поддержка: TXT и Markdown (любая кодировка с фолбэком), DOCX (python-docx),
PDF (pypdf, только текстовый слой — скан без текста отклоняется с понятным
сообщением). Markdown читается как обычный текст: разметка сохраняется.

UI держим тонким: вся возня с форматами здесь, чтобы её можно было покрыть
тестами без Qt.
"""
from pathlib import Path

SUPPORTED_SUFFIXES = (".txt", ".md", ".markdown", ".docx", ".pdf")

# Форматы, которые читаются как простой текст
_TEXT_SUFFIXES = (".txt", ".md", ".markdown")


def _read_txt(path: Path) -> str:
    # utf-8-sig первым: он и снимает BOM, и читает обычный utf-8 без него.
    # latin-1 последним: он читает любые байты и не бросает исключений.
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="latin-1")


def _read_docx(path: Path) -> str:
    import docx
    document = docx.Document(str(path))
    return "\n".join(p.text for p in document.paragraphs)


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if not text:
        raise ValueError(
            "PDF без текстового слоя (похоже на скан). "
            "Открой его во вкладке «Изображения» — там распознавание OCR."
        )
    return text


def extract_text(path: str) -> str:
    """Возвращает текст документа. Бросает ValueError с понятным сообщением при
    неподдерживаемом формате или пустом скане."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in _TEXT_SUFFIXES:
        return _read_txt(p)
    if suffix == ".docx":
        return _read_docx(p)
    if suffix == ".pdf":
        return _read_pdf(p)
    raise ValueError(f"Формат {suffix or '?'} не поддерживается. Доступны: TXT, Markdown, DOCX, PDF")


def save_text(path: str, text: str) -> None:
    """Сохраняет переведённый текст. .docx → абзацы Word, иначе — простой текст."""
    p = Path(path)
    if p.suffix.lower() == ".docx":
        import docx
        document = docx.Document()
        for line in text.split("\n"):
            document.add_paragraph(line)
        document.save(str(p))
    else:
        # utf-8-sig (с BOM): без метки Windows-редакторы принимают кириллицу за cp1251
        # и показывают «кракозябры». Наш _read_txt такой файл читает корректно.
        p.write_text(text, encoding="utf-8-sig")
