# DAY 20 — MainWindow + _HistoryWidget + WordLookupPopup + Dictionary

## Что мы построили

Четыре взаимосвязанных вещи:
1. `MainWindow(QMainWindow)` — главное окно с тремя вкладками (История, Статистика, Словарь), открывается из меню трея
2. `_HistoryWidget` — контент истории вынесен из `HistoryWindow` в переиспользуемый виджет; добавлена панель деталей со **выделяемым** текстом + клик на слово
3. `WordLookupPopup` — маленькое окошко с переводом слова + TTS + «Сохранить в словарь»
4. `Dictionary` — модель для хранения сохранённых слов в JSON

---

## 1. `QMainWindow` vs `QDialog` vs `QWidget`

Три типа окон в Qt, каждый для своей задачи:

| Класс | Назначение | Особенности |
|-------|-----------|-------------|
| `QWidget` | Универсальный базовый виджет | Может быть окном или частью другого виджета |
| `QDialog` | Диалоговое окно | Имеет сигнал `finished(int)`, обычно модальный |
| `QMainWindow` | Главное окно приложения | Поддерживает menuBar, statusBar, toolBar, dockWidgets |

В LingvoOS:
- `TranslationPopup` — `QWidget` с флагами `FramelessWindowHint | Tool`
- `HistoryWindow`, `SettingsDialog`, `CompareDialog` — `QDialog`
- `MainWindow` — `QMainWindow` (единственный)

**Почему `HistoryWindow` должна оставаться `QDialog`:** `main.py` использует её сигнал `finished` для сохранения геометрии. Это контракт, который нельзя сломать при рефакторинге. Документируй такие ограничения прямо в коде.

---

## 2. `QTabWidget` — вкладки

Добавление вкладок:
```python
tabs = QTabWidget()
tabs.setDocumentMode(True)      # более чистый вид (без рамки вокруг контента)
self.setCentralWidget(tabs)

tabs.addTab(widget, "История")  # widget — любой QWidget
tabs.addTab(stats_w, "Статистика")
tabs.addTab(dict_w,  "Словарь")
```

Реакция на переключение:
```python
tabs.currentChanged.connect(self._on_tab_changed)

def _on_tab_changed(self, index: int) -> None:
    if index == 1:   # Статистика
        self._stats_widget.refresh(self._stats, colors)
```

**`setDocumentMode(True)`** — убирает рамку вокруг содержимого таба, делая переход от таб-бара к содержимому визуально единым. Используется в браузерах и IDE.

**Почему обновляем статистику при переключении, а не при запуске:** Статистика меняется при каждом переводе. Обновлять при переключении на таб — lazy evaluation: не делаем работу пока пользователь на неё не смотрит.

---

## 3. `QSplitter` — разделитель с перетаскиванием

```python
from PyQt6.QtWidgets import QSplitter
from PyQt6.QtCore import Qt

h_splitter = QSplitter(Qt.Orientation.Horizontal)  # или Vertical
h_splitter.addWidget(left_widget)
h_splitter.addWidget(right_widget)

# Начальное соотношение: левый виджет 2 части, правый 3
h_splitter.setStretchFactor(0, 2)  # индекс 0 = левый
h_splitter.setStretchFactor(1, 3)  # индекс 1 = правый
```

**`setStretchFactor`** задаёт только начальное соотношение. Пользователь может перетащить разделитель мышью. После перетаскивания Qt запоминает пользовательские размеры.

**`QSplitter` можно вкладывать:** горизонтальный сплиттер внутри вертикального — стандартный паттерн для IDE-подобных интерфейсов. Но не увлекайся: глубокая вложенность снижает читаемость.

---

## 4. `QTextEdit(readOnly=True)` — выделяемый текст

Обычный `QLabel` не позволяет выделять и копировать текст. `QTextEdit` с `readOnly=True` — выделяемая, но не редактируемая область:

```python
self._orig_detail = QTextEdit()
self._orig_detail.setReadOnly(True)
self._orig_detail.setPlaceholderText("Выберите запись из списка...")

# Заполнение при выборе записи из списка:
self._orig_detail.setPlainText(entry.original)
```

**`setPlainText` vs `setHtml`:** `setPlainText` — простой текст, символы `<>&` не интерпретируются. `setHtml` — позволяет форматирование, но требует HTML-безопасности (`html.escape()`).

### Определение слова под курсором

```python
from PyQt6.QtGui import QTextCursor

class _WordClickTextEdit(QTextEdit):
    word_clicked = pyqtSignal(str, 'QPoint')  # кавычки — требование PyQt6

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)   # сначала Qt позиционирует курсор
        if event.button() == Qt.MouseButton.LeftButton:
            cursor = self.textCursor()
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText().strip()
            if word:
                self.word_clicked.emit(word, event.globalPosition().toPoint())
```

**Порядок важен:** вызов `super().mousePressEvent(event)` ПЕРВЫМ позволяет Qt переместить текстовый курсор в позицию клика. Если вызвать после — `textCursor()` вернёт старую позицию.

**`QTextCursor.SelectionType.WordUnderCursor`** — выделяет слово под текущей позицией курсора. Qt считает «словом» последовательность букв/цифр без пробелов и пунктуации.

---

## 5. `pyqtSignal` с Qt-типами — кавычки обязательны

```python
# НЕПРАВИЛЬНО в PyQt6:
word_clicked = pyqtSignal(str, QPoint)    # может дать TypeError

# ПРАВИЛЬНО:
word_clicked = pyqtSignal(str, 'QPoint') # строка — forward reference
```

PyQt6 строже, чем PyQt5, в отношении типов сигналов. Qt-типы (`QPoint`, `QRect`, `QColor` и т.д.) нужно передавать как строку-ссылку, а не как сам класс. Python-типы (`str`, `int`, `bool`, `object`) — без кавычек.

Почему так работает: PyQt6 регистрирует тип при определении класса. Если тип передан как строка, PyQt6 ищет его в Qt-метасистеме по имени, что надёжнее прямой ссылки.

---

## 6. Кастомный `paintEvent` — рисуем bar chart без библиотек

Виджет `_BarChartWidget` рисует горизонтальные полоски языков через `paintEvent`:

```python
class _BarChartWidget(QWidget):

    def paintEvent(self, event) -> None:
        if not self._data:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        max_count = max(c for _, c in self._data)
        bar_area = self.width() - label_w - count_w - 16

        for i, (lang, count) in enumerate(self._data):
            y = i * row_h
            bar_w = int(bar_area * count / max_count)   # пропорционально

            painter.fillRect(QRect(label_w, y + 4, bar_w, row_h - 10),
                             QColor(self._bar_color))
            painter.drawText(...)   # метка языка
            painter.drawText(...)   # число справа

        painter.end()
```

**`QPainter(self)` в `paintEvent`** — создаём рисовальщик для текущего виджета. `painter.end()` обязателен — освобождает ресурсы и завершает отрисовку.

**`fillRect(rect, color)`** — закрашивает прямоугольник цветом. **`drawRect`** рисует только контур. Для заливки + контур: сначала `fillRect`, потом `drawRect`.

**Почему не используем matplotlib или pyqtgraph:** Это учебный проект. QPainter — базовый инструмент Qt, его знать обязательно. Внешние библиотеки добавляют зависимости и сложность деплоя.

**Обновление виджета:** `self.update()` — говорит Qt «перерисуй этот виджет». Qt вызовет `paintEvent` при следующем цикле отрисовки (не немедленно). Не вызывай `paintEvent` напрямую.

---

## 7. Event filter — закрываем popup при клике вне него

Проблема: `WordLookupPopup` должен закрываться, если пользователь кликнул куда-то вне него. Но как узнать о кликах вне?

Решение — установить фильтр событий на `QApplication` (глобальный перехватчик всех событий):

```python
class MainWindow(QMainWindow):
    def __init__(self, ...):
        ...
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        from PyQt6.QtCore import QEvent
        if (self._word_popup
                and event.type() == QEvent.Type.MouseButtonPress
                and not self._word_popup.isHidden()):
            pos = event.globalPosition().toPoint()
            if not self._word_popup.geometry().contains(pos):
                self._word_popup.close()
                self._word_popup = None
        return super().eventFilter(obj, event)  # всегда делегировать!

    def closeEvent(self, event) -> None:
        QApplication.instance().removeEventFilter(self)  # обязательно снять!
        super().closeEvent(event)
```

**`installEventFilter(obj)`** — `obj` будет получать все события всех виджетов приложения через метод `eventFilter`. Мощный инструмент, но требует аккуратности.

**`return super().eventFilter(obj, event)`** — ОБЯЗАТЕЛЬНО делегировать. Если вернуть `True`, Qt считает событие «обработанным» и не передаёт дальше. Это сломает весь интерфейс.

**`removeEventFilter`** в `closeEvent` — обязательна. Иначе после закрытия окна Qt будет пытаться вызвать `eventFilter` уже удалённого объекта → crash.

**`popup.geometry().contains(pos)`** — `geometry()` возвращает `QRect` в глобальных координатах. `contains(QPoint)` — проверяет попадание точки в прямоугольник.

---

## 8. Рефакторинг: извлечение виджета из диалога

Исходная ситуация: `HistoryWindow(QDialog)` содержит весь контент окна истории (~350 строк). Нам нужно использовать тот же контент в `MainWindow`.

Стратегия — «тонкая обёртка»:

```python
class _HistoryWidget(QWidget):     # весь контент здесь
    entry_selected = pyqtSignal(str, str)
    word_clicked   = pyqtSignal(str, 'QPoint')
    ...

class HistoryWindow(QDialog):      # только QDialog-хром
    entry_selected = pyqtSignal(str, str)

    def __init__(self, history, theme="dark", parent=None):
        super().__init__(parent)
        self._widget = _HistoryWidget(history, theme, parent=self)
        self._widget.entry_selected.connect(self.entry_selected)
        layout = QVBoxLayout(self)
        layout.addWidget(self._widget)
        ...
```

### `__getattr__` — делегирование для обратной совместимости

Старые тесты обращались к `w._list`, `w._search`, `w._delete_btn` напрямую на `HistoryWindow`. После рефакторинга эти атрибуты переехали на `_HistoryWidget`. Решение — магический метод `__getattr__`:

```python
class HistoryWindow(QDialog):
    ...
    def __getattr__(self, name: str):
        try:
            widget = object.__getattribute__(self, "_widget")
        except AttributeError:
            raise AttributeError(f"'{type(self).__name__}' has no attribute '{name}'")
        return getattr(widget, name)
```

**`__getattr__`** вызывается Python **только тогда**, когда обычный поиск атрибута провалился. То есть: сначала Python ищет атрибут в `self.__dict__`, потом в классе — если не нашёл, вызывает `__getattr__`. Это идеально для делегирования.

**`object.__getattribute__(self, "_widget")`** — используем `object.__getattribute__` вместо `self._widget`, чтобы избежать рекурсии. Если написать `self._widget` внутри `__getattr__` и `_widget` ещё не создан, это снова вызовет `__getattr__` → бесконечная рекурсия.

**Отличие от `__getattribute__`:** `__getattribute__` вызывается при **любом** обращении к атрибуту. Переопределять его гораздо опаснее — легко уйти в рекурсию.

---

## 9. `Dictionary` — дедупликация и max_size

```python
class Dictionary:
    def __init__(self, max_size: int = 500) -> None:
        self._entries: list[DictionaryEntry] = []
        self._max_size = max_size

    def add(self, entry: DictionaryEntry) -> None:
        key = (entry.word.lower(), entry.target_lang)  # ключ дедупликации
        # Удаляем старую запись с тем же ключом
        self._entries = [
            e for e in self._entries
            if (e.word.lower(), e.target_lang) != key
        ]
        self._entries.insert(0, entry)   # самое новое — первое
        if len(self._entries) > self._max_size:
            self._entries = self._entries[:self._max_size]   # обрезаем старые
```

**Почему `list`, а не `deque`:** словарь маленький (до 500 слов), нужен произвольный доступ для поиска. `deque` оптимален для добавления/удаления с концов, но доступ по индексу — `O(n)`.

**`(word.lower(), target_lang)` как ключ:** одно слово «run» может быть в RU-переводе и DE-переводе одновременно — это разные записи. Но два RU-перевода «run» — дублирование, заменяем.

**Обрезка через срез `[:max_size]`** удаляет самые старые записи (конец списка). Самые новые (начало) сохраняются.

---

## 10. `make_entry()` — фабричная функция

```python
from datetime import datetime

def make_entry(word: str, translation: str,
               source_lang: str = "", target_lang: str = "") -> DictionaryEntry:
    return DictionaryEntry(
        word=word,
        translation=translation,
        source_lang=source_lang,
        target_lang=target_lang,
        added_at=datetime.now().isoformat(timespec="seconds"),
    )
```

**`datetime.now().isoformat(timespec="seconds")`** — возвращает строку вида `"2026-05-15T14:32:00"`. Без `timespec="seconds"` получаем микросекунды: `"2026-05-15T14:32:00.123456"` — лишние символы для нашей задачи.

**Зачем фабричная функция, а не метод класса:** `DictionaryEntry` — frozen dataclass, у него не может быть методов с побочными эффектами (вызов `datetime.now()` — побочный эффект). Фабрика держит логику создания отдельно от самих данных.

---

## Итог дня

| Что построили | Где |
|--------------|-----|
| `Dictionary` + `DictionaryEntry` + `make_entry()` | `src/core/dictionary.py` |
| `main_win_x/y/w/h` в `AppSettings` | `src/core/app_settings.py` |
| `_HistoryWidget` — деталь-панель + `_WordClickTextEdit` + `word_clicked` | `src/ui/history_window.py` |
| `HistoryWindow` — тонкая QDialog-обёртка, `__getattr__`, `focus_search()` | `src/ui/history_window.py` |
| `MainWindow` — 3 вкладки, event filter, геометрия | `src/ui/main_window.py` |
| `_StatsWidget` + `_BarChartWidget` (QPainter) | `src/ui/main_window.py` |
| `_DictWidget` — список + поиск + удаление | `src/ui/main_window.py` |
| `WordLookupPopup` — async перевод + TTS + save-to-dict | `src/ui/main_window.py` |
| Dictionary load + `open_main_window()` + «Главное окно…» в меню | `main.py` |
| +14 тестов Dictionary | `tests/test_dictionary.py` |
| +9 тестов _HistoryWidget + HistoryWindow | `tests/test_history_widget.py` |
| +11 тестов MainWindow + Stats + Dict | `tests/test_main_window.py` |

**282/282 тестов — все зелёные.**
