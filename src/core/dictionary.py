"""
Словарь сохранённых слов.

ОБУЧЕНИЕ:
- list вместо deque: словарь небольшой (500 слов), random access нужен для поиска.
- Дедупликация по (word.lower(), target_lang): одно слово может быть в нескольких
  языках, но не дублируется в одном и том же языке.
- added_at — ISO-8601 строка; datetime.now().isoformat(timespec='seconds') даёт
  "2026-05-15T14:32:00" без микросекунд.
"""
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from loguru import logger


def _dict_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "dictionary.json"
    return Path(__file__).resolve().parent.parent.parent / "dictionary.json"


@dataclass(frozen=True)
class DictionaryEntry:
    word:        str
    translation: str
    source_lang: str
    target_lang: str
    added_at:    str   # ISO-8601, e.g. "2026-05-15T14:32:00"


class Dictionary:
    """Хранит сохранённые пользователем слова; самое новое — первое."""

    def __init__(self, max_size: int = 500) -> None:
        self._entries: list[DictionaryEntry] = []
        self._max_size = max_size

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def add(self, entry: DictionaryEntry) -> None:
        """Добавляет запись; если слово+язык уже есть — заменяет."""
        key = (entry.word.lower(), entry.target_lang)
        self._entries = [
            e for e in self._entries
            if (e.word.lower(), e.target_lang) != key
        ]
        self._entries.insert(0, entry)
        if len(self._entries) > self._max_size:
            self._entries = self._entries[:self._max_size]

    def remove(self, word: str, target_lang: str) -> None:
        key = (word.lower(), target_lang)
        self._entries = [
            e for e in self._entries
            if (e.word.lower(), e.target_lang) != key
        ]

    def contains(self, word: str, target_lang: str) -> bool:
        key = (word.lower(), target_lang)
        return any((e.word.lower(), e.target_lang) == key for e in self._entries)

    @property
    def entries(self) -> list[DictionaryEntry]:
        return list(self._entries)

    # ------------------------------------------------------------------
    # Персистентность
    # ------------------------------------------------------------------

    def save(self) -> None:
        path = _dict_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {
                "word":        e.word,
                "translation": e.translation,
                "source_lang": e.source_lang,
                "target_lang": e.target_lang,
                "added_at":    e.added_at,
            }
            for e in self._entries
        ]
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.debug(f"Dictionary saved: {len(data)} entries")

    @classmethod
    def load(cls, max_size: int = 500) -> "Dictionary":
        """Загружает словарь из JSON. При любой ошибке — пустой словарь."""
        d = cls(max_size=max_size)
        path = _dict_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data:
                if not isinstance(item, dict) or "word" not in item:
                    continue
                d._entries.append(DictionaryEntry(
                    word=item.get("word", ""),
                    translation=item.get("translation", ""),
                    source_lang=item.get("source_lang", ""),
                    target_lang=item.get("target_lang", ""),
                    added_at=item.get("added_at", ""),
                ))
            logger.info(f"Dictionary loaded: {len(d._entries)} entries")
        except FileNotFoundError:
            logger.debug("Dictionary: file not found, starting empty")
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"Dictionary: load error: {e}")
        return d


def make_entry(word: str, translation: str,
               source_lang: str = "", target_lang: str = "") -> DictionaryEntry:
    """Хелпер: создаёт DictionaryEntry с текущим временем."""
    return DictionaryEntry(
        word=word,
        translation=translation,
        source_lang=source_lang,
        target_lang=target_lang,
        added_at=datetime.now().isoformat(timespec="seconds"),
    )
