# CLAUDE.md

Этот файл содержит инструкции для Claude Code (claude.ai/code) при работе с данным репозиторием.

## Команды

```bash
# Запустить все тесты
python -m pytest

# Запустить один файл тестов
python -m pytest tests/test_dict_progress.py -v

# Запустить один тест
python -m pytest tests/test_dict_progress.py::test_correct_clamps_at_5 -v

# Запустить приложение (режим разработки)
python main.py

# Собрать exe
pyinstaller LingvoOS.spec -y
```

Перед запуском необходимо активировать venv: `venv\Scripts\activate`.  
Линтер не подключён к CI — `ruff` и `black` есть в `pyproject.toml`, но не применяются принудительно.

## Архитектура

### Точка входа и сигнальные мосты (`main.py`)

`main.py` — это одна большая функция `main()`, которая владеет всем состоянием приложения. Межпоточное взаимодействие реализовано через тонкие сигнальные мосты на основе `QObject` (`CaptureBridge`, `PipelineBridge`, `AudioReadyBridge`, `IpaBridge`, `TtsBridge`) — каждый испускает сигнал из рабочего потока `ThreadPoolExecutor`, а слот в главном потоке Qt принимает его.

Конвейер перевода (запускается по горячей клавише):
```
CaptureService (поток pynput)
  → capture_bridge.text_captured (сигнал)
    → on_captured() (главный поток)
      → executor.submit(pipeline_task)
        Фаза 1: перевод → pipeline_bridge.result_ready → всплывающее окно показывается сразу
        Фаза 2: IPA (eSpeak) → ipa_bridge.ipa_ready → всплывающее окно обновляется
        Фаза 3: TTS src + tgt → audio_bridge.src/tgt_ready → появляются кнопки
```

### Два уровня конфигурации

- **`src/config.py`** (`Settings` через pydantic-settings): читает `.env` один раз при импорте. Хранит ключ DeepL API, уровень логирования и вычисленные пути. Работает как в режиме разработки (относительно `__file__`), так и в замороженном режиме PyInstaller (относительно `sys.executable`). `settings` — синглтон на уровне модуля.
- **`src/core/app_settings.py`** (`AppSettings` dataclass): пользовательские настройки во время выполнения (тема, целевой язык, голос TTS, геометрия окна). Сохраняются в `%APPDATA%/LingvoOS/settings.json`. Изменяемые — изменения через меню трея записываются немедленно.

### UI слой (`src/ui/`)

- **`popup.py`**: `TranslationPopup` — безрамочное плавающее окно. Содержит словарь `_THEMES` (Catppuccin Mocha/Latte) и `_resolve_theme_name()`, которая преобразует `"auto"` → текущий режим Windows. **Оба импортируются другими UI-модулями** (`main_window.py`, `flashcard_dialog.py`) — они являются общим источником темы.
  - `_THEMES["bg"]` — объект `QColor`; все остальные значения — hex-строки. При построении CSS использовать `c["bg"].name()`.
- **`main_window.py`**: `MainWindow(QMainWindow)` с тремя вкладками. Содержит приватные `_DictWidget`, `_StatsWidget`, `_BarChartWidget`. Также содержит `WordLookupPopup` (поиск слова по клику из истории, не путать с `TranslationPopup`).
- **`history_window.py`**: `HistoryWindow(QDialog)` — тонкая обёртка над `_HistoryWidget(QWidget)`. `__getattr__` на `HistoryWindow` делегирует к `_HistoryWidget` для обратной совместимости с тестами.
- **`flashcard_dialog.py`**: `FlashcardDialog(QDialog)` — немодальный (`show()`, не `exec()`). Ссылка должна храниться в `_DictWidget._flashcard_dlg`, чтобы предотвратить сборку мусора.

### Основные модели данных (`src/core/`)

Все персистентные модели следуют одному шаблону: classmethod `load()` (возвращает пустой экземпляр при любой ошибке), метод `save()` (записывает в `%APPDATA%/LingvoOS/`).

| Модуль | Класс | Хранилище |
| ------ | ----- | --------- |
| `history.py` | `TranslationHistory` | `history.json` |
| `stats.py` | `TranslationStats` | `stats.json` |
| `dictionary.py` | `Dictionary` + `DictionaryEntry` (frozen dataclass) | `dictionary.json` |
| `dict_progress.py` | `DictionaryProgress` | `dict_progress.json` |

`DictionaryProgress` хранит `dict[(word.lower(), target_lang) → int]` (уровни 0–5). Функция `_progress_path()` — на уровне модуля (не метод), чтобы тесты могли делать `monkeypatch` напрямую.

### Захват горячих клавиш (`src/core/capture.py`)

`GlobalHotKeys` из pynput ломается на нелатинских раскладках, потому что сопоставляет символы, а не физические клавиши. Исправление: сырой `pynput.keyboard.Listener`, проверяющий `key.vk` (Virtual Key Code). `_parse_hotkey()` преобразует `"ctrl+shift+q"` → `{"ctrl": True, "vk": 81, ...}`.

### Паттерны тестирования

- Qt-тесты требуют фикстуры `QApplication`: `QApplication.instance() or QApplication([])`. По возможности использовать scope `session`.
- Тесты с записью файлов (`DictionaryProgress`, `Dictionary` и др.) используют `monkeypatch` + `tmp_path` для перенаправления пути хранилища.
- Хелпер `_make_window()` в `test_main_window.py` создаёт `MainWindow` с пустыми объектами данных — следовать этому паттерну для новых тестов окон.
- Фикстуры с `autouse=True` патчат пути для всего файла (см. `test_dict_progress.py`).

### Сборка

`LingvoOS.spec` создаёт дистрибутив в виде **папки** (`dist/LingvoOS/LingvoOS.exe` + `_internal/`). Файл `.env` оказывается внутри `_internal/`. Если exe запущен во время пересборки, PyInstaller не сможет его перезаписать — сначала завершите процесс.
