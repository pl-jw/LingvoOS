# DAY 22 — PyInstaller: отладка exe, иконка трея, sys._MEIPASS

## Что мы исправили

Собранный exe не показывал иконку в системном трее Windows 11. Прошли весь путь диагностики — от «приложение не запускается» до точной причины и чистого фикса.

---

## 1. Exe «не запускается» — как диагностировать

Первая реакция: «программа не запускается». Но в реальности это могло означать:
- Приложение падает сразу (unhandled exception)
- Приложение запускается, но не показывает видимых признаков (нет окна, нет иконки в трее)
- Иконка есть, но скрыта Windows в области переполнения трея

Без консоли у `console=False` exe нет способа показать ошибку. **Первый шаг диагностики — включить консоль:**

```python
# LingvoOS.spec
exe = EXE(
    ...
    console=True,   # временно! для диагностики
    ...
)
```

После пересборки при запуске появится чёрное консольное окно. **Важно:** закрытие этого окна убивает всё приложение — не закрывать во время теста.

В консоли добавили диагностику в `main.py`:
```python
import os, sys
from PyQt6.QtWidgets import QSystemTrayIcon
print(f"Frozen: {getattr(sys, 'frozen', False)}")
print(f"System tray available: {QSystemTrayIcon.isSystemTrayAvailable()}")
...
tray.setVisible(True)
print(f"Tray shown, visible: {tray.isVisible()}")
```

Вывод показал: `System tray available: True`, `Tray shown, visible: True`. Значит, приложение работает, Qt создаёт иконку трея — но она не видна пользователю.

---

## 2. Где лежат файлы в PyInstaller 6+ (sys._MEIPASS)

Это главная причина проблемы. В PyInstaller 6+ поведение изменилось:

| | PyInstaller 5.x | PyInstaller 6.x |
|--|--|--|
| datas (файлы) | рядом с exe | в `_internal/` |
| sys._MEIPASS | `_internal/` | `_internal/` |
| путь к exe | `dist/LingvoOS/LingvoOS.exe` | `dist/LingvoOS/LingvoOS.exe` |

В нашем случае `icon.ico` попадал в `dist/LingvoOS/_internal/resources/icon.ico`, а код пытался найти его по `settings.resources_dir / "icon.ico"`, что разрешалось в `dist/LingvoOS/resources/icon.ico` — файл не существовал.

**`sys._MEIPASS`** — это атрибут, который PyInstaller добавляет к `sys` только в заморо́женном (frozen) приложении. Он указывает на папку `_internal/` где лежат все данные из секции `datas` в `.spec`.

```python
import sys

# Только в замороженном exe; в dev-режиме атрибута нет
meipass = getattr(sys, "_MEIPASS", "")

# Безопасный способ проверить frozen-режим:
if getattr(sys, "frozen", False):
    base = Path(sys._MEIPASS)
else:
    base = Path(__file__).parent
```

---

## 3. Правильный способ найти bundled-файл

```python
def _create_tray_icon() -> QIcon:
    import sys as _sys
    candidates = [
        # PyInstaller 6+: datas → _internal/ (sys._MEIPASS)
        Path(getattr(_sys, "_MEIPASS", "")) / "resources" / "icon.ico",
        settings.resources_dir / "icon.ico",  # dev mode
    ]
    for ico_path in candidates:
        if ico_path.exists():
            icon = QIcon(str(ico_path))
            if not icon.isNull():
                return icon
    # fallback: рисуем программно
    ...
```

**Почему список кандидатов, а не `if frozen/else`:**
- В dev-режиме `getattr(sys, "_MEIPASS", "")` вернёт `""`, `Path("") / "resources" / "icon.ico"` = `resources/icon.ico` — этот файл скорее всего не существует как абсолютный путь, итерация просто перейдёт к следующему кандидату.
- В frozen-режиме `_MEIPASS` существует, первый кандидат найдёт файл.
- Если файл по какой-то причине не найден — fallback с QPainter не даст краш.

**`icon.isNull()`** — QIcon может создаться без ошибки даже с несуществующим файлом. `isNull()` проверяет, что иконка реально загружена.

---

## 4. Добавить файл в spec (datas)

```python
# LingvoOS.spec
a = Analysis(
    ...
    datas=[
        ('.env', '.'),                          # → _internal/.env
        ('resources/icon.ico', 'resources'),    # → _internal/resources/icon.ico
    ],
    ...
)
```

Формат `datas`: `(источник, папка_назначения_в_MEIPASS)`.

- `('resources/icon.ico', 'resources')` → файл окажется в `_internal/resources/icon.ico`
- `('resources/icon.ico', '.')` → файл окажется в `_internal/icon.ico`
- `('.env', '.')` → `_internal/.env`

После пересборки проверить:
```
dist/LingvoOS/
├── LingvoOS.exe
└── _internal/
    ├── resources/
    │   └── icon.ico    ← должен быть здесь
    └── .env
```

---

## 5. QPainter-иконка vs .ico файл

Программно нарисованная иконка через `QPainter + QPixmap` работает в dev-режиме, но в exe может быть невидима в трее Windows. Причина не полностью ясна — скорее всего Windows 11 имеет требования к формату иконки трея (ICO с несколькими размерами: 16×16, 32×32, 48×48).

Файл `.ico` с правильными размерами всегда надёжнее программного рисования для системного трея.

---

## 6. Exe заблокирован при пересборке

При попытке запустить `pyinstaller LingvoOS.spec -y` пока exe запущен:
```
PermissionError: [WinError 32] The process cannot access the file because 
it is being used by another process: 'dist\\LingvoOS\\LingvoOS.exe'
```

Решение — завершить процесс перед сборкой:
```bash
tasklist | grep -i lingvo   # найти PID
taskkill /PID 12345 /F      # завершить принудительно
```

Или через Python (удобно когда Explorer держит папку):
```python
import shutil
shutil.rmtree('dist/LingvoOS', ignore_errors=True)
```

`ignore_errors=True` — если папка уже удалена или нет прав на какой-то файл, функция просто продолжит.

---

## 7. console=False vs console=True

| | `console=False` | `console=True` |
|--|--|--|
| Окно терминала | Нет | Чёрное окно при старте |
| `print()` / `logging` | Теряется | Виден в консоли |
| Закрытие консоли | — | Убивает приложение |
| Продакшн | **Да** | Нет — только для диагностики |

Для финального exe всегда `console=False`. Если нужно видеть логи в продакшне — пишите в файл через loguru:
```python
logger.add("app.log", rotation="1 MB")
```

---

## Итог дня

| Что сделали | Где |
|-------------|-----|
| Добавлен `icon.ico` в `datas` spec | `LingvoOS.spec` |
| `_create_tray_icon()` ищет через `sys._MEIPASS` | `main.py` |
| Восстановлен `console=False` | `LingvoOS.spec` |
| Пересобран exe, иконка появилась в трее | `dist/LingvoOS/` |

**Главный урок:** в PyInstaller 6+ все bundled-файлы живут в `_internal/` (`sys._MEIPASS`), а не рядом с exe. Всегда проверяй путь через `sys._MEIPASS`, не через `Path(sys.executable).parent`.
