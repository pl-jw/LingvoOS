# DAY 4 — UI polish, системный трей, генерационный счётчик

> Сегодня LingvoOS приобрёл нормальный вид: тёмная тема, скруглённые углы, позиция возле курсора, анимация загрузки. Плюс системный трей и защита от «гонки результатов» при быстрых нажатиях.

---

## 1. Скруглённые углы без рамки — WA_TranslucentBackground + paintEvent

### Проблема

Обычный `QWidget` с `FramelessWindowHint` даёт прямоугольное окно с белым фоном. Мы хотим тёмное с округлёнными углами. Как?

### Решение

Два атрибута вместе:

```python
self.setWindowFlags(
    Qt.WindowType.FramelessWindowHint   # убирает системную рамку
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool                # не попадает в taskbar
)
self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
# ↑ делает фон окна полностью прозрачным
```

Теперь окно прозрачное. Рисуем свой фон в `paintEvent`:

```python
def paintEvent(self, event) -> None:
    painter = QPainter(self)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)   # сглаживание
    painter.setBrush(QBrush(QColor("#1E1E2E")))
    painter.setPen(Qt.PenStyle.NoPen)                         # без контура
    painter.drawRoundedRect(self.rect(), 12, 12)              # 12px скругление
```

`self.rect()` — прямоугольник всего виджета. `drawRoundedRect` рисует прямоугольник со скруглёнными углами. Всё что за границей скруглений — прозрачно (благодаря `WA_TranslucentBackground`).

Дочерние виджеты (`QLabel`, `QPushButton`) по умолчанию прозрачны и «видят» этот нарисованный фон через себя.

---

## 2. Позиционирование возле курсора

### Задача

Popup должен появляться рядом с курсором, но не выходить за границы экрана.

### Решение

```python
def _position_near_cursor(self) -> None:
    cursor = QCursor.pos()                                        # глобальные координаты
    screen = QApplication.screenAt(cursor) or QApplication.primaryScreen()
    geo = screen.availableGeometry()                              # рабочая область экрана

    self.adjustSize()
    w, h = self.width(), self.height()

    x = cursor.x() + 16       # чуть правее курсора
    y = cursor.y() - h - 8    # чуть выше курсора

    # Прижимаем к границам экрана
    x = max(geo.left(), min(x, geo.right()  - w))
    y = max(geo.top(),  min(y, geo.bottom() - h))

    self.move(x, y)
```

**Почему `QApplication.screenAt(pos)`?**  
При нескольких мониторах `QCursor.pos()` возвращает глобальные координаты. Без `screenAt` мы не знаем, на каком мониторе находится курсор — и можем вычислить границы неправильного экрана. `screenAt` находит нужный монитор по точке.

**`availableGeometry()` vs `geometry()`:**  
`availableGeometry()` — рабочая область без панели задач.  
`geometry()` — весь экран. Popup мог бы уйти под taskbar.

---

## 3. Анимация загрузки — QTimer

### Идея

Пока DeepL переводит (200-500ms), показываем анимацию вместо статичного «[переводим…]».

```python
_LOADING_FRAMES = ["переводим", "переводим·", "переводим··", "переводим···"]

self._loading_timer = QTimer(self)
self._loading_timer.setInterval(350)          # каждые 350ms
self._loading_timer.timeout.connect(self._tick_loading)

def _tick_loading(self) -> None:
    self._loading_step = (self._loading_step + 1) % len(_LOADING_FRAMES)
    self._label_translated.setText(_LOADING_FRAMES[self._loading_step])
```

**Запускаем при нажатии хоткея:**
```python
def start_loading(self, original: str) -> None:
    self._label_translated.setText(_LOADING_FRAMES[0])
    self._loading_step = 0
    self._loading_timer.start()
    self.show()
```

**Останавливаем когда перевод готов:**
```python
def show_translation(self, original, translated, ipa="") -> None:
    self._loading_timer.stop()
    self._label_translated.setText(translated)
    ...
```

`QTimer` живёт в главном Qt-потоке. `timeout` — сигнал, который срабатывает каждые N ms. Безопасно обновляем UI из него напрямую.

---

## 4. Генерационный счётчик — защита от гонки результатов

### Проблема

Пользователь нажал `Ctrl+Shift+Q` дважды за 200ms:
1. Запрос 1: «hello» → pipeline запущен в worker-потоке
2. Запрос 2: «world» → новый pipeline запущен

Теперь два worker'а работают параллельно. Если запрос 1 завершится после запроса 2, popup покажет «Привет» (перевод "hello") поверх «Мир» (перевод "world") — пользователь видит устаревший результат.

### Решение — счётчик поколений

```python
_current_gen: list[int] = [0]   # используем list для мутации в замыкании

def on_captured(text: str) -> None:
    _current_gen[0] += 1         # новый запрос — новое поколение
    gen = _current_gen[0]        # запоминаем своё поколение

    popup.start_loading(text)

    def pipeline_task() -> None:
        translation = translator.translate(text, target_lang="RU")
        ...
        # Перед emit проверяем: мы ещё актуальны?
        if gen == _current_gen[0]:
            pipeline_bridge.result_ready.emit(PipelineResult(...))
        # Иначе молча отбрасываем результат

    executor.submit(pipeline_task)
```

**Почему `list[int]` а не просто `int`?**

В Python функция-замыкание может **читать** переменные из внешней области видимости, но не может их **перезаписывать** без `nonlocal`. У вложенной функции (`pipeline_task`) нет `nonlocal` для переменных из другой вложенной функции (`on_captured`). Решение: хранить значение в **изменяемом объекте** (`list`). Мы меняем элемент списка (`_current_gen[0] = 2`), а не саму переменную-ссылку — это разрешено.

```python
# ❌ Не работает: нельзя перезаписать переменную из другой вложенной функции
_gen = 0
def on_captured():
    _gen += 1   # UnboundLocalError

# ✅ Работает: мутируем содержимое объекта
_gen = [0]
def on_captured():
    _gen[0] += 1   # ok
```

---

## 5. Системный трей — QSystemTrayIcon

```python
tray = QSystemTrayIcon(icon, app)
tray.setToolTip("LingvoOS")

menu = QMenu()
title = menu.addAction("LingvoOS")
title.setEnabled(False)      # недоступный пункт как заголовок
menu.addSeparator()
menu.addAction("Выход").triggered.connect(app.quit)

tray.setContextMenu(menu)
tray.show()
```

**Программная иконка** — чтобы не хранить `.ico`-файл:

```python
def _create_tray_icon() -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor(0, 0, 0, 0))        # прозрачный фон

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#89B4FA"))     # синий круг
    painter.setPen(QColor(0, 0, 0, 0))
    painter.drawEllipse(1, 1, 30, 30)
    painter.setPen(QColor("#1E1E2E"))
    painter.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "L")
    painter.end()

    return QIcon(pixmap)
```

---

## 6. isVisible() vs isHidden() в тестах

```python
# В тесте — родительский popup НЕ показан (мы не вызвали popup.show())
popup.show_play_button()

assert popup._btn_play.isVisible()   # ❌ False — родитель скрыт, дочерний "невидим" транзитивно
assert not popup._btn_play.isHidden() # ✅ True — isHidden() проверяет только флаг самого виджета
```

`isVisible()` — «виден ли виджет пользователю» (учитывает всю цепочку родителей).  
`isHidden()` — «был ли виджет явно скрыт через `setVisible(False)` или `hide()`».

Правило: в тестах без открытого окна используй `not isHidden()` для проверки, что виджет «не скрыт», а `isVisible()` — только когда нужно проверить реальную видимость вместе с родителями.

---

## Чек-лист понимания DAY 4

- [ ] Что даёт `WA_TranslucentBackground` и зачем нужен `paintEvent` вместе с ним?
- [ ] Почему `QApplication.screenAt(pos)` важен при нескольких мониторах?
- [ ] Чем `QTimer.timeout` отличается от обычного Python `threading.Timer`?
- [ ] Почему `_current_gen: list[int]` а не просто `int`?
- [ ] В чём разница `isVisible()` и `isHidden()` в Qt?
- [ ] Как создать иконку трея без внешнего файла?
