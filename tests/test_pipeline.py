"""
Тесты логики pipeline из main.py.

ОБУЧЕНИЕ:
- Generation counter — паттерн отмены устаревших задач.
- Сигналы Qt через worker-поток тестировать сложно; тестируем логику изолированно.
"""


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
