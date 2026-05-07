"""
История переводов — последние N записей в памяти.

ОБУЧЕНИЕ:
- deque (double-ended queue) с maxlen: при добавлении сверх лимита
  старейший элемент автоматически удаляется с другого конца.
- appendleft() добавляет в начало — свежий перевод всегда первый.
- @dataclass(frozen=True) — неизменяемая запись; безопасно хранить в set,
  использовать как ключ dict, передавать между потоками без блокировок.
"""
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class HistoryEntry:
    original:   str
    translated: str


class TranslationHistory:
    """Хранит последние max_size переводов. Thread-safe для чтения."""

    def __init__(self, max_size: int = 10) -> None:
        self._entries: deque[HistoryEntry] = deque(maxlen=max_size)

    def add(self, original: str, translated: str) -> None:
        """Добавляет новую запись в начало. Дубликаты не проверяются."""
        self._entries.appendleft(HistoryEntry(original=original, translated=translated))

    @property
    def entries(self) -> list[HistoryEntry]:
        """Возвращает копию списка от новых к старым."""
        return list(self._entries)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)
