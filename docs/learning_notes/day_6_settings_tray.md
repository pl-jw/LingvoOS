# DAY 6 — Настройки в трее, JSON-персистентность, QActionGroup

> Сегодня LingvoOS научился запоминать предпочтения пользователя и давать доступ к ним прямо из трея. Три темы: **JSON-сериализация dataclass**, **QActionGroup для radio-меню**, **системные уведомления**.

---

## 1. AppSettings — JSON-персистентность для рантайм-настроек

### Зачем отдельный класс, если уже есть `config.py`?

`src/config.py` читает `.env` **один раз при старте** — там API-ключ, хоткей, уровень лога. Менять их «на ходу» рискованно или бессмысленно.

`AppSettings` — настройки, которые **пользователь меняет через меню**: язык перевода, голос TTS. Они должны:
- Применяться мгновенно (без перезапуска).
- Сохраняться между запусками (JSON-файл).

### Структура

```python
from dataclasses import dataclass, asdict
import json

@dataclass
class AppSettings:
    target_lang: str = "RU"
    tts_voice:   str = "en-US-GuyNeural"

    @classmethod
    def load(cls) -> "AppSettings":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {k: v for k, v in data.items()
                     if k in cls.__dataclass_fields__ and isinstance(v, str)}
            return cls(**known)
        except (FileNotFoundError, json.JSONDecodeError, TypeError):
            return cls()   # умолчания при любой ошибке

    def save(self) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False))
```

### dataclasses.asdict() — почему не просто `obj.__dict__`?

`json.dumps` не умеет сериализовать dataclass напрямую. `__dict__` даёт плоский dict, но `asdict()` **рекурсивен** — работает с вложенными dataclass, списками и т.д.

```python
@dataclass
class Inner:
    x: int = 1

@dataclass
class Outer:
    inner: Inner = field(default_factory=Inner)
    name: str = "test"

import json, dataclasses
print(json.dumps(dataclasses.asdict(Outer())))
# {"inner": {"x": 1}, "name": "test"}   ← вложенный тоже сериализован
```

### Почему %APPDATA%, а не папка проекта?

| Место | Плюсы | Минусы |
|---|---|---|
| Папка проекта | Просто | Не работает если установлен в Program Files (нет прав записи) |
| `%APPDATA%\LingvoOS\` | Стандартно для Windows, всегда есть права | Чуть сложнее найти вручную |

`%APPDATA%` — `C:\Users\<user>\AppData\Roaming`. Используется Steam, VS Code, Discord и т.д.

---

## 2. QActionGroup — radio-поведение в меню

### Проблема без QActionGroup

Представим меню «Язык перевода» с 5 пунктами. Каждый — `setCheckable(True)`. Без группы можно выбрать все 5 одновременно — это неправильно, должен быть один активный.

Наивный способ: при выборе одного вручную снимать галочку с остальных:
```python
def on_ru_clicked():
    de_act.setChecked(False)
    fr_act.setChecked(False)
    es_act.setChecked(False)
    en_act.setChecked(False)
    # и только потом логика...
```

Это O(n²) кода и баги при добавлении нового языка.

### Решение — QActionGroup

```python
from PyQt6.QtGui import QActionGroup

lang_menu  = tray_menu.addMenu("Язык перевода")
lang_group = QActionGroup(lang_menu)
lang_group.setExclusive(True)   # radio-поведение

for code, label in LANGUAGES:
    act = lang_menu.addAction(label)
    act.setCheckable(True)
    act.setChecked(code == current_lang)   # начальное состояние
    act.setData(code)                       # произвольные данные для обработчика
    lang_group.addAction(act)

lang_group.triggered.connect(on_lang_changed)
```

При клике на один пункт Qt **автоматически** снимает галочку с остальных в группе.

### Сигнал triggered у QActionGroup

`QActionGroup.triggered` передаёт **весь `QAction`**, а не просто `checked`:

```python
def on_lang_changed(action: QAction) -> None:
    code = action.data()          # достаём "RU" / "DE" / "FR" ...
    app_settings.target_lang = code
    app_settings.save()
```

`action.setData(value)` / `action.data()` — хранит любой Python-объект внутри действия. Удобно чтобы не создавать отдельные лямбды для каждого пункта.

---

## 3. Настройки применяются «на ходу»

После выбора нового голоса TTS мы меняем атрибут объекта:

```python
def on_voice_changed(action) -> None:
    app_settings.tts_voice = action.data()
    tts.voice = action.data()       # ← меняем сразу
    app_settings.save()
```

`tts.voice` — обычный атрибут Python-объекта. `pipeline_task()` читает его в момент вызова `tts.synthesize()`, а не в момент создания задачи. Поэтому изменение применяется к следующему синтезу.

Аналогично с языком: `app_settings.target_lang` читается внутри `pipeline_task` каждый раз:
```python
def pipeline_task() -> None:
    translation = translator.translate(text, target_lang=app_settings.target_lang)
    # ↑ читает текущее значение, не то что было при нажатии хоткея
```

Потокобезопасность: worker только **читает** `tts.voice` и `app_settings.target_lang`. Главный поток только **пишет**. В Python GIL защищает простые операции чтения/записи атрибутов.

---

## 4. QTimer.singleShot — одноразовый таймер

```python
from PyQt6.QtCore import QTimer

# Через 1.5 секунды после запуска показать уведомление
QTimer.singleShot(1500, lambda: tray.showMessage(
    "LingvoOS готов",
    "Скопируй текст → Ctrl+Shift+Q → перевод",
    QSystemTrayIcon.MessageIcon.Information,
    3000,   # показывать 3 секунды
))
```

`singleShot` — **статический метод**, не нужно создавать объект `QTimer`. Запускает колбэк **один раз** через N мс, в главном потоке Qt.

Сравнение:
| | `QTimer.singleShot` | `QTimer` (обычный) |
|---|---|---|
| Срабатывает | 1 раз | Многократно пока не вызовешь `stop()` |
| Нужен объект | Нет | Да |
| Использование | Задержка, инициализация | Анимации, периодические задачи |

### tray.showMessage — balloon-уведомление

```python
tray.showMessage(
    title,                               # заголовок
    message,                             # текст
    QSystemTrayIcon.MessageIcon.Information,   # иконка: Information/Warning/Critical
    duration_ms,                         # как долго показывать (в мс)
)
```

На Windows отображается как toast-уведомление в правом нижнем углу.

---

## 5. autouse=True — фикстура без явного аргумента

Все тесты в `test_app_settings.py` должны работать с временной папкой, не с реальным `%APPDATA%`. Без `autouse` нужно добавлять `patch_settings_path` аргументом в каждую тест-функцию:

```python
# Без autouse — надо прописывать везде
def test_something(patch_settings_path):
    ...
def test_other(patch_settings_path):
    ...
```

С `autouse=True` фикстура применяется ко всем тестам файла **автоматически**:

```python
@pytest.fixture(autouse=True)
def patch_settings_path(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings_module, "_settings_path",
                        lambda: tmp_path / "settings.json")
```

Теперь ни один тест в файле не тронет реальный `%APPDATA%`. Никакого явного аргумента не нужно.

---

## Чек-лист понимания DAY 6

- [ ] Зачем `dataclasses.asdict()` и почему не `obj.__dict__`?
- [ ] Что делает `QActionGroup.setExclusive(True)`?
- [ ] Как `action.data()` помогает избежать множества лямбд?
- [ ] Почему изменение `tts.voice` применяется к следующему синтезу, не к текущему?
- [ ] Чем `QTimer.singleShot` отличается от обычного `QTimer`?
- [ ] Зачем `autouse=True` в pytest fixture?
