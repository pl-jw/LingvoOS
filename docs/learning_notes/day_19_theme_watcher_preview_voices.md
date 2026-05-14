# DAY 19 — ThemeWatcher + Live-preview + Voice matrix

## Что мы построили

Три улучшения UX настроек:
1. `ThemeWatcher` — слушатель Windows `WM_SETTINGCHANGE` через `nativeEvent()` + ctypes вместо 5-секундного polling-таймера
2. `_PreviewWidget` — живой мини-превью внешнего вида popup прямо внутри `SettingsDialog`
3. LANG_VOICES matrix — `LANG_VOICE_OPTIONS` константа + поле `lang_voice_overrides` в `AppSettings` + четвёртый таб «Голоса» с `QComboBox` на каждый язык

---

## 1. WM_SETTINGCHANGE — Windows рассказывает об изменении настроек

Windows рассылает сообщение `WM_SETTINGCHANGE` (код `0x001A`) всем top-level окнам при изменении системных настроек: теме, DPI, локали, цвете акцента. Параметр `lParam` — указатель на C wide-string с именем изменённого раздела.

Нас интересует только `"ImmersiveColorSet"` — это имя, которое Windows посылает при смене dark/light/accent в «Параметрах → Персонализация → Цвета».

```
WM_SETTINGCHANGE (0x001A)
  wParam: зарезервировано, не используем
  lParam: указатель на wchar_t[]  ← строка вида "ImmersiveColorSet"
```

**Почему не polling:** Polling раз в 5 секунд означает задержку до 5 секунд перед реакцией. Событийный подход — реакция немедленная. К тому же `QTimer` работал даже когда ничего не менялось, зря тратя ресурсы.

---

## 2. `QWidget.nativeEvent()` — перехват WinAPI-сообщений

Qt позволяет любому `QWidget` перехватывать нативные сообщения ОС, переопределив метод `nativeEvent`:

```python
def nativeEvent(self, event_type: bytes, message) -> tuple[bool, int]:
    if event_type == b"windows_generic_MSG":
        # message — sip.voidptr на структуру MSG
        ...
    return super().nativeEvent(event_type, message)
```

**`event_type`** — байтовая строка, специфичная для платформы:
- Windows: `b"windows_generic_MSG"`
- X11/Linux: `b"xcb_generic_event_t"`
- macOS: `b"NSEvent"`

Проверка `if event_type == b"windows_generic_MSG"` делает код безопасным на других платформах — ветка просто никогда не выполнится.

**`message`** — объект типа `sip.voidptr`. Это PyQt6-обёртка над сырым указателем (адресом в памяти). Чтобы передать его в ctypes, нужно преобразовать в целое число: `int(message)`.

**Важно: вернуть `super().nativeEvent(...)`**. Метод возвращает `(bool, int)` — `(handled, result)`. Если вернуть `(True, 0)`, Qt посчитает сообщение обработанным и не будет его дальше обрабатывать. Поэтому всегда делегируем родителю — мы хотим только наблюдать, не перехватывать.

---

## 3. ctypes.Structure — читаем Win32 MSG из сырой памяти

`message` — это указатель на структуру `MSG` из WinAPI. Чтобы прочитать её из Python, объявляем аналогичную ctypes-структуру:

```python
import ctypes

class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd",    ctypes.c_void_p),   # дескриптор окна-получателя
        ("message", ctypes.c_uint),     # код сообщения (WM_SETTINGCHANGE = 0x001A)
        ("wParam",  ctypes.c_size_t),   # первый параметр (не используем)
        ("lParam",  ctypes.c_size_t),   # второй параметр — указатель на строку
        ("time",    ctypes.c_ulong),    # время отправки (мс)
        ("pt",      _POINT),            # курсор мыши в момент отправки
    ]
```

Чтение структуры из указателя:
```python
msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
```

**Разбор по шагам:**
1. `int(message)` — получаем сырой адрес из `sip.voidptr`
2. `ctypes.cast(addr, ctypes.POINTER(_MSG))` — говорим ctypes «интерпретируй этот адрес как указатель на `_MSG`»
3. `.contents` — разыменовываем указатель, получаем объект `_MSG`

После этого `msg.message`, `msg.lParam` и т.д. работают как обычные поля Python-объекта.

**Чтение `lParam` как строки:**
```python
if msg.lParam:
    txt = ctypes.cast(msg.lParam, ctypes.c_wchar_p).value or ""
```

`ctypes.c_wchar_p` — Python-тип для C wide-string (`wchar_t*`). `.value` возвращает строку Python. Проверка `if msg.lParam` защищает от нулевого указателя (`NULL`).

**Почему `c_size_t` для wParam/lParam:** `c_size_t` — беззнаковое целое размером с указатель (32 бит на x86, 64 бит на x64). Это точное соответствие WinAPI-типам `WPARAM` и `LPARAM`, которые определяются через `UINT_PTR`. Можно использовать и `ctypes.wintypes.WPARAM` — результат эквивалентен.

---

## 4. `QTimer.singleShot(0, fn)` — ленивая инициализация

Проблема: `winId()` в `__init__` крашился с access violation при создании виджета в тестах (без запущенного event loop платформенная интеграция Qt не полностью инициализирована).

Решение — отложить вызов до первого тика event loop:

```python
class ThemeWatcher(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool)
        QTimer.singleShot(0, self._ensure_hwnd)   # ← откладываем

    def _ensure_hwnd(self) -> None:
        try:
            self.winId()   # создаём HWND — теперь безопасно
        except Exception:
            pass
```

**`QTimer.singleShot(0, fn)`** — «пустой» таймер с задержкой 0 мс. Срабатывает не немедленно, а на первом тике event loop (`app.exec()`). До этого момента callback не вызывается.

**Почему это работает в тестах:** В тестах `app.exec()` не запускается — event loop не крутится. Поэтому `_ensure_hwnd` никогда не вызывается. `ThemeWatcher()` создаётся без краша, и `nativeEvent()` можно вызвать напрямую в тесте.

**Почему работает в production:** После `app.exec()` на первом же тике таймер срабатывает, `winId()` вызывается в полностью инициализированном окружении, HWND создаётся. Теперь Windows будет доставлять `WM_SETTINGCHANGE` нашему виджету.

**`Qt.WindowType.Tool`** — флаг, который делает виджет «сервисным окном» без кнопки на панели задач. Без него при создании ThemeWatcher пользователь видел бы лишнюю запись в таскбаре.

---

## 5. Тестирование `nativeEvent()` напрямую

`nativeEvent()` — обычный метод Python. Можно вызвать напрямую, передав адрес ctypes-структуры:

```python
def _call_native(watcher, message=WM_SETTINGCHANGE, text="ImmersiveColorSet"):
    fired = []
    watcher.theme_changed.connect(lambda: fired.append(1))

    buf = ctypes.create_unicode_buffer(text) if text else None  # C wide-string
    msg = _MSG()
    msg.message = message
    msg.lParam  = ctypes.addressof(buf) if buf else 0           # адрес строки

    watcher.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    return fired
```

**`ctypes.create_unicode_buffer(text)`** — создаёт C wide-string в памяти Python. Переменная `buf` обязана оставаться живой до конца вызова `nativeEvent` — иначе буфер может быть собран GC и указатель станет dangling.

**`ctypes.addressof(obj)`** — возвращает целочисленный адрес ctypes-объекта. Именно это и ожидает `nativeEvent` как `message`.

---

## 6. `dataclasses.field(default_factory=...)` — изменяемые дефолты

В Python нельзя написать:
```python
@dataclass
class AppSettings:
    lang_voice_overrides: dict = {}   # TypeError!
```

Это вызовет `ValueError: mutable default <class 'dict'> for field lang_voice_overrides is not allowed`. Проблема в том, что `{}` — один объект для всех экземпляров. Все экземпляры `AppSettings()` делили бы один и тот же словарь.

**Правильно:**
```python
from dataclasses import dataclass, field

@dataclass
class AppSettings:
    lang_voice_overrides: dict = field(default_factory=dict)
```

`default_factory=dict` означает: при создании каждого нового экземпляра вызвать `dict()` и получить свежий пустой словарь.

**Аналогия:** Это как иметь рецепт «замесить тесто» вместо «взять вот этот кусок теста». Каждый раз получаешь новый кусок, а не делишь один с соседом.

---

## 7. Backward-compatible добавление полей в dataclass

Когда пользователь уже запустил приложение, у него на диске `settings.json` без нового поля `lang_voice_overrides`. При следующем запуске `AppSettings.load()` читает JSON и должен справиться с отсутствующим ключом.

В `app_settings.py` используется такая логика загрузки:
```python
@classmethod
def load(cls) -> "AppSettings":
    try:
        with open(SETTINGS_PATH) as f:
            data = json.load(f)
        obj = cls()                                  # дефолтный экземпляр
        for f in dc_fields(obj):
            if f.name in data and type(data[f.name]) is f.type:
                setattr(obj, f.name, data[f.name])   # только если тип совпадает
        return obj
    except Exception:
        return cls()
```

Для `lang_voice_overrides: dict`:
- Старый JSON не содержит это поле → `f.name in data` → False → пропускаем → остаётся дефолт `{}`
- Новый JSON содержит `{"lang_voice_overrides": {"RU": "ru-RU-SvetlanaNeural"}}` → `type({"RU": "..."}) is dict` → True → устанавливаем

**Ключевая деталь:** Проверка `type(data[f.name]) is f.type` (строгое `is`, не `isinstance`) защищает от битых JSON-данных. `bool` — подкласс `int`, но `type(True) is int` → False. Для `dict` это отлично работает: `type({}) is dict` → True.

---

## 8. `_PreviewWidget` — вложенный класс

`_PreviewWidget` определён внутри `SettingsDialog` как вложенный класс. В Python это совершенно обычная конструкция:

```python
class SettingsDialog(QDialog):

    class _PreviewWidget(QFrame):
        _SAMPLE_ORIG  = "Hello, world!"
        _SAMPLE_TRANS = "Привет, мир!"
        _SAMPLE_IPA   = "[hɛˌloʊ wɝːld]"

        def refresh(self, app_settings) -> None:
            from src.ui.popup import _THEMES, _resolve_theme_name
            ...
```

**Зачем вложенный:** `_PreviewWidget` существует только в контексте `SettingsDialog`. Подчёркивание в начале имени (`_`) — сигнал «это внутренняя деталь». Вложение явно показывает принадлежность.

**Доступ снаружи:** `SettingsDialog._PreviewWidget` — работает. В тестах это используется: `from src.ui.settings_dialog import SettingsDialog` + `isinstance(dialog._preview, SettingsDialog._PreviewWidget)`.

**Метод `refresh(app_settings)`** обновляет стили лейблов без пересоздания виджета:
```python
def refresh(self, app_settings) -> None:
    from src.ui.popup import _THEMES, _resolve_theme_name
    from src.core.system_theme import read_accent_color

    resolved = _resolve_theme_name(app_settings.theme)   # "dark" | "light"
    colors   = dict(_THEMES.get(resolved, _THEMES["dark"]))

    if app_settings.use_system_accent:
        colors["accent"] = read_accent_color()

    bg_val = colors["bg"]
    bg_hex = bg_val.name() if isinstance(bg_val, QColor) else bg_val
    ...
```

**`isinstance(bg_val, QColor)`** — важная проверка. В `_THEMES`, поле `"bg"` хранится как `QColor` объект (создан из `QColor("#1e1e2e")`), а остальные цвета (`"text"`, `"accent"` и т.д.) — как hex-строки `"#...".` При построении CSS нужна строка — для `QColor` вызываем `.name()` (возвращает `"#rrggbb"`), для строки используем напрямую.

---

## 9. `QComboBox` — `userData` и `currentData()`

В табе «Голоса» каждый `QComboBox` хранит не только отображаемое имя голоса, но и его ID:

```python
combo = QComboBox()
for voice_id, voice_label in LANG_VOICE_OPTIONS["RU"]:
    combo.addItem(voice_label, userData=voice_id)
    # voice_label: "Dmitry (муж.)"   — видит пользователь
    # voice_id:    "ru-RU-DmitryNeural"  — нужен коду
```

Получение выбранного ID:
```python
def _on_voice_changed(self, combo: QComboBox, lang_code: str) -> None:
    voice_id = combo.currentData()   # ← берём userData, не currentText()
    self._settings.lang_voice_overrides[lang_code] = voice_id
    self._settings.save()
```

**`currentData()`** — возвращает `userData` для текущего элемента. Не `currentText()` (это отображаемое имя) и не `currentIndex()` (это номер). В нашем случае `userData` — строка с ID голоса, которая нужна `edge-tts`.

**Восстановление выбранного элемента при открытии диалога:**
```python
current = settings.lang_voice_overrides.get(code) or LANG_VOICES.get(code, "")
for i in range(combo.count()):
    if combo.itemData(i) == current:
        combo.setCurrentIndex(i)
        break
```

`combo.itemData(i)` — возвращает `userData` элемента с индексом `i`. Перебираем все элементы и ищем совпадение с сохранённым ID.

---

## 10. Fallback-цепочка для voice resolution

В пайплайне перевода голос выбирается с явным fallback:

```python
# Было:
tgt_voice = LANG_VOICES.get(tgt_lang)

# Стало:
tgt_voice = app_settings.lang_voice_overrides.get(tgt_lang) or LANG_VOICES.get(tgt_lang)
```

**`a or b`** в Python: если `a` — falsy (None, "", {}, 0), берётся `b`. Это стандартный Python-идиом для «значение с fallback». Здесь `lang_voice_overrides.get(tgt_lang)` вернёт `None` если ключа нет, или `""` если пользователь сбросил — в обоих случаях срабатывает fallback на `LANG_VOICES`.

---

## Итог дня

| Что | Где |
|-----|-----|
| `ThemeWatcher(QWidget)` — `nativeEvent` + ctypes, ленивый `winId()` | `src/core/theme_watcher.py` |
| Удалён poll-таймер; `ThemeWatcher` подключён к popup | `main.py` |
| `LANG_VOICE_OPTIONS`, `lang_voice_overrides: dict` | `src/core/app_settings.py` |
| `_PreviewWidget`, таб «Голоса», `refresh()` в `_open_fonts` | `src/ui/settings_dialog.py` |
| 5 тестов ThemeWatcher | `tests/test_theme_watcher.py` |
| +7 тестов preview + voices | `tests/test_settings_dialog.py` |
| +3 теста lang_voice_overrides | `tests/test_app_settings.py` |

249 тестов — все зелёные.
