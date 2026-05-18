# DAY 21 — FlashcardDialog + DictionaryProgress

## Что мы построили

Режим изучения слов из словаря: диалог-карточки с тремя состояниями и отслеживанием прогресса между сессиями.

1. `DictionaryProgress` — хранит уровни знания (0–5) отдельно от данных словаря, персистирует в JSON
2. `FlashcardDialog` — QDialog с 3-состояниями: вопрос → ответ → итоги
3. Кнопка «Учить» в `_DictWidget`, `progress` пробрасывается через `MainWindow` и `main.py`

---

## 1. Отдельный класс для прогресса — почему не в `DictionaryEntry`

Первый инстинкт — добавить поле `level: int` прямо в `DictionaryEntry`. Но это нарушает два принципа:

**Frozen dataclass не должен меняться.** `DictionaryEntry` помечен `@dataclass(frozen=True)` — это значит, что Python запрещает изменение атрибутов после создания. Это сделано намеренно: данные о слове (word, translation, source_lang) стабильны. Уровень знания — это другое измерение, которое меняется постоянно.

**Принцип единственной ответственности.** `DictionaryEntry` — запись данных. `DictionaryProgress` — состояние изучения. Смешивать их значит, что `DictionaryEntry` нужно перезаписывать каждый раз при ответе на карточку — хотя само слово не изменилось.

```python
class DictionaryProgress:
    def __init__(self) -> None:
        self._levels: dict[tuple[str, str], int] = {}

    def get_level(self, word: str, target_lang: str) -> int:
        return self._levels.get((word.lower(), target_lang), 0)

    def correct(self, word: str, target_lang: str) -> None:
        key = (word.lower(), target_lang)
        self._levels[key] = min(self._levels.get(key, 0) + 1, 5)

    def wrong(self, word: str, target_lang: str) -> None:
        key = (word.lower(), target_lang)
        self._levels[key] = max(self._levels.get(key, 0) - 1, 0)
```

**Ключ `(word.lower(), target_lang)`** — кортеж. Кортежи хешируются и могут быть ключами словаря, в отличие от списков. `word.lower()` — регистронезависимость: «Run» и «run» — одно слово.

**`min(value + 1, 5)` и `max(value - 1, 0)`** — зажимы (clamps). Проще и надёжнее, чем `if/else`. Уровень никогда не выйдет за пределы 0–5 независимо от количества вызовов.

---

## 2. Модульная функция `_progress_path` для тестируемости

```python
def _progress_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "dict_progress.json"
    return Path(__file__).resolve().parent.parent.parent / "dict_progress.json"
```

Функция живёт на уровне модуля, а не внутри класса. Это ключевое решение для тестируемости:

```python
# В тесте:
monkeypatch.setattr(
    "src.core.dict_progress._progress_path",
    lambda: tmp_path / "dict_progress.json",
)
```

Если бы `_progress_path` была методом класса, пришлось бы патчить метод через экземпляр или класс — сложнее и менее явно. Модульная функция патчится прямо по строке импорта.

**`autouse=True` в pytest fixture:**
```python
@pytest.fixture(autouse=True)
def patch_path(monkeypatch, tmp_path):
    monkeypatch.setattr("src.core.dict_progress._progress_path", ...)
```

`autouse=True` — фикстура применяется ко всем тестам в файле автоматически. Не нужно перечислять её в каждой функции. Используй когда фикстура нужна всем тестам без исключения (например, мок на файловую систему).

---

## 3. `load()` — защита от всех ошибок

```python
@classmethod
def load(cls) -> "DictionaryProgress":
    dp = cls()
    path = _progress_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data:
            if not isinstance(item, dict):
                continue
            word = item.get("word")
            lang = item.get("target_lang")
            level = item.get("level")
            if not isinstance(word, str) or not isinstance(lang, str):
                continue
            if not isinstance(level, int):
                continue
            dp._levels[(word.lower(), lang)] = max(0, min(5, level))
    except FileNotFoundError:
        logger.debug("DictionaryProgress: file not found, starting empty")
    except Exception as e:
        logger.warning(f"DictionaryProgress: load error: {e}")
    return dp
```

**Почему сначала `FileNotFoundError`, потом общий `Exception`:** Python проверяет `except`-блоки сверху вниз. `FileNotFoundError` — ожидаемое нормальное состояние (первый запуск), логируем как `debug`. Остальные исключения — неожиданные, логируем как `warning`. Если поставить только `except Exception`, потеряем различие в уровне логирования.

**Валидация каждого элемента JSON:** JSON может содержать что угодно. `isinstance(item, dict)` гарантирует, что это объект, а не строка или число. `isinstance(level, int)` защищает от `"level": "три"` (строка вместо числа). `max(0, min(5, level))` зажимает уже при загрузке — защита от ручного редактирования файла.

---

## 4. `QDialog.show()` vs `exec()` — блокирующий и неблокирующий режимы

| Метод | Что делает | Когда использовать |
|-------|-----------|-------------------|
| `exec()` | Запускает локальный event loop, блокирует родителя | Модальные диалоги («Сохранить?», «Вы уверены?») |
| `show()` | Показывает окно, не блокирует | Немодальные окна (словарь, панель инструментов) |
| `open()` | Как `exec()` но window-modal, не app-modal | Редко нужен |

`FlashcardDialog` используется с `show()` — пользователь может вернуться к главному окну во время изучения, не закрывая диалог.

**Проблема GC с `show()`:**

```python
def _on_study(self) -> None:
    from src.ui.flashcard_dialog import FlashcardDialog
    self._flashcard_dlg = FlashcardDialog(...)  # сохраняем ссылку!
    self._flashcard_dlg.show()
```

Если написать просто:
```python
FlashcardDialog(...).show()
```

Python создаёт объект, вызывает `show()` и... уничтожает объект сборщиком мусора, потому что на него нет живых ссылок. Диалог закроется немедленно или при первом тике event loop. Хранение ссылки в `self._flashcard_dlg` предотвращает это.

---

## 5. 3-состояния через `setVisible()` vs `QStackedWidget`

Три состояния: вопрос, ответ, итоги.

**Вариант A — `QStackedWidget`:**
```python
stack = QStackedWidget()
stack.addWidget(question_page)
stack.addWidget(answer_page)
stack.addWidget(summary_page)
stack.setCurrentIndex(1)  # переключить на ответ
```

**Вариант B — `setVisible()`:**
```python
def _show_answer(self) -> None:
    self._trans_label.setVisible(True)
    self._show_btn.setVisible(False)
    self._knew_btn.setVisible(True)
    self._unknown_btn.setVisible(True)
```

Мы выбрали вариант B, потому что:
- Всего ~10 виджетов — не нужна сложность стека
- Часть виджетов (слово, прогресс) видна в нескольких состояниях — в `QStackedWidget` пришлось бы дублировать их
- Код читается как «что показываем, что скрываем» — явно и понятно

**`QStackedWidget` лучше** когда состояний много (5+) или каждое состояние — полностью независимый экран.

---

## 6. State machine — почему `_show_question()` вызывается из `__init__`

```python
def __init__(self, ...) -> None:
    ...
    self._build_ui()
    self._apply_theme()
    self._show_question()   # ВСЕГДА последним
```

Это гарантирует инвариант: диалог всегда создаётся в состоянии «вопрос». Тесты могут сразу вызывать `_show_answer()` без предварительной настройки:

```python
def test_save_called_after_each_answer(qapp, monkeypatch):
    dlg = FlashcardDialog(d, p)   # уже в состоянии «вопрос»
    dlg._show_answer()            # переходим в «ответ»
    dlg._on_knew()                # проверяем save
```

Альтернатива — отдельный `start()` метод — требует от caller помнить его вызвать. Нарушает принцип наименьшего удивления.

---

## 7. Сортировка карточек по уровню

```python
entries = list(dictionary.entries)
entries.sort(key=lambda e: progress.get_level(e.word, e.target_lang))
self._cards = entries[:_MAX_SESSION]
```

`list()` — создаём копию, чтобы не менять порядок в оригинальном `dictionary.entries`.

`key=lambda e: progress.get_level(...)` — сортировка по значению, которое не хранится в объекте. Это стандартный паттерн Python: передать `key`-функцию вместо реализации `__lt__`.

`_MAX_SESSION = 20` как константа модуля (не magic number в коде) — легко найти и изменить.

Слова с `level=0` (неизвестные) выйдут первыми. Слова с `level=5` (хорошо знакомые) — последними или вообще не попадут в сессию, если слов больше 20.

---

## 8. Кнопка «Учить» — enabled/disabled по состоянию словаря

```python
def populate(self) -> None:
    ...
    self._filter(self._search.text())
    self._study_btn.setEnabled(bool(self._dictionary.entries))  # в конце
```

`bool([])` → `False`, `bool([entry])` → `True`. Простая проверка: есть слова — кнопка активна, нет — отключена.

Кнопка ставится **в конце** `populate()`, а не в `_build_ui()`:
- `_build_ui()` строит виджеты один раз с начальным состоянием (`setEnabled(False)`)
- `populate()` вызывается при каждом изменении словаря и корректирует состояние

Это стандартный паттерн Qt: создание UI отделено от его заполнения данными.

---

## Итог дня

| Что построили | Где |
|--------------|-----|
| `DictionaryProgress` — уровни 0–5 + JSON | `src/core/dict_progress.py` |
| `FlashcardDialog` — 3-состояния + очередь | `src/ui/flashcard_dialog.py` |
| Кнопка «Учить» + `_on_study()` | `src/ui/main_window.py` |
| `progress=None` параметр `MainWindow` | `src/ui/main_window.py` |
| `DictionaryProgress.load()` + wiring | `main.py` |
| 12 тестов `DictionaryProgress` | `tests/test_dict_progress.py` |
| 6 тестов `FlashcardDialog` + кнопка | `tests/test_flashcard_dialog.py` |

**300/300 тестов — все зелёные.**
