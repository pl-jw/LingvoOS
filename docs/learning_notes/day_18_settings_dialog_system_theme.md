# DAY 18 — Settings dialog + system theme + selection filters

## Что мы построили

Три связанных фичи:
1. `SettingsDialog` — диалог с тремя табами вместо разросшегося меню трея (Захват / Внешний вид / Запуск), live-apply без OK/Cancel
2. `system_theme.py` — чтение Windows light/dark и accent color через реестр, авто-тема popup
3. `SelectionCaptureService` — фильтры: минимальная длина выделения и cooldown между срабатываниями

---

## 1. Реестр Windows через `winreg` — формат ABGR

Цвет акцента Windows хранится в реестре как одно 32-битное число в формате **ABGR** (не RGB, не ARGB).

```
0xAABBGGRR
  ││││
  ││││── R (младший байт)
  │││─── G
  ││──── B
  │───── A (прозрачность, нас не интересует)
```

Парсинг:
```python
import winreg

key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM")
value, _ = winreg.QueryValueEx(key, "AccentColor")   # (int, type_code)

n = int(value)
r = n & 0xFF           # маска младшего байта
g = (n >> 8)  & 0xFF   # сдвиг на 8 бит + маска
b = (n >> 16) & 0xFF   # сдвиг на 16 бит + маска
color = f"#{r:02X}{g:02X}{b:02X}"
```

**Почему `QueryValueEx` возвращает tuple:** `winreg.QueryValueEx(key, name)` возвращает `(value, type)`. Тип нам не нужен, поэтому пишем `value, _ = ...`. Подчёркивание — соглашение Python «это значение мне не нужно».

**Аналогия с ABGR:** Это как читать слово задом наперёд. Microsoft исторически использовал little-endian порядок байт — младший байт идёт первым. Поэтому R стоит в конце hex-числа, но читается первым.

---

## 2. Lazy import для Windows-only кода

`winreg` существует только на Windows. Если поставить `import winreg` в начале файла — на Linux (и в CI) модуль упадёт при импорте.

**Решение: ленивый импорт внутри функции:**

```python
def read_system_theme_mode() -> str:
    try:
        import winreg          # импортируем только здесь
    except Exception:
        return "dark"          # Linux / ошибка → fallback
    ...
```

**Почему это работает:** Python кэширует все импорты в `sys.modules`. Первый вызов `import winreg` — реальный импорт. Следующие вызовы — мгновенная проверка кэша. Накладных расходов нет.

---

## 3. Тестирование Windows-only кода через `sys.modules`

Как тестировать `read_system_theme_mode()` на любой платформе, если `winreg` нет на Linux?

**Подменяем модуль в `sys.modules` через monkeypatch + перезагружаем тестируемый модуль:**

```python
def test_read_system_theme_dark(monkeypatch) -> None:
    fake_winreg = MagicMock()
    fake_key    = MagicMock()
    fake_winreg.OpenKey.return_value.__enter__ = lambda s: fake_key
    fake_winreg.OpenKey.return_value.__exit__  = lambda *a: None
    fake_winreg.QueryValueEx.return_value      = (0, 1)   # AppsUseLightTheme = 0 → dark

    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)

    import importlib
    import src.core.system_theme as mod
    importlib.reload(mod)              # перезагружаем — теперь lazy import найдёт наш fake

    assert mod.read_system_theme_mode() == "dark"
```

**Два ключевых приёма:**
- `monkeypatch.setitem(sys.modules, "winreg", fake)` — вставляет поддельный модуль в кэш импортов. Когда код делает `import winreg`, Python находит `fake` в кэше и не лезет на диск.
- `importlib.reload(mod)` — перезагружает `system_theme`, чтобы он заново исполнил `import winreg` и получил наш fake. Без reload модуль уже имеет старую ссылку.

---

## 4. Сюрприз: `monkeypatch.setattr("capture.time.sleep", ...)` патчит ГЛОБАЛЬНО

При тестировании cooldown в `SelectionCaptureService` возникла тонкая ошибка:

```python
# ОЖИДАЛИ: патчим sleep только в capture.py
monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)
```

**Проблема:** `src.core.capture.time` — это НЕ копия модуля `time`, это тот же самый объект `time` из `sys.modules`. Патчируя `capture.time.sleep`, мы патчим `time.sleep` ВЕЗДЕ в процессе.

В тесте `test_selection_fires_after_cooldown` это вызвало баг: мы хотели проверить что второй вызов в течение cooldown-периода блокируется. Но `time.monotonic()` продолжает возвращать реальное время, а `time.sleep(0.02)` стал no-op — первый и второй вызовы происходили почти одновременно, оба в пределах cooldown окна.

**Правильное решение — не патчить sleep, двигать состояние руками:**

```python
def test_selection_fires_after_cooldown(sel_capture, monkeypatch):
    # Имитируем "давно не было захвата" — напрямую сдвигаем timestamp
    sel_capture._last_capture_ts = time.monotonic() - 10.0   # 10 секунд назад
    ...
```

**Урок:** Если тест проверяет временны́е условия через `time.monotonic()`, не трогай `time.sleep`. Управляй состоянием (`_last_capture_ts`) напрямую — это точнее и не имеет побочных эффектов.

---

## 5. `time.monotonic()` для cooldown — почему не `time.sleep`

Cooldown в `SelectionCaptureService` проверяет: «прошло ли достаточно времени с последнего перевода?»

```python
def _read_selection(self) -> None:
    ...
    now = time.monotonic()
    if (now - self._last_capture_ts) * 1000 < self.cooldown_ms:
        return   # слишком рано
    self._last_capture_ts = now
    self._callback(text)
```

**`time.monotonic()` vs `time.time()`:**
- `time.time()` — «настенные часы». Может прыгнуть назад при синхронизации NTP или переводе часов.
- `time.monotonic()` — «секундомер». Никогда не идёт назад, только вперёд. Идеален для интервалов.

**Почему не `time.sleep(cooldown_ms / 1000)`:** `sleep` блокирует поток. `SelectionCaptureService` работает в фоновом потоке pynput — блокировка заморозила бы обработку событий мыши на весь период cooldown. С `monotonic()` поток свободен: событие пришло → проверили → пропустили. Ноль блокировки.

---

## 6. QTabWidget — диалог с табами

```python
tabs = QTabWidget()
tabs.addTab(self._build_capture_tab(),    "Захват")
tabs.addTab(self._build_appearance_tab(), "Внешний вид")
tabs.addTab(self._build_startup_tab(),    "Запуск")

root = QVBoxLayout(self)
root.addWidget(tabs)
```

**Что такое `QTabWidget`:** Контейнер, который показывает несколько «страниц» (виджетов), переключаемых кликом по закладке. `addTab(widget, label)` добавляет страницу.

**`QFormLayout`** — двухколоночный layout «Лейбл: Виджет». Удобен для форм:
```python
form = QFormLayout(group)
form.addRow("Мин. длина:", self._min_len_spin)   # лейбл + виджет в одну строку
form.addRow(self._some_checkbox)                  # виджет без лейбла — занимает всю ширину
```

**`QButtonGroup`** делает группу `QRadioButton` взаимоисключающей:
```python
group = QButtonGroup(parent_widget)
for hk_id, label in HOTKEYS:
    rb = QRadioButton(label)
    group.addButton(rb)   # теперь выбрать можно только один
```

---

## 7. Live-apply паттерн — без OK/Cancel

Каждый виджет в `SettingsDialog` применяет изменение немедленно при срабатывании:

```python
def _on_min_len_changed(self, value: int) -> None:
    self._settings.selection_min_len = value   # 1. меняем настройку
    self._settings.save()                       # 2. сохраняем на диск
    self._sel_capture.min_len = value           # 3. применяем сайд-эффект
```

**Почему не OK/Cancel:** Пользователь видит результат сразу — не надо угадывать, «что изменится после нажатия ОК». Для системных настроек (тема, хоткей) мгновенное применение удобнее.

**Паттерн «одно открытое окно»** через список-контейнер:
```python
_sw: list = []   # 0 или 1 элемент — ссылка на открытый диалог

def open_settings() -> None:
    if _sw:
        _sw[0].raise_()       # уже открыт — поднимаем наверх
        _sw[0].activateWindow()
        return
    dlg = SettingsDialog(...)
    dlg.finished.connect(lambda _: _sw.clear())
    _sw.append(dlg)
    dlg.show()
```

Список вместо `Optional[SettingsDialog]` позволяет хранить ссылку, не делая переменную «переназначаемой» в замыкании (Python не позволяет просто `_sw = None; _sw = dlg` внутри closure без `nonlocal`).

---

## 8. Python closure — имена ищутся при вызове, не при определении

`open_settings()` определяется раньше, чем `sel_capture` и `_start_capture`:

```python
def main():
    # ... строки 227-243: определяем open_settings ...
    def open_settings():
        dlg = SettingsDialog(sel_capture=sel_capture, ...)   # ← sel_capture ещё не определён!

    tray_menu.addAction("Настройки…").triggered.connect(open_settings)

    # ... строки 512-525: только здесь появляются _start_capture и sel_capture ...
    def _start_capture(hotkey): ...
    sel_capture = SelectionCaptureService(...)

    return app.exec()   # ← только после этого пользователь может кликнуть "Настройки…"
```

**Это работает корректно.** Python не вычисляет имена в замыкании при объявлении функции — он ищет их в enclosing scope при каждом вызове. К тому моменту, когда пользователь кликает «Настройки…», `app.exec()` уже запущен, а значит, весь код до него (включая присвоение `sel_capture`) уже выполнен.

**Аналогия:** Ты пишешь в рецепте «добавь молоко». Рецепт не знает, есть ли молоко в холодильнике прямо сейчас — он узнает это только когда ты начнёшь готовить. Closure — это рецепт, который читается в момент приготовления.

---

## 9. `QTimer(app)` — parent для авто-уничтожения

```python
poll_timer = QTimer(app)            # parent = QApplication
poll_timer.timeout.connect(_poll_system_appearance)
poll_timer.start(5000)              # каждые 5 секунд
```

**Почему `QTimer(app)` а не `QTimer()`:** В Qt каждый объект с `parent` уничтожается вместе с родителем. `QTimer(app)` — таймер принадлежит `QApplication`. Когда приложение завершается (`aboutToQuit`), Qt сам останавливает и удаляет таймер. Нет нужды вызывать `poll_timer.stop()` в `on_quit()`.

Без parent: таймер — «сирота», Qt не знает, кто его должен удалить. Может вызвать срабатывание после `app.exec()` вернул управление.

---

## 10. «Patch where used» — где патчить в тестах

В `settings_dialog.py` импортируется `set_autostart`:
```python
from src.core.autostart import set_autostart, is_autostart_enabled
```

Чтобы замокать `set_autostart` в тесте, нужно патчить не оригинал, а **имя в том модуле, где оно используется**:

```python
# НЕПРАВИЛЬНО — патчим оригинал, но диалог уже имеет свою ссылку
monkeypatch.setattr("src.core.autostart.set_autostart", mock)

# ПРАВИЛЬНО — патчим имя в namespace диалога
monkeypatch.setattr("src.ui.settings_dialog.set_autostart", mock)
```

**Почему:** `from src.core.autostart import set_autostart` создаёт **локальную привязку имени** `set_autostart` в `settings_dialog`. Это уже не ссылка на `autostart.set_autostart` — это отдельное имя, указывающее на ту же функцию. Патч оригинала не затрагивает локальную привязку.

**Правило:** патчи всегда по адресу «откуда импортировано», а не «где определено».

---

## Итог дня

| Что | Где |
|-----|-----|
| `read_system_theme_mode()`, `read_accent_color()` | `src/core/system_theme.py` |
| 3 новых поля + тема `"auto"` | `src/core/app_settings.py` |
| `min_len`, `cooldown_ms`, `_grab_clipboard_text` | `src/core/capture.py` |
| `blue→accent`, `apply_appearance_settings`, `_resolve_theme_name` | `src/ui/popup.py` |
| Миграция `c["blue"]→c["accent"]` | `src/ui/history_window.py` |
| `SettingsDialog` — 3 таба, live-apply | `src/ui/settings_dialog.py` |
| Трей упрощён до «Настройки…», `QTimer(app)` 5 с | `main.py` |
| +22 новых теста | `tests/test_system_theme.py`, `test_capture.py`, `test_popup.py`, `test_settings_dialog.py`, `test_app_settings.py` |

234 теста — все зелёные.
