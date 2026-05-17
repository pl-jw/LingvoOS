# DAY 21 — Flashcard Study Mode Design Spec

**Date:** 2026-05-17
**Scope:** Add a flashcard study mode to the LingvoOS MainWindow Dictionary tab.

---

## Overview

A `FlashcardDialog` opens from a `«Учить»` button in the Словарь tab of `MainWindow`. It cycles through saved dictionary words, tracks per-word progress (level 0–5) between sessions, and shows a summary at the end.

---

## Architecture

### New files

**`src/core/dict_progress.py`** — `DictionaryProgress`
- Stores `dict[(word.lower(), target_lang) → int]` where int is level 0–5.
- `get_level(word: str, target_lang: str) -> int` — returns 0 if word not seen before.
- `correct(word: str, target_lang: str) -> None` — increments level, max 5.
- `wrong(word: str, target_lang: str) -> None` — decrements level, min 0.
- `save() -> None` — writes JSON to `%APPDATA%/LingvoOS/dict_progress.json`.
- `load(cls) -> DictionaryProgress` — classmethod; returns empty progress on any error.

**`src/ui/flashcard_dialog.py`** — `FlashcardDialog(QDialog)`
- Constructor: `__init__(self, dictionary: Dictionary, progress: DictionaryProgress, theme: str = "dark", parent=None)`.
- Manages card queue and UI state transitions.

### Modified files

**`src/ui/main_window.py`** — `_DictWidget`
- Add `_study_btn = QPushButton("Учить")`.
- Enabled when `dictionary.entries` is non-empty; disabled otherwise.
- Clicking opens `FlashcardDialog(dictionary, progress)`.
- `MainWindow.__init__` receives `progress: DictionaryProgress` parameter.

**`main.py`**
- `progress = DictionaryProgress.load()` at startup.
- Pass `progress` to `MainWindow(history=..., stats=..., dictionary=..., progress=..., app_settings=...)`.

---

## FlashcardDialog — Card Queue

- Session size: `min(len(dictionary.entries), 20)` cards.
- Ordering: sorted ascending by `progress.get_level(entry.word, entry.target_lang)` — level-0 words appear first (need the most practice).
- Each card shown exactly once per session.
- After each answer, `progress.correct()` or `progress.wrong()` is called immediately and `progress.save()` is called.

---

## FlashcardDialog — UI State Machine

Three states rendered in the same dialog window:

```
[question] → "Показать перевод" → [answer] → "✓ Знал" / "✗ Не знал" → next card
                                                                        ↓ (last card)
                                                                     [summary]
```

### State: question
- Top: progress label `«3 / 10»` + star rating `«★★☆☆☆»` (filled stars = current level).
- Center: large word label (`entry.word`) + small language tag (`entry.source_lang`).
- Bottom: `QPushButton("Показать перевод")`.
- Answer area and Знал/Не знал buttons are hidden.

### State: answer
- Word and progress remain visible.
- Translation label appears below word.
- `«Показать перевод»` button hidden.
- `QPushButton("✓ Знал")` (green) and `QPushButton("✗ Не знал")` (red) appear.

### State: summary
- All card UI hidden.
- Center label: `«Готово! N из M правильно»`.
- `QPushButton("Закрыть")` calls `accept()`.

---

## DictionaryProgress — Persistence

JSON format:
```json
[
  {"word": "run", "target_lang": "RU", "level": 3},
  {"word": "table", "target_lang": "RU", "level": 1}
]
```

- Key for lookup: `(word.lower(), target_lang)`.
- `load()`: skips items missing `word` or `target_lang`; skips non-int `level`; graceful on FileNotFoundError or JSONDecodeError.
- `save()`: creates parent directory if needed (`mkdir(parents=True, exist_ok=True)`).

---

## Testing

### `tests/test_dict_progress.py` — 10 tests

| Test | What it checks |
|------|---------------|
| `test_default_level_zero` | `get_level()` for unknown word returns 0 |
| `test_correct_increments` | `correct()` raises level 0 → 1 |
| `test_correct_clamps_at_5` | `correct()` at level 5 stays 5 |
| `test_wrong_decrements` | `wrong()` lowers level 3 → 2 |
| `test_wrong_clamps_at_0` | `wrong()` at level 0 stays 0 |
| `test_different_langs_independent` | same word, different target_lang → independent levels |
| `test_save_creates_file` | `save()` creates JSON file |
| `test_save_load_roundtrip` | save then load → same levels |
| `test_load_missing_file` | missing file → empty progress |
| `test_load_invalid_json` | corrupt JSON → empty progress |

### `tests/test_flashcard_dialog.py` — 3 tests

| Test | What it checks |
|------|---------------|
| `test_dialog_creates_without_crash` | `FlashcardDialog(dict, progress)` instantiates |
| `test_study_btn_disabled_empty_dict` | `_study_btn` disabled when `Dictionary()` is empty |
| `test_study_btn_enabled_with_entries` | `_study_btn` enabled when dictionary has ≥ 1 word |

---

## AppSettings

No new fields required. `DictionaryProgress` manages its own path independently (same pattern as `Dictionary`, `TranslationHistory`, `TranslationStats`).

---

## Out of Scope

- Packaging (PyInstaller one-file / installer) — deferred to a future session.
- Spaced repetition scheduling with dates (next review date, SM-2 algorithm) — current simple level system is sufficient.
- Animations or sound effects in the flashcard dialog.
