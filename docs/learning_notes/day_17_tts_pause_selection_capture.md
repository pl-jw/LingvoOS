# DAY 17 — TTS pause/resume + auto-translate on selection

## Что мы построили

Две независимые фичи:
1. Кнопки озвучки теперь поддерживают паузу и возобновление (▶ → ⏸ → ▶)
2. Выделяешь текст с зажатым Space — он сам переводится, без Ctrl+Shift+Q

---

## 1. Почему `get_busy()` не работает для паузы

```python
# ПРОБЛЕМА: этот цикл ломается при паузе
while pygame.mixer.music.get_busy():
    pygame.time.wait(50)

# РЕШЕНИЕ: добавляем флаг _paused
while not self._stopped and (pygame.mixer.music.get_busy() or self._paused):
    pygame.time.wait(50)
```

**Почему:** `pygame.mixer.music.get_busy()` возвращает `False` когда трек на паузе — он не «играет» в смысле pygame. Если не добавить флаг, цикл выходит сразу после `pause()`, и `play()` возвращает `True` как будто всё доиграло до конца.

**Аналогия:** Светофор. «Машина едет?» — «Нет» (стоит на красный). Но машина никуда не делась — она стоит и ждёт зелёного. Нужен отдельный флаг «стоит на паузе, не уехала».

---

## 2. State machine для кнопки

```python
# Состояния: "idle" | "playing" | "paused"
def _on_src_clicked(self) -> None:
    tag = self._lang_tag(self._src_label)   # "▶ EN" → "EN"
    if self._src_state == "idle" and self._play_src_callback:
        self._src_state = "playing"
        self._btn_play_src.setText(f"⏸ {tag}")
        self._play_src_callback()
    elif self._src_state == "playing" and self._pause_src_callback:
        self._src_state = "paused"
        self._btn_play_src.setText(f"▶ {tag}")
        self._pause_src_callback()
    elif self._src_state == "paused" and self._unpause_src_callback:
        self._src_state = "playing"
        self._btn_play_src.setText(f"⏸ {tag}")
        self._unpause_src_callback()
```

**State machine** — это паттерн где объект находится в одном из конечного числа состояний, и каждое действие переводит его в следующее состояние.

Диаграмма переходов:
```
idle ──[клик]──► playing ──[клик]──► paused ──[клик]──► playing
  ◄──────────────────────────────────────────[enable()]──────
```

**Почему не просто `if enabled/disabled`:** Старый код просто отключал кнопку (`setEnabled(False)`) на время воспроизведения. Пользователь не мог ничего делать. Новый код всегда реагирует на клик — но по-разному в зависимости от состояния.

---

## 3. Три callback вместо одного

```python
# Раньше: одна функция «начать»
popup.set_src_callback(play_src)

# Теперь: три функции для трёх переходов
popup.set_src_callback(play_src)
popup.set_src_pause_callback(tts.pause)
popup.set_src_unpause_callback(tts.unpause)
```

Popup не знает про TTS — он только вызывает callback. Это разделение ответственности: popup управляет UI-состоянием, main.py связывает UI с аудио.

---

## 4. pynput.mouse.Listener — слушаем мышь глобально

```python
from pynput import mouse

listener = mouse.Listener(on_click=on_click)
listener.start()   # запускает в фоновом потоке

def on_click(x, y, button, pressed):
    # вызывается И при нажатии (pressed=True) И при отпускании (pressed=False)
    if button == mouse.Button.left and not pressed:
        print(f"Левая кнопка отпущена в ({x}, {y})")
```

**Важно:** `on_click` вызывается дважды для одного клика — при нажатии и при отпускании. Нужно проверять `pressed`.

Мы используем это: при нажатии (`pressed=True`) запоминаем начальную позицию, при отпускании (`pressed=False`) проверяем, был ли drag.

---

## 5. Определение drag по пороговому расстоянию

```python
dx = x - self._mouse_down_pos[0]
dy = y - self._mouse_down_pos[1]
if dx * dx + dy * dy < 25:   # порог: 5px (5² = 25)
    return   # не drag, просто клик
```

**Почему `dx²+dy² < 25` вместо `abs(dx)+abs(dy) < 5`:**
Евклидово расстояние (`sqrt(dx²+dy²)`) точнее, но `sqrt` медленнее. Мы сравниваем квадраты — избегаем `sqrt` без потери точности. `5² = 25` — граница 5 пикселей.

Это стандартный паттерн в UI-программировании: маленькое смещение мыши при клике — не drag.

---

## 6. Windows PRIMARY selection — её не существует

На **Linux** есть два буфера обмена:
- `CLIPBOARD` — явное Ctrl+C
- `PRIMARY` — автоматически, просто выделил текст

На **Windows** только один буфер, и он меняется только при явном Ctrl+C (или через API). Выделение текста мышью само по себе ничего не копирует.

**Решение:** Симулировать Ctrl+C программно.

```python
ctrl = KbdController()
ctrl.press(Key.ctrl)
ctrl.press(KeyCode.from_char('c'))
ctrl.release(KeyCode.from_char('c'))
ctrl.release(Key.ctrl)
```

**Почему `KeyCode.from_char('c')` а не просто `'c'`:**
`Controller.press()` ожидает объект `Key` или `KeyCode`, не строку. `KeyCode.from_char('c')` создаёт правильный объект для буквы 'c'.

---

## 7. Сохранение и восстановление буфера обмена

```python
def _read_selection(self) -> None:
    old = pyperclip.paste()          # 1. сохраняем что было
    try:
        # 2. симулируем Ctrl+C → выделение попадает в буфер
        time.sleep(0.05)
        ctrl = KbdController()
        ctrl.press(Key.ctrl)
        ctrl.press(KeyCode.from_char('c'))
        ...
        time.sleep(0.1)
        text = pyperclip.paste()     # 3. читаем выделенный текст
        if text and text != old:
            self._callback(text)
    finally:
        pyperclip.copy(old)          # 4. ВСЕГДА восстанавливаем
```

`finally` — блок, который выполняется **всегда**, даже если было исключение. Критично для восстановления буфера: если что-то пошло не так, пользователь не потеряет то, что скопировал до этого.

**`text != old`** — проверяем, что выделенный текст отличается от того, что уже было в буфере. Иначе могут быть ложные срабатывания.

---

## 8. Тестирование async-эффектов через monkeypatch

```python
def test_selection_restores_clipboard(sel_capture, monkeypatch) -> None:
    restored = []
    clipboard_values = ["оригинальный буфер", "выделенный текст"]
    call_count = [0]

    def fake_paste():
        val = clipboard_values[min(call_count[0], len(clipboard_values) - 1)]
        call_count[0] += 1
        return val

    monkeypatch.setattr("src.core.capture.pyperclip.paste", fake_paste)
    monkeypatch.setattr("src.core.capture.pyperclip.copy", restored.append)
```

**Идея:** `fake_paste` возвращает разные значения при каждом вызове — имитирует изменение буфера обмена. Первый вызов → старое содержимое. Второй вызов → новый (выделенный) текст.

`restored.append` как замена `pyperclip.copy` — каждый вызов `copy(text)` добавляет `text` в список. Проверяем что последнее записанное — это старое содержимое.

---

## 9. file-level импорты в тестах

```python
# НЕ ТАК: импорт внутри теста
def test_something():
    from unittest.mock import MagicMock   # плохо — нечитаемо, повторяется
    ...

# ТАК: file-level импорт
from unittest.mock import MagicMock
from pynput.mouse import Button as MouseButton
```

Если `MagicMock` нужен в нескольких тестах — выносим импорт на уровень модуля. Это стандарт Python — импорты вверху файла, видны всем функциям.

---

## Итог дня

| Что | Где |
|-----|-----|
| `pause()`, `unpause()`, фикс loop | `src/core/tts.py` |
| State machine idle/playing/paused | `src/ui/popup.py` |
| Wiring pause callbacks | `main.py` |
| `SelectionCaptureService` | `src/core/capture.py` |
| `selection_translate: bool = False` | `src/core/app_settings.py` |
| Тумблер в трее + start/stop | `main.py` |
| 12 новых тестов | `tests/test_tts.py`, `test_popup.py`, `test_capture.py`, `test_app_settings.py` |

212 тестов — все зелёные.
