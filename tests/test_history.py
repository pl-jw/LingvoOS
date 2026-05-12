"""
Тесты TranslationHistory.

ОБУЧЕНИЕ:
- deque(maxlen=N) автоматически удаляет старейшие элементы при превышении лимита.
- appendleft() добавляет в начало — проверяем, что entries[0] = последний добавленный.
- frozen=True у dataclass: объект нельзя изменить после создания, можно класть в set.
- monkeypatch.setattr на функцию-фабрику пути (_history_path) изолирует I/O от реальной FS.
- TranslationHistory.load() — классметод, создаёт новый объект; патчим путь до вызова.
"""
import json
import pytest
from pathlib import Path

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


def test_remove_entries_removes_matching() -> None:
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.add("world", "Мир")
    h.add("hi",    "Привет")
    to_remove = {h.entries[0]}   # "hi" — самый свежий
    h.remove_entries(to_remove)
    assert len(h) == 2
    assert all(e.original != "hi" for e in h.entries)


def test_remove_entries_preserves_order() -> None:
    h = TranslationHistory()
    h.add("a", "А")
    h.add("b", "Б")
    h.add("c", "В")
    to_remove = {h.entries[1]}   # "b"
    h.remove_entries(to_remove)
    originals = [e.original for e in h.entries]
    assert originals == ["c", "a"]


def test_remove_entries_empty_set_noop() -> None:
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.remove_entries(set())
    assert len(h) == 1


def test_add_with_lang_fields() -> None:
    """add() принимает source_lang и target_lang."""
    h = TranslationHistory()
    h.add("hello", "Привет", source_lang="EN", target_lang="RU")
    e = h.entries[0]
    assert e.source_lang == "EN"
    assert e.target_lang == "RU"


# ---------------------------------------------------------------------------
# Персистентность: save / load
# ---------------------------------------------------------------------------

@pytest.fixture
def history_path(tmp_path: Path, monkeypatch) -> Path:
    """Перенаправляет _history_path() во временную директорию."""
    path = tmp_path / "history.json"
    monkeypatch.setattr("src.core.history._history_path", lambda: path)
    return path


def test_save_creates_file(history_path: Path) -> None:
    h = TranslationHistory()
    h.add("hello", "Привет", source_lang="EN", target_lang="RU")
    h.save()
    assert history_path.exists()


def test_save_load_roundtrip(history_path: Path) -> None:
    """Порядок записей сохраняется при сохранении и загрузке."""
    h = TranslationHistory()
    h.add("hello", "Привет", source_lang="EN", target_lang="RU")
    h.add("world", "Мир")
    h.save()

    h2 = TranslationHistory.load()
    assert len(h2) == 2
    assert h2.entries[0].original == "world"   # последний добавленный = первый
    assert h2.entries[1].original == "hello"
    assert h2.entries[1].source_lang == "EN"
    assert h2.entries[1].target_lang == "RU"


def test_save_valid_json(history_path: Path) -> None:
    """save() записывает корректный JSON."""
    h = TranslationHistory()
    h.add("hi", "привет")
    h.save()
    data = json.loads(history_path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert data[0]["original"] == "hi"
    assert data[0]["translated"] == "привет"


def test_load_missing_file(history_path: Path) -> None:
    """load() при отсутствии файла возвращает пустую историю."""
    # history_path не создан — файла нет
    h = TranslationHistory.load()
    assert len(h) == 0


def test_load_invalid_json(history_path: Path) -> None:
    """load() при повреждённом JSON возвращает пустую историю."""
    history_path.write_text("not valid json", encoding="utf-8")
    h = TranslationHistory.load()
    assert len(h) == 0


def test_load_skips_invalid_items(history_path: Path) -> None:
    """load() пропускает элементы без обязательных ключей."""
    data = [
        {"original": "hi", "translated": "привет"},
        {"bad": "item"},
        {"original": "only_original"},   # нет translated
    ]
    history_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    h = TranslationHistory.load()
    assert len(h) == 1
    assert h.entries[0].original == "hi"


def test_load_respects_max_size(history_path: Path) -> None:
    """load() не превышает переданный max_size."""
    data = [{"original": f"w{i}", "translated": f"с{i}"} for i in range(10)]
    history_path.write_text(json.dumps(data), encoding="utf-8")
    h = TranslationHistory.load(max_size=3)
    assert len(h) == 3


# ---------------------------------------------------------------------------
# Избранное
# ---------------------------------------------------------------------------

def test_entry_has_is_favorite_default_false() -> None:
    """HistoryEntry.is_favorite по умолчанию False."""
    e = HistoryEntry("hello", "Привет")
    assert e.is_favorite is False


def test_toggle_favorite_sets_true() -> None:
    """toggle_favorite() ставит is_favorite=True на не-избранной записи."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    entry = h.entries[0]
    h.toggle_favorite(entry)
    assert h.entries[0].is_favorite is True


def test_toggle_favorite_sets_false() -> None:
    """toggle_favorite() снимает is_favorite если уже True."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.toggle_favorite(h.entries[0])
    h.toggle_favorite(h.entries[0])   # второй раз — снимаем
    assert h.entries[0].is_favorite is False


def test_toggle_favorite_preserves_order() -> None:
    """toggle_favorite не меняет порядок записей."""
    h = TranslationHistory()
    h.add("a", "А")
    h.add("b", "Б")
    h.add("c", "В")
    entry_b = h.entries[1]   # "b" стоит посередине
    h.toggle_favorite(entry_b)
    originals = [e.original for e in h.entries]
    assert originals == ["c", "b", "a"]
    assert h.entries[1].is_favorite is True


def test_save_includes_is_favorite(history_path: Path) -> None:
    """save() включает поле is_favorite в JSON."""
    h = TranslationHistory()
    h.add("hello", "Привет")
    h.toggle_favorite(h.entries[0])
    h.save()
    data = json.loads(history_path.read_text(encoding="utf-8"))
    assert data[0]["is_favorite"] is True


def test_load_backward_compat_no_is_favorite_field(history_path: Path) -> None:
    """load() принимает JSON без поля is_favorite — ставит False по умолчанию."""
    data = [{"original": "hi", "translated": "привет"}]
    history_path.write_text(json.dumps(data), encoding="utf-8")
    h = TranslationHistory.load()
    assert h.entries[0].is_favorite is False
