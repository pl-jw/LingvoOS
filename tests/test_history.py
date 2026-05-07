"""
Тесты TranslationHistory.

ОБУЧЕНИЕ:
- deque(maxlen=N) автоматически удаляет старейшие элементы при превышении лимита.
- appendleft() добавляет в начало — проверяем, что entries[0] = последний добавленный.
- frozen=True у dataclass: объект нельзя изменить после создания, можно класть в set.
"""
from src.core.history import TranslationHistory, HistoryEntry


def test_history_starts_empty() -> None:
    h = TranslationHistory()
    assert len(h) == 0
    assert h.entries == []


def test_add_one_entry() -> None:
    h = TranslationHistory()
    h.add("hello", "Привет")
    assert len(h) == 1
    assert h.entries[0] == HistoryEntry("hello", "Привет")


def test_most_recent_entry_is_first() -> None:
    """Новый перевод должен стоять первым в списке."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.add("world", "Мир")
    assert h.entries[0].original == "world"
    assert h.entries[1].original == "hello"


def test_history_respects_max_size() -> None:
    """После max_size записей старейшие вытесняются."""
    h = TranslationHistory(max_size=3)
    h.add("a", "А")
    h.add("b", "Б")
    h.add("c", "В")
    h.add("d", "Г")   # вытесняет "a"

    assert len(h) == 3
    originals = [e.original for e in h.entries]
    assert "a" not in originals
    assert originals[0] == "d"


def test_entries_returns_copy() -> None:
    """entries возвращает список, изменение которого не влияет на историю."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    lst = h.entries
    lst.clear()
    assert len(h) == 1


def test_clear_empties_history() -> None:
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.clear()
    assert len(h) == 0
    assert h.entries == []


def test_duplicate_entries_allowed() -> None:
    """Одинаковые переводы не дедуплицируются — история честная."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.add("hello", "Привет")
    assert len(h) == 2
