"""
Файл ручной правки расшифровки: экспорт в Markdown-таблицу и SRT,
обратный импорт правленой таблицы.
"""
import json
from pathlib import Path

from tools.dubbing.project import DubbingProject
from tools.dubbing.timefmt import fmt_ts, parse_ts

_HEADER = (
    "# Расшифровка для проверки\n\n"
    "Правьте текст и спикеров прямо в таблице. Спорные места помечайте `[неразборчиво]`.\n"
    "Не меняйте номера строк и формат тайм-кодов.\n\n"
    "| № | Начало | Конец | Спикер | Текст |\n"
    "|---|--------|-------|--------|-------|\n"
)


def export_review(project: DubbingProject, segments: list[dict]) -> None:
    rows = [
        f"| {i + 1} | {fmt_ts(s['start'])} | {fmt_ts(s['end'])} "
        f"| {s['speaker']} | {s['text'].replace('|', '/')} |"
        for i, s in enumerate(segments)
    ]
    project.transcript_review.write_text(_HEADER + "\n".join(rows) + "\n", encoding="utf-8")


def export_srt(project: DubbingProject, segments: list[dict]) -> None:
    """SRT — чтобы смотреть расшифровку поверх видео в любом плеере."""
    lines = []
    for i, s in enumerate(segments):
        start = fmt_ts(s["start"]).replace(".", ",")
        end = fmt_ts(s["end"]).replace(".", ",")
        speaker = f"[{s['speaker']}] " if s["speaker"] else ""
        lines.append(f"{i + 1}\n{start} --> {end}\n{speaker}{s['text']}\n")
    srt_path = project.work_dir / "transcript.srt"
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def import_review(path: Path) -> list[dict]:
    """Читает правленую Markdown-таблицу обратно в сегменты."""
    segments = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5 or not cells[0].isdigit():
            continue  # шапка таблицы или служебная строка
        segments.append(
            {
                "start": parse_ts(cells[1]),
                "end": parse_ts(cells[2]),
                "speaker": cells[3],
                "text": cells[4],
            }
        )
    if not segments:
        raise ValueError(f"В файле {path} не найдено ни одной строки таблицы")
    return segments


def load_transcript(project: DubbingProject) -> list[dict]:
    """Сегменты для следующих этапов: правленый review-файл, иначе transcript.json."""
    if project.transcript_review.is_file():
        return import_review(project.transcript_review)
    return json.loads(project.transcript_json.read_text(encoding="utf-8"))
