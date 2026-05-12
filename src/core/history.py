"""
История переводов — хранение в памяти + JSON-файл между сессиями.

ОБУЧЕНИЕ:
- deque(maxlen=N) с appendleft: свежий перевод всегда первый.
- @dataclass(frozen=True) — неизменяемая запись, безопасна между потоками.
- save/load: JSON в %APPDATA%/LingvoOS/history.json. При загрузке итерируем
  список в обратном порядке + appendleft — самая новая запись остаётся первой.
"""
import json
import os
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from loguru import logger


@dataclass(frozen=True)
class HistoryEntry:
    original:    str
    translated:  str
    source_lang: str  = ""
    target_lang: str  = ""
    is_favorite: bool = False


def _history_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "history.json"
    return Path(__file__).resolve().parent.parent.parent / "history.json"


class TranslationHistory:
    """Хранит последние max_size переводов в памяти и на диске."""

    def __init__(self, max_size: int = 100) -> None:
        self._entries: deque[HistoryEntry] = deque(maxlen=max_size)

    def add(
        self,
        original: str,
        translated: str,
        source_lang: str = "",
        target_lang: str = "",
    ) -> None:
        self._entries.appendleft(HistoryEntry(
            original=original,
            translated=translated,
            source_lang=source_lang,
            target_lang=target_lang,
        ))

    @property
    def entries(self) -> list[HistoryEntry]:
        return list(self._entries)

    def toggle_favorite(self, entry: HistoryEntry) -> None:
        """Переключает is_favorite для записи. Пересобирает deque."""
        new_entry = replace(entry, is_favorite=not entry.is_favorite)
        self._entries = deque(
            (new_entry if e == entry else e for e in self._entries),
            maxlen=self._entries.maxlen,
        )

    def remove_entries(self, entries_to_remove: set) -> None:
        """Удаляет из истории все записи из переданного множества."""
        self._entries = deque(
            (e for e in self._entries if e not in entries_to_remove),
            maxlen=self._entries.maxlen,
        )

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    # ------------------------------------------------------------------
    # Персистентность
    # ------------------------------------------------------------------

    def save(self) -> None:
        path = _history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {
                "original":    e.original,
                "translated":  e.translated,
                "source_lang": e.source_lang,
                "target_lang": e.target_lang,
                "is_favorite": e.is_favorite,
            }
            for e in self._entries
        ]
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.debug(f"История сохранена: {len(data)} записей")

    @classmethod
    def load(cls, max_size: int = 100) -> "TranslationHistory":
        """Загружает историю из JSON. При любой ошибке возвращает пустую историю."""
        history = cls(max_size=max_size)
        path = _history_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            # Итерируем в обратном порядке (самая старая первая),
            # appendleft кладёт самую новую в начало — порядок сохраняется.
            for item in reversed(data):
                if not (isinstance(item, dict)
                        and "original" in item
                        and "translated" in item):
                    continue
                history._entries.appendleft(HistoryEntry(
                    original=item["original"],
                    translated=item["translated"],
                    source_lang=item.get("source_lang", ""),
                    target_lang=item.get("target_lang", ""),
                    is_favorite=item.get("is_favorite", False),
                ))
            logger.info(f"История загружена: {len(history)} записей")
        except FileNotFoundError:
            logger.debug("История: файл не найден, начинаем с пустой")
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"История: ошибка загрузки: {e}")
        return history
