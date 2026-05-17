# DAY 21 — Flashcard Study Mode Design Spec

**Date:** 2026-05-17
**Scope:** Add a flashcard study mode to the LingvoOS MainWindow Dictionary tab.

---

## Overview

A `FlashcardDialog` opens (non-modally) from a `«Учить»` button in the Словарь tab of
`MainWindow`. It cycles through saved dictionary words, tracks per-word progress
(level 0–5) between sessions, and shows a summary at the end.

---

## Architecture

### New files

**`src/core/dict_progress.py`** — `DictionaryProgress`

- Internal storage: `dict[(word.lower(), target_lang) → int]`, level range 0–5.
- `get_level(word: str, target_lang: str) -> int` — 0 for unknown words.
- `correct(word: str, target_lang: str) -> None` — `level = min(level + 1, 5)`.
- `wrong(word: str, target_lang: str) -> None` — `level = max(level - 1, 0)`.
- `save() -> None` — writes JSON to `%APPDATA%/LingvoOS/dict_progress.json`;
  creates parent directory if needed.
- `@classmethod load(cls) -> "DictionaryProgress"` — returns empty instance on
  `FileNotFoundError`, `JSONDecodeError`, or any other exception.

**`src/ui/flashcard_dialog.py`** — `FlashcardDialog(QDialog)`

- Constructor: `__init__(self, dictionary, progress, theme="dark", parent=None)`.
- Opened with `show()` (non-modal). `closeEvent` needs no override.
- `_apply_theme()` imports `_THEMES` and `_resolve_theme_name` from `src.ui.popup`.
  Resolve the theme string first: `resolved = _resolve_theme_name(theme)` to handle
  `"auto"` → `"dark"` or `"light"`. Then: `c = dict(_THEMES[resolved])`.
  `c["bg"]` is a `QColor` — convert with `c["bg"].name()` (same pattern as
  existing `_DictWidget.apply_theme()`).
- Button colours:
  - `«✓ Знал»`: hardcoded per theme — dark `#A6E3A1`, light `#40A02B`
    (no `"green"` key exists in `_THEMES`).
  - `«✗ Не знал»`: use `c["red"]` from the theme dict.

### Modified files

**`src/ui/main_window.py`** — `_DictWidget` and `MainWindow`

`_DictWidget.__init__` new signature. Both new params have defaults so existing
`_DictWidget(d)` and `_DictWidget(d, parent=self)` calls work without changes:

```python
def __init__(
    self,
    dictionary: Dictionary,
    progress: Optional["DictionaryProgress"] = None,
    theme: str = "dark",
    parent=None,
) -> None:
    self._dictionary = dictionary
    self._progress = progress or DictionaryProgress()
    self._theme = theme  # theme name string for passing to FlashcardDialog
```

`_study_btn = QPushButton("Учить")` is added to the bottom row of `_DictWidget`,
**after** `_delete_btn` (same `QHBoxLayout`), using the same base `QPushButton`
stylesheet. Initial state in `_build_ui()`: disabled
(`self._study_btn.setEnabled(False)`). `populate()` corrects the state at the
end: `self._study_btn.setEnabled(bool(self._dictionary.entries))`.

Dialog opened on click. Reference stored on `self` to prevent garbage collection:

```python
def _on_study(self) -> None:
    self._flashcard_dlg = FlashcardDialog(
        self._dictionary, self._progress, theme=self._theme, parent=self
    )
    self._flashcard_dlg.show()
```

`MainWindow.__init__` gains `progress` as an optional parameter inserted **after**
`app_settings` and **before** the existing optional kwargs:

```python
def __init__(
    self,
    history: TranslationHistory,
    stats: TranslationStats,
    dictionary: Dictionary,
    app_settings,
    progress=None,          # NEW — inserted here
    translator=None,
    phonetics=None,
    tts=None,
    executor=None,
    parent=None,
) -> None:
    self._progress = progress or DictionaryProgress()
```

In `MainWindow._build_ui()`, `_DictWidget` is constructed as:

```python
self._dict_widget = _DictWidget(
    dictionary,
    progress=self._progress,
    theme=app_settings.theme,
    parent=self,
)
```

Existing `_make_window()` in `tests/test_main_window.py` passes 4 positional args
and omits `progress`; this continues to work without modification.

**`main.py`** — inside `main()`:

```python
history    = TranslationHistory.load(max_size=100)
stats      = TranslationStats.load()
dictionary = Dictionary.load()
progress   = DictionaryProgress.load()          # NEW
```

The `open_main_window()` closure captures `progress` from `main()`'s local scope
and passes `progress=progress` to `MainWindow(...)`.

---

## FlashcardDialog — Card Queue

- Session size: `M = min(len(dictionary.entries), 20)` cards.
- Ordering: entries sorted ascending by `progress.get_level(entry.word, entry.target_lang)`;
  level-0 words appear first.
- Each card shown exactly once per session. Summary is shown when all M cards
  have been answered (card index reaches M).
- After each answer: call `progress.correct()` or `progress.wrong()`, then
  `progress.save()`. No additional save on `accept()` or window close.

---

## FlashcardDialog — UI State Machine

```
[question] → _show_answer() → [answer] → _on_knew()/_on_unknown() → [question] (next card)
                                                                    ↓ (last card)
                                                                 [summary]
```

Private methods: `_show_question()`, `_show_answer()`, `_on_knew()`, `_on_unknown()`.

`__init__` calls `_show_question()` at the end of construction so the dialog
starts in question state immediately (no explicit call needed in tests or callers).
`_show_answer()` may be called unconditionally from question state (no guard).
`_on_knew()` and `_on_unknown()` call `progress.correct()`/`progress.wrong()`,
call `progress.save()`, then automatically advance: call `_show_question()` for
the next card or transition to summary state if all cards exhausted.
No explicit `_next()` call is needed from the test or caller.

### State: question

- Top row: progress label `«3 / 10»` (card index / M) and star rating
  (5 characters: `★` per level point; level-0 shows `«☆☆☆☆☆»`).
- Center: large word label (`entry.word`) + small language tag (`entry.source_lang`).
- Bottom: `QPushButton("Показать перевод")`. Answer widgets hidden.

### State: answer

- Word and progress row remain visible.
- Translation label (`entry.translation`) appears below word.
- `«Показать перевод»` hidden.
- `QPushButton("✓ Знал")` and `QPushButton("✗ Не знал")` appear.

### State: summary

- Card widgets hidden.
- Center label: `«Готово! N из M правильно»`
  (`N` = correct answers this session, `M` = session size).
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

`load()` rules:

- Skip items not `dict` or missing `word` / `target_lang`.
- Skip items where `level` is not `int`.
- Clamp loaded level: `max(0, min(5, level))`.
- Return empty progress on `FileNotFoundError`, `JSONDecodeError`, any `Exception`.

---

## Testing

### `tests/test_dict_progress.py` — 12 tests

| Test | What it checks |
|------|----------------|
| `test_default_level_zero` | `get_level()` unknown word → 0 |
| `test_correct_increments` | `correct()` → 0 becomes 1 |
| `test_correct_clamps_at_5` | `correct()` at 5 stays 5 |
| `test_wrong_decrements` | `wrong()` → 3 becomes 2 |
| `test_wrong_clamps_at_0` | `wrong()` at 0 stays 0 |
| `test_different_langs_independent` | same word, two target langs → independent levels |
| `test_case_insensitive_key` | `correct("Run","RU")` → `get_level("run","RU") == 1` |
| `test_load_clamps_out_of_range` | level 7 in JSON → loaded as 5 |
| `test_save_creates_file` | `save()` creates JSON at monkeypatched path |
| `test_save_load_roundtrip` | save + load → same levels |
| `test_load_missing_file` | no file → empty progress |
| `test_load_invalid_json` | corrupt JSON → empty progress |

### `tests/test_flashcard_dialog.py` — 6 tests

`_DictWidget` instantiations pass `DictionaryProgress()` explicitly as second arg.
`FlashcardDialog` opened with `show()` (non-modal). Internal methods called
directly. Pre-set levels by calling `correct(word, lang)` N times per word.
For `test_save_called_after_each_answer`: pass a real `DictionaryProgress`
instance and `monkeypatch` its `save` method before the test.

| Test | What it checks |
|------|----------------|
| `test_dialog_creates_without_crash` | `FlashcardDialog(dict, progress)` constructs |
| `test_study_btn_disabled_empty_dict` | `_study_btn` disabled for empty dictionary |
| `test_study_btn_enabled_with_entries` | `_study_btn` enabled after `populate()` with ≥ 1 word |
| `test_queue_ordering_by_level` | 3 words pre-set to levels 2/0/1; first card has level-0 word |
| `test_save_called_after_each_answer` | monkeypatch `progress.save`; dialog starts in question state (from `__init__`); call `_show_answer()` then `_on_knew()`; assert `save` called once |
| `test_summary_shows_correct_count` | loop M times: call `_show_answer()` then `_on_knew()`; assert summary label text contains correct `N/M` |

---

## AppSettings

No new fields required.

---

## Out of Scope

- Packaging (PyInstaller one-file / installer) — deferred.
- SM-2 spaced repetition with dates and intervals.
- Animations or sound effects.
