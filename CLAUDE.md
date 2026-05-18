# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Run all tests
python -m pytest

# Run a single test file
python -m pytest tests/test_dict_progress.py -v

# Run a single test
python -m pytest tests/test_dict_progress.py::test_correct_clamps_at_5 -v

# Run the app (dev mode)
python main.py

# Build the exe
pyinstaller LingvoOS.spec -y
```

The venv must be activated first: `venv\Scripts\activate`.  
No linter is wired into CI — `ruff` and `black` are in `pyproject.toml` but not enforced.

## Architecture

### Entry point and signal bridges (`main.py`)

`main.py` is a single large function `main()` that owns all application state. Cross-thread communication uses thin `QObject` signal bridges (`CaptureBridge`, `PipelineBridge`, `AudioReadyBridge`, `IpaBridge`, `TtsBridge`) — each emits a signal from the `ThreadPoolExecutor` worker thread and a slot in the main Qt thread receives it.

Translation pipeline (triggered by hotkey):
```
CaptureService (pynput thread)
  → capture_bridge.text_captured (signal)
    → on_captured() (main thread)
      → executor.submit(pipeline_task)
        Phase 1: translate → pipeline_bridge.result_ready → popup shown immediately
        Phase 2: IPA (eSpeak) → ipa_bridge.ipa_ready → popup updated
        Phase 3: TTS src + tgt → audio_bridge.src/tgt_ready → buttons appear
```

### Two config layers

- **`src/config.py`** (`Settings` via pydantic-settings): reads `.env` once at import time. Holds the DeepL API key, log level, and computed paths. Works in both dev (`__file__`-relative) and PyInstaller frozen mode (`sys.executable`-relative). `settings` is a module-level singleton.
- **`src/core/app_settings.py`** (`AppSettings` dataclass): runtime user preferences (theme, target language, TTS voice, window geometry). Persisted to `%APPDATA%/LingvoOS/settings.json`. Mutable — changes via tray menu are written immediately.

### UI layer (`src/ui/`)

- **`popup.py`**: `TranslationPopup` — frameless floating window. Contains `_THEMES` dict (Catppuccin Mocha/Latte) and `_resolve_theme_name()` which maps `"auto"` → current Windows mode. **Both are imported by other UI modules** (`main_window.py`, `flashcard_dialog.py`) — they are the shared theme source.
  - `_THEMES["bg"]` is a `QColor` object; all other values are hex strings. Use `c["bg"].name()` when building CSS.
- **`main_window.py`**: `MainWindow(QMainWindow)` with three tabs. Contains private `_DictWidget`, `_StatsWidget`, `_BarChartWidget`. Also contains `WordLookupPopup` (word-click lookup from history, not to be confused with `TranslationPopup`).
- **`history_window.py`**: `HistoryWindow(QDialog)` is a thin wrapper around `_HistoryWidget(QWidget)`. `__getattr__` on `HistoryWindow` delegates to `_HistoryWidget` for backward-compat with tests.
- **`flashcard_dialog.py`**: `FlashcardDialog(QDialog)` — non-modal (`show()`, not `exec()`). The reference must be stored on `_DictWidget._flashcard_dlg` to prevent GC.

### Core data models (`src/core/`)

All persistent models follow the same pattern: `load()` classmethod (returns empty instance on any error), `save()` method (writes to `%APPDATA%/LingvoOS/`).

| Module | Class | Storage |
|--------|-------|---------|
| `history.py` | `TranslationHistory` | `history.json` |
| `stats.py` | `TranslationStats` | `stats.json` |
| `dictionary.py` | `Dictionary` + `DictionaryEntry` (frozen dataclass) | `dictionary.json` |
| `dict_progress.py` | `DictionaryProgress` | `dict_progress.json` |

`DictionaryProgress` stores `dict[(word.lower(), target_lang) → int]` (levels 0–5). Its `_progress_path()` is a module-level function (not a method) so tests can `monkeypatch` it directly.

### Hotkey capture (`src/core/capture.py`)

`GlobalHotKeys` from pynput breaks on non-Latin keyboard layouts because it matches by character, not by physical key. The fix is a raw `pynput.keyboard.Listener` that checks `key.vk` (Virtual Key Code). `_parse_hotkey()` converts `"ctrl+shift+q"` → `{"ctrl": True, "vk": 81, ...}`.

### Testing patterns

- Qt tests need a `QApplication` fixture: `QApplication.instance() or QApplication([])`. Scope it `session` when possible.
- File-writing tests (`DictionaryProgress`, `Dictionary`, etc.) use `monkeypatch` + `tmp_path` to redirect the storage path.
- `_make_window()` helper in `test_main_window.py` constructs `MainWindow` with empty data objects — follow this pattern for new window tests.
- `autouse=True` fixtures patch paths for the whole file (see `test_dict_progress.py`).

### Build

`LingvoOS.spec` produces a **folder** distribution (`dist/LingvoOS/LingvoOS.exe` + `_internal/`). The `.env` ends up inside `_internal/`. If the exe is running when rebuilding, PyInstaller cannot overwrite it — kill the process first.
