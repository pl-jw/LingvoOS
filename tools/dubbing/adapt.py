"""
Этап 3б: пакеты для ChatGPT (мастер-промпт + данные кусками по ~10 минут)
и парсер финального сценария, который возвращает Павел из ChatGPT.
"""
import json
import re

from loguru import logger

from tools.dubbing.project import DubbingProject
from tools.dubbing.review import load_transcript
from tools.dubbing.timefmt import fmt_ts, parse_ts

CHUNK_SECONDS = 600  # ~10 минут на один запрос к ChatGPT

MASTER_PROMPT = """Ты — команда профессиональной локализации видео: редактор расшифровки, переводчик, литературный редактор, режиссёр закадровой озвучки и специалист по синхронизации речи.

Цель: подготовить финальный сценарий естественного русского закадрового перевода. В оригинальном видео нет субтитров. Возможны длинные разговоры, быстрый темп, несколько говорящих, перебивания, шум и фоновая музыка.

Работай только с содержанием входных данных. Не выдумывай фразы, имена, факты или смысл.

Требования:
- Сохрани смысл, намерение, эмоцию, степень вежливости и характер каждого спикера.
- Пиши живым современным русским языком для устной речи; не переводи дословно, если это звучит неестественно.
- Сохраняй тайм-коды, порядок реплик и разделение по спикерам.
- Подгони русскую реплику под длительность оригинальной: она должна естественно поместиться между её началом и концом.
- Если перевод слишком длинный, сократи формулировку без потери ключевого смысла. Не добавляй новую информацию.
- Передавай идиомы, шутки и культурные отсылки по смыслу. Если без примечания можно потерять важный смысл, добавь краткое примечание.
- Отмечай неразборчивые места как [неразборчиво, тайм-код]. Никогда не маскируй догадку под факт.
- Учитывай паузы, перебивания, смех и важные звуки. Не закрывай ими смысл соседних реплик.
- Имена, термины и числа пиши единообразно во всём сценарии.

Сначала выполни тихую внутреннюю проверку: полнота всех реплик, согласованность терминов, естественность русского текста и попадание в длительность.

Затем верни ТОЛЬКО блок «Сценарий для озвучки», по одной строке на реплику, строго в формате:
[00:00:00.000–00:00:00.000] [Спикер] [эмоция, темп] Текст реплики

Не включай черновик, рассуждения, таблицы или повтор оригинального текста.
"""


def _fmt_segment(s: dict) -> str:
    return f"[{fmt_ts(s['start'])}–{fmt_ts(s['end'])}] [{s['speaker']}] {s['text']}"


def build_prompts(project: DubbingProject) -> int:
    """Создаёт prompts/chunk_NN.txt; возвращает число кусков."""
    segments = load_transcript(project)
    draft = None
    if project.draft_translation.is_file():
        draft = json.loads(project.draft_translation.read_text(encoding="utf-8"))

    context_file = project.work_dir / "context.txt"
    context = (
        context_file.read_text(encoding="utf-8").strip()
        if context_file.is_file()
        else "[контекст не указан — опишите видео в файле context.txt]"
    )
    glossary = project.read_glossary() or "нет"

    # Куски по ~10 минут: тайм-код начала сегмента определяет его кусок
    chunks: list[list[int]] = []
    for i, seg in enumerate(segments):
        if not chunks or segments[chunks[-1][0]]["start"] + CHUNK_SECONDS <= seg["start"]:
            chunks.append([])
        chunks[-1].append(i)

    project.prompts_dir.mkdir(parents=True, exist_ok=True)
    for n, idxs in enumerate(chunks, start=1):
        parts = [
            MASTER_PROMPT,
            f"Контекст видео: {context}",
            f"Термины, имена и правила произношения:\n{glossary}",
            f"\nЭто часть {n} из {len(chunks)}. Переводи только реплики этой части.",
            "\nПроверенная транскрипция оригинала:",
            *(_fmt_segment(segments[i]) for i in idxs),
        ]
        if draft:
            parts.append("\nЧерновой перевод DeepL (опорный, его можно улучшать):")
            parts.extend(_fmt_segment(draft[i]) for i in idxs if i < len(draft))
        else:
            parts.append(
                "\nЧернового перевода нет: переведи с оригинала сам, затем адаптируй."
            )
        path = project.prompts_dir / f"chunk_{n:02d}.txt"
        path.write_text("\n".join(parts) + "\n", encoding="utf-8")

    logger.info(f"Создано пакетов для ChatGPT: {len(chunks)} в {project.prompts_dir}")
    return len(chunks)


_SCRIPT_LINE = re.compile(
    r"^\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*[–—-]\s*(\d{2}:\d{2}:\d{2}\.\d{3})\]"
    r"\s*\[([^\]]+)\]"
    r"(?:\s*\[([^\]]*)\])?"
    r"\s*(.+)$"
)


def parse_script(text: str) -> list[dict]:
    """Парсит script_final.txt формата [начало–конец] [Спикер] [эмоция] Текст."""
    segments = []
    bad_lines = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("«") or line.lower().startswith("сценарий"):
            continue
        m = _SCRIPT_LINE.match(line)
        if not m:
            bad_lines.append(f"  строка {line_no}: {line[:80]}")
            continue
        start, end, speaker, emotion, phrase = m.groups()
        segments.append(
            {
                "start": parse_ts(start),
                "end": parse_ts(end),
                "speaker": speaker.strip(),
                "emotion": (emotion or "").strip(),
                "text": phrase.strip(),
            }
        )
    if bad_lines:
        raise ValueError(
            "Не разобраны строки сценария (проверьте формат):\n" + "\n".join(bad_lines[:10])
        )
    if not segments:
        raise ValueError("В сценарии не найдено ни одной реплики")
    return segments
