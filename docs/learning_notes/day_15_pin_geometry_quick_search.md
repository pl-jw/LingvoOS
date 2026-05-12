# DAY 15 — Pin button, geometry restore, quick search from tray

## Что мы построили

Три независимых улучшения:
1. Кнопка «Закрепить» в popup — popup не прыгает при новом переводе
2. Попап истории запоминает своё место на экране
3. Пункт «Поиск в истории…» в меню трея — открывает окно сразу с фокусом в строке поиска

---

## 1. @property — геттер без скобок

```python
@property
def is_pinned(self) -> bool:
    return self._pinned
```

**Как читать:** `@property` превращает метод в «вычисляемое поле».
Снаружи пишешь `popup.is_pinned` — без `()`. Выглядит как поле, но работает как метод.

**Зачем:** Снаружи нельзя случайно написать `popup.is_pinned = True` — только чтение.
Внутри класса мы меняем `self._pinned` напрямую. Инкапсуляция без лишнего кода.

**Аналогия:** Как счётчик на турникете — видишь число, но крутить его снаружи нельзя.

---

## 2. QRect — геометрия окна

```python
# Сохранить
r = hw.geometry()
settings.history_win_x = r.x()
settings.history_win_y = r.y()
settings.history_win_w = r.width()
settings.history_win_h = r.height()

# Восстановить
if settings.history_win_x >= 0:
    hw.setGeometry(
        settings.history_win_x,
        settings.history_win_y,
        settings.history_win_w,
        settings.history_win_h,
    )
```

**`QWidget.geometry()`** возвращает объект `QRect` с четырьмя числами: x, y, width, height.
`x()` и `y()` — координаты левого верхнего угла окна на экране.

**Когда вызывать:** После `show()` геометрия финальная. До `show()` — может быть мусор.
Восстанавливать лучше до `show()`, иначе Qt мигнёт окном при переезде.

---

## 3. Паттерн «отрицательная сигнатура» для «не задано»

```python
# В AppSettings:
history_win_x: int = -1   # -1 означает «ещё не сохранялось»

# При восстановлении:
if settings.history_win_x >= 0:
    hw.setGeometry(...)
```

**Зачем не `None`:** Наш `AppSettings.load()` проверяет `type(v) is f.type`. Если поле `int`, а в JSON лежит `null` → тип не совпадает → значение игнорируется. `None` не пройдёт фильтр. Поэтому -1 как «пустое» значение — надёжнее.

**Альтернатива:** Отдельный `bool`-флаг `history_win_saved: bool = False`. Но это два поля вместо одного. Отрицательный sentinel проще.

---

## 4. QDialog.finished — сигнал при любом закрытии

```python
hw.finished.connect(lambda _: _on_hw_finished(hw))
```

`finished` испускается при **любом** закрытии окна: кнопка ×, `reject()`, `accept()`, Alt+F4.
Аргумент — код возврата (0 или 1), нам он не нужен → `lambda _:`.

**Почему не `closeEvent`:** `closeEvent` нужно переопределять в подклассе. `finished` подключается снаружи — не трогаем код `HistoryWindow`.

---

## 5. setFocus() — фокус клавиатуры на конкретный виджет

```python
def open_history_search():
    open_history_window()
    hw = _hw[0]
    hw._search.setFocus()
```

После `show()` активное окно получает фокус, но конкретный виджет внутри — нет.
`setFocus()` переводит курсор ввода прямо в строку поиска.

**Порядок важен:** Сначала `show()` / `raise_()` → потом `setFocus()`.
До показа окна фокус теряется.

---

## 6. Toggle-кнопка — паттерн

```python
def _on_pin_clicked(self) -> None:
    self._pinned = not self._pinned
    self._btn_pin.setText("●" if self._pinned else "○")
    self._update_pin_style(colors)
```

**Идиома `not self._pinned`** — самый чистый способ переключить bool.
Никаких `if/else` — одна строка.

Визуальная обратная связь в двух местах:
- `setText` — символ кнопки
- `setStyleSheet` — цвет (синий когда активно, серый когда нет)

Пользователь видит состояние сразу в двух измерениях.

---

## 7. Разница: «закрепить позицию» vs «держать поверх»

| Задача | Механизм |
|--------|-----------|
| Не прыгать при новом переводе | `if not self._pinned: self._position_near_cursor()` |
| Держать окно поверх всех | `setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)` |

Это **разные вещи**. Наш pin — просто пропуск вызова `_position_near_cursor()`.
`WindowStaysOnTopHint` — флаг менеджера окон ОС, окно не перекрывается другими.

---

## 8. Тесты на состояние кнопки

```python
def test_pin_button_initially_unpinned(popup):
    assert popup._btn_pin.text() == "○"
    assert popup.is_pinned is False

def test_start_loading_preserves_user_resized_when_pinned(popup):
    popup._on_pin_clicked()   # pin
    popup._user_resized = True
    popup.start_loading("hello")
    assert popup._user_resized is True   # не сброшен
```

**Паттерн тестирования toggle:** Проверяем начальное состояние → после одного клика → после второго клика. Три теста вместо одного — каждый тестирует ровно одно утверждение.

**`is False` vs `== False`:** `is` проверяет идентичность объекта. Для `bool` это надёжнее: `0 == False` но `0 is not False`.

---

## Итог дня

| Что | Где |
|-----|-----|
| Pin кнопка + `is_pinned` property | `src/ui/popup.py` |
| 4 поля геометрии | `src/core/app_settings.py` |
| Сохранение/восстановление позиции окна | `main.py` → `_on_hw_finished()` |
| `open_history_search()` + пункт меню | `main.py` |
| 5 новых тестов | `tests/test_popup.py` |

179 тестов — все зелёные.
