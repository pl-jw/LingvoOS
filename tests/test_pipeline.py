"""
Тесты логики pipeline из main.py.

ОБУЧЕНИЕ:
- truncate_for_translate — чистая функция без зависимостей, тестируется напрямую.
- Generation counter — тестируем паттерн, а не конкретную реализацию.
- Сигналы Qt через worker-поток тестировать сложно; тестируем логику изолированно.
"""
import pytest
from main import truncate_for_translate


# ---------------------------------------------------------------------------
# truncate_for_translate
# ---------------------------------------------------------------------------

def test_short_text_unchanged() -> None:
    """Текст короче лимита возвращается без изменений."""
    text = "Hello world."
    assert truncate_for_translate(text, 1500) == text


def test_exact_limit_unchanged() -> None:
    """Текст ровно по лимиту не обрезается."""
    text = "x" * 1500
    assert truncate_for_translate(text, 1500) == text


def test_truncates_at_period_boundary() -> None:
    """Длинный текст обрезается по ближайшей точке если она во второй половине лимита."""
    # граница на позиции 800, limit//2=750 → 800>750 → используется
    text = ("a" * 800) + ". " + ("b" * 1000)
    result = truncate_for_translate(text, 1500)
    assert result == "a" * 800 + "."


def test_truncates_at_exclamation_boundary() -> None:
    """Граница по восклицательному знаку работает."""
    text = ("a" * 800) + "! " + ("b" * 1000)
    result = truncate_for_translate(text, 1500)
    assert result.endswith("!")
    assert len(result) == 801


def test_truncates_at_question_boundary() -> None:
    """Граница по вопросительному знаку работает."""
    text = ("a" * 800) + "? " + ("b" * 1000)
    result = truncate_for_translate(text, 1500)
    assert result.endswith("?")
    assert len(result) == 801


def test_truncates_at_newline_boundary() -> None:
    """Граница по переносу строки работает."""
    text = ("a" * 800) + "\n" + ("b" * 1000)
    result = truncate_for_translate(text, 1500)
    assert result == "a" * 800 + "\n"


def test_fallback_to_hard_limit_when_no_boundary() -> None:
    """Если граница не найдена в первой половине — жёсткий обрез по лимиту."""
    text = "x" * 3000   # нет знаков препинания
    result = truncate_for_translate(text, 1500)
    assert result == "x" * 1500


def test_fallback_when_boundary_too_early() -> None:
    """Граница найдена, но слишком близко к началу (< limit//2) — жёсткий обрез."""
    # точка на позиции 100, лимит 1500 → cut=100 < 750 → fallback
    text = ("a" * 100) + ". " + ("b" * 2000)
    result = truncate_for_translate(text, 1500)
    assert result == text[:1500]


def test_prefers_latest_boundary() -> None:
    """Выбирается последняя граница перед лимитом, не первая."""
    # две точки: на 400 и 900, лимит 1500
    text = ("a" * 400) + ". " + ("b" * 500) + ". " + ("c" * 1000)
    result = truncate_for_translate(text, 1500)
    # граница на 902 > 750 (limit//2) — используется
    assert len(result) > 400
    assert result.endswith(".")


def test_different_limit() -> None:
    """Функция работает с любым лимитом, не только 1500."""
    # граница ". " на позиции 5, limit=20, limit//2=10 → 5 < 10 → жёсткий обрез
    text = "Short. " + "x" * 100
    result = truncate_for_translate(text, 20)
    assert result == text[:20]


def test_boundary_in_second_half_small_limit() -> None:
    """Граница в правильной зоне с маленьким лимитом."""
    # "aaaaaaaaa. bbb..." — точка на позиции 9, limit=15, limit//2=7 → 9>7 → используется
    text = ("a" * 9) + ". " + ("b" * 100)
    result = truncate_for_translate(text, 15)
    assert result == "a" * 9 + "."


# ---------------------------------------------------------------------------
# Generation counter — паттерн отмены устаревших задач
# ---------------------------------------------------------------------------

def test_stale_result_not_applied() -> None:
    """Worker с устаревшим gen не применяет результат."""
    current_gen: list[int] = [1]
    results: list[str] = []

    def emit_if_fresh(gen: int, value: str) -> None:
        if gen == current_gen[0]:
            results.append(value)

    # Первый worker стартовал с gen=1
    gen_1 = 1
    # Пока он работал, пришёл новый запрос
    current_gen[0] = 2
    # Первый worker завершился — результат устарел
    emit_if_fresh(gen_1, "stale")
    assert results == []


def test_fresh_result_applied() -> None:
    """Worker с актуальным gen применяет результат."""
    current_gen: list[int] = [2]
    results: list[str] = []

    def emit_if_fresh(gen: int, value: str) -> None:
        if gen == current_gen[0]:
            results.append(value)

    emit_if_fresh(2, "fresh")
    assert results == ["fresh"]


def test_multiple_stale_only_last_applies() -> None:
    """Из трёх запросов применяется только последний."""
    current_gen: list[int] = [3]
    results: list[str] = []

    def emit_if_fresh(gen: int, value: str) -> None:
        if gen == current_gen[0]:
            results.append(value)

    emit_if_fresh(1, "req1")
    emit_if_fresh(2, "req2")
    emit_if_fresh(3, "req3")
    assert results == ["req3"]
