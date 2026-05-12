"""
Статистика переводов — слова и языки, сохраняется между сессиями.

ОБУЧЕНИЕ:
- dataclasses.asdict() — сериализует вложенные dataclass и dict в JSON-совместимый dict.
- session_words живёт только в памяти (сбрасывается при перезапуске).
- total_words и lang_counts — персистируются в stats.json.
"""
import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

from loguru import logger


def _stats_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "stats.json"
    return Path(__file__).resolve().parent.parent.parent / "stats.json"


@dataclass
class _StatsData:
    total_words: int = 0
    lang_counts: dict = field(default_factory=dict)   # {"RU": 42, "DE": 5, ...}


class TranslationStats:
    """Считает слова и языки; session_words сбрасывается при перезапуске."""

    def __init__(self) -> None:
        self._data = _StatsData()
        self._session_words: int = 0

    def add(self, text: str, target_lang: str) -> None:
        """Регистрирует один перевод: считает слова в тексте, инкрементирует счётчик языка."""
        words = len(text.split())
        self._data.total_words += words
        self._session_words    += words
        self._data.lang_counts[target_lang] = (
            self._data.lang_counts.get(target_lang, 0) + 1
        )

    @property
    def session_words(self) -> int:
        return self._session_words

    @property
    def total_words(self) -> int:
        return self._data.total_words

    @property
    def lang_counts(self) -> dict:
        return dict(self._data.lang_counts)

    def top_langs(self, n: int = 5) -> list[tuple[str, int]]:
        """Топ-N языков по количеству переводов (убывающий порядок)."""
        return sorted(self._data.lang_counts.items(), key=lambda x: x[1], reverse=True)[:n]

    def save(self) -> None:
        path = _stats_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(self._data), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.debug(f"Stats saved: {self._data.total_words} words total")

    @classmethod
    def load(cls) -> "TranslationStats":
        """Загружает статистику из JSON. При любой ошибке возвращает нулевую статистику."""
        stats = cls()
        path = _stats_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data.get("total_words"), int):
                stats._data.total_words = data["total_words"]
            if isinstance(data.get("lang_counts"), dict):
                stats._data.lang_counts = {
                    k: v for k, v in data["lang_counts"].items()
                    if isinstance(k, str) and isinstance(v, int)
                }
            logger.info(f"Stats loaded: {stats._data.total_words} total words")
        except FileNotFoundError:
            logger.debug("Stats: file not found, starting from zero")
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"Stats: load error: {e}")
        return stats
