# DAY 5 — История переводов, реестр Windows, замыкания в циклах

> Сегодня LingvoOS запомнил свою работу и научился запускаться сам. Три темы: **deque как кольцевой буфер**, **winreg и автозапуск**, **замыкания в циклах**.

---

## 1. deque — очередь с автовытеснением

### Зачем не list?

Хранить историю последних 10 переводов можно в `list`:
```python
history.insert(0, entry)   # O(n) — сдвигает все элементы
if len(history) > 10:
    history.pop()           # O(1)
```

С `deque(maxlen=10)` это встроено и O(1) с обоих концов:
```python
from collections import deque
history = deque(maxlen=10)
history.appendleft(entry)  # O(1), автовытесняет старый если maxlen превышен
```

Вытеснение происходит **автоматически** — нам не нужно писать `if len > max`. Python делает это сам.

### appendleft vs append

```
После appendleft("d"):   deque(["d", "c", "b", "a"])
После append("d"):       deque(["b", "c", "a", "d"])   # при вытеснении теряется "a"
```

Для истории «новое сверху» используем `appendleft` — нулевой индекс всегда свежий.

---

## 2. @dataclass(frozen=True) — неизменяемая запись

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class HistoryEntry:
    original:   str
    translated: str
```

`frozen=True` запрещает изменение полей после создания:
```python
entry = HistoryEntry("hello", "Привет")
entry.original = "world"   # FrozenInstanceError!
```

**Зачем это нужно?**
- Запись создаётся один раз и не меняется — меньше багов с общим состоянием.
- Можно класть в `set` и использовать как ключ dict (объект hashable).
- Безопасно передавать между потоками без блокировок: никто не может изменить.

---

## 3. Реестр Windows — winreg

### Ключ автозапуска

Windows читает `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run` при каждом входе пользователя. Каждое строковое значение в этом ключе — команда для запуска. Имя значения — произвольное (у нас `"LingvoOS"`).

```
Реестр:
  HKCU\...\Run
    "LingvoOS" = "C:\...\pythonw.exe" "E:\...\main.py"
    "Steam"    = "C:\...\steam.exe"
    ...
```

### Чтение

```python
import winreg

try:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY) as key:
        winreg.QueryValueEx(key, "LingvoOS")   # бросает OSError если нет
        return True
except OSError:
    return False
```

`OpenKey` как context manager — автоматически закрывает дескриптор ключа.

### Запись

```python
with winreg.OpenKey(
    winreg.HKEY_CURRENT_USER, _REG_KEY, 0, winreg.KEY_WRITE
) as key:
    winreg.SetValueEx(key, "LingvoOS", 0, winreg.REG_SZ, command)
    #                        имя        тип=строка    значение
```

### Удаление

```python
winreg.DeleteValue(key, "LingvoOS")
```

### Почему HKCU, а не HKLM?

`HKEY_LOCAL_MACHINE` — глобально для всех пользователей, требует **прав администратора**.  
`HKEY_CURRENT_USER` — только текущий пользователь, **без прав администратора**.

Для пользовательского приложения HKCU — правильный выбор.

### pythonw.exe vs python.exe

```python
python  = Path(sys.executable)           # .../venv/Scripts/python.exe
pythonw = python.parent / "pythonw.exe"  # .../venv/Scripts/pythonw.exe
exe     = pythonw if pythonw.exists() else python
```

`python.exe` — запускается с консольным окном (видна чёрная консоль при старте).  
`pythonw.exe` — запускается без консоли. Для GUI-приложений всегда лучше.

---

## 4. Замыкания в циклах — классический баг

### Проблема

```python
actions = []
for entry in history.entries:
    action = menu.addAction(entry.original)
    action.triggered.connect(
        lambda checked: popup.show_translation(entry.original, entry.translated)
    )
```

Все лямбды **замкнуты на переменную `entry`**, а не на её значение в момент создания. К моменту клика цикл уже завершён, `entry` указывает на **последний элемент** списка. Все пункты меню будут показывать один и тот же (последний) перевод.

### Решение — default argument

```python
action.triggered.connect(
    lambda checked, e=entry: popup.show_translation(e.original, e.translated)
)
```

`e=entry` — default argument вычисляется **в момент создания лямбды**, захватывая текущее значение `entry`. Теперь каждая лямбда работает со своим `e`.

### Почему это работает?

Default аргументы функций в Python вычисляются один раз при **создании функции**, не при вызове. Это тот же механизм, из-за которого `def f(x=[])` — антипаттерн. Здесь мы используем его намеренно.

```python
# Демонстрация:
funcs = [lambda i=i: i for i in range(3)]
print([f() for f in funcs])   # [0, 1, 2] ✓

funcs_broken = [lambda: i for i in range(3)]
print([f() for f in funcs_broken])   # [2, 2, 2] ✗
```

---

## 5. Мок реестра в тестах

Тесты **не должны** писать в реальный реестр — это разрушительно для CI и рискованно для разработчика.

```python
from unittest.mock import patch, MagicMock
from src.core import autostart as autostart_module

def _mock_key():
    """Context manager mock для winreg.OpenKey."""
    key = MagicMock()
    key.__enter__ = lambda s: key
    key.__exit__ = MagicMock(return_value=False)
    return key

def test_is_enabled_returns_true():
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "QueryValueEx", return_value=("cmd", 1)):
        assert is_autostart_enabled() is True
```

`patch.object(module, "attr")` — патчит атрибут в уже импортированном модуле. Надёжнее `patch("winreg.OpenKey")` когда нужно быть уверенным, что патчится именно тот `winreg`, который использует `autostart.py`.

---

## Чек-лист понимания DAY 5

- [ ] Чем `deque(maxlen=N)` лучше `list` для истории?
- [ ] Что даёт `frozen=True` в `@dataclass`?
- [ ] Почему HKCU, а не HKLM для автозапуска?
- [ ] Чем `pythonw.exe` отличается от `python.exe`?
- [ ] Почему `lambda: entry` в цикле — баг? Как исправить?
- [ ] Как `patch.object` отличается от `patch("dotted.string")`?
