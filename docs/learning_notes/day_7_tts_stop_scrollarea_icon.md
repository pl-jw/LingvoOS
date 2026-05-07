# DAY 7 (часть 1) — TTS: стоп, потоки, иконка, QScrollArea

> Сегодня мы выяснили, почему аудио не останавливалось при выходе и закрытии popup, и починили это через флаг + сигнал. Дополнительно: упаковка иконки в `.ico` и `QScrollArea` для прокрутки длинных переводов.

---

## 1. Почему TTS не останавливался — анализ

### Проблема: `while get_busy()` блокировал поток навсегда

```python
def play(self, audio_path: Path) -> None:
    pygame.mixer.music.load(str(audio_path))
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():   # ← бесконечный цикл
        pygame.time.wait(50)
```

Этот код работает в фоновом потоке `executor`. Когда пользователь закрывает приложение:

1. `app.quit()` вызывается в главном потоке
2. Qt завершает event loop
3. `on_quit()` вызывается — но executor ждёт пока потоки завершатся
4. Фоновый поток застрял в `while get_busy()` — он не знает что надо остановиться
5. **Процесс зависает навсегда**

То же самое при нажатии `×` — `hide()` скрывал окно, но поток с аудио продолжал крутиться.

### Решение: флаг-прерыватель

```python
class TTS:
    def __init__(self, voice: str = DEFAULT_VOICE) -> None:
        self.voice = voice
        self._stopped = False   # ← флаг «нужно остановить»

    def stop(self) -> None:
        """Потокобезопасная остановка. Вызывается из любого потока."""
        self._stopped = True
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()   # ← останавливает pygame
        except Exception:
            pass

    def play(self, audio_path: Path) -> bool:
        self._stopped = False   # ← сброс флага при начале воспроизведения
        try:
            pygame.mixer.music.load(str(audio_path))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy() and not self._stopped:  # ← проверка флага
                pygame.time.wait(50)
        except Exception as e:
            logger.error(f"TTS.play error: {e}")
            return False
        return not self._stopped   # True = доиграло, False = прервано
```

### Почему `_stopped` — это безопасно без Lock?

В Python операция чтения/записи простого атрибута (`self._stopped = True`) — **атомарная** на уровне GIL (Global Interpreter Lock). GIL не даёт двум потокам одновременно выполнять байткод.

Для простого булевого флага (один пишет, один читает) этого достаточно. `threading.Lock` нужен только когда несколько потоков могут **одновременно писать** или когда нужна транзакционность нескольких операций.

---

## 2. Сигнал `closed` на popup — событийная модель

### Проблема: `hide()` не уведомлял main.py

Раньше:
```python
self._btn_close.clicked.connect(self.hide)   # ← просто скрывает окно
```

`main.py` не знал что окно закрылось. Некому было вызвать `tts.stop()`.

### Решение: pyqtSignal как «объявление о событии»

```python
class TranslationPopup(QWidget):
    closed = pyqtSignal()   # ← объявление сигнала

    def _on_close_clicked(self) -> None:
        self.closed.emit()   # ← уведомляем подписчиков
        self.hide()          # ← только потом скрываем
```

В `main.py`:
```python
self._btn_close.clicked.connect(self._on_close_clicked)   # было: .connect(self.hide)

# В main.py:
popup.closed.connect(tts.stop)   # ← подписываемся
```

### Порядок: emit() ПЕРЕД hide()

Важно: сначала `closed.emit()`, потом `hide()`. Если наоборот — `hide()` может перерисовать экран до того как TTS остановился, что теоретически вызовет артефакты.

На практике Qt сигналы в одном потоке вызываются **синхронно** (не через очередь). Значит `tts.stop()` выполнится прямо в обработчике `_on_close_clicked`, ещё до `hide()`.

### Где объявлять pyqtSignal?

```python
class MyWidget(QWidget):
    my_signal = pyqtSignal(str)   # ← атрибут КЛАССА, не экземпляра
```

**Важно:** `pyqtSignal` должен быть **атрибутом класса**, объявленным на уровне `class`, а не в `__init__`. PyQt5/6 использует метаклассы для регистрации сигналов — это происходит при создании класса, не экземпляра.

```python
# НЕПРАВИЛЬНО:
def __init__(self):
    self.my_signal = pyqtSignal(str)   # ← AttributeError или не работает

# ПРАВИЛЬНО:
class MyWidget(QWidget):
    my_signal = pyqtSignal(str)        # ← работает
```

---

## 3. Остановка при новом хоткее

```python
def on_captured(text: str) -> None:
    _current_gen[0] += 1
    tts.stop()   # ← новый запрос — прерываем предыдущую озвучку
    ...
```

Это маленькая деталь с большим UX-эффектом: если пользователь выделил другое слово и нажал хоткей, старое аудио сразу останавливается. Иначе два аудио играли бы одновременно.

---

## 4. QScrollArea — прокрутка для длинных переводов

### Проблема

Без `QScrollArea` popup растягивался вертикально при длинных переводах — мог уйти за пределы экрана.

### Как работает QScrollArea

```
QScrollArea (контейнер с полосами прокрутки)
└── viewport (прозрачное «стекло»)
    └── QLabel (содержимое, может быть больше viewport)
```

```python
self._label_translated = QLabel("—")
self._label_translated.setWordWrap(True)
self._label_translated.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

self._scroll_area = QScrollArea()
self._scroll_area.setWidget(self._label_translated)       # ← вложить виджет
self._scroll_area.setWidgetResizable(True)                # ← виджет растягивается по ширине
self._scroll_area.setMaximumHeight(250)                   # ← максимальная высота видимой области
self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)     # ← без рамки
```

### setWidgetResizable(True) — обязательно для QLabel с wordwrap

Без этого `QLabel` получает фиксированную ширину при создании и не переносит слова по ширине `QScrollArea`. С `True` — лейбл автоматически подстраивается по ширине контейнера.

### Прозрачный фон viewport

```python
self._scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
self._scroll_area.viewport().setStyleSheet("background: transparent;")
```

`viewport()` — отдельный виджет внутри `QScrollArea`. Без явной прозрачности он рисует белый фон поверх нашего `paintEvent`.

### Сброс прокрутки при новом переводе

```python
def show_translation(self, ...) -> None:
    ...
    self._scroll_area.verticalScrollBar().setValue(0)   # ← в начало
```

Если пользователь прокрутил старый перевод вниз, при новом переводе скролл сбрасывается наверх.

---

## 5. Иконка `.ico` — формат изнутри

### Почему нельзя просто сохранить PNG как .ico

`.ico` — контейнерный формат, в одном файле хранится **несколько размеров** одного изображения. Windows сам выбирает нужный размер (16px в трее, 32px на рабочем столе, 256px в Проводнике).

### Структура ICO файла

```
[ICONDIR]         6 байт
  idReserved: 0   (2 байта)
  idType: 1       (2 байта, 1 = иконка)
  idCount: 6      (2 байта, количество изображений)

[ICONDIRENTRY × 6]   каждая по 16 байт
  bWidth, bHeight     (1 байт каждый, 0 = 256px)
  bColorCount: 0      (не палитра)
  bReserved: 0
  wPlanes: 1
  wBitCount: 32
  dwBytesInRes        (4 байта, размер PNG данных)
  dwImageOffset       (4 байта, смещение PNG от начала файла)

[PNG данные × 6]
  (бинарные PNG для каждого размера)
```

```python
import struct

# Заголовок ICONDIR
header = struct.pack("<HHH", 0, 1, len(sizes))  # < = little-endian, H = uint16

# Запись ICONDIRENTRY
entry = struct.pack(
    "<BBBBHHII",
    w if w < 256 else 0,   # bWidth (0 = 256)
    h if h < 256 else 0,   # bHeight
    0,                      # bColorCount
    0,                      # bReserved
    1,                      # wPlanes
    32,                     # wBitCount
    len(png_data),          # dwBytesInRes
    offset,                 # dwImageOffset
)
```

`struct.pack` — упаковка Python-чисел в бинарный формат. `<` — little-endian (младший байт первый, стандарт для Windows), `H` — uint16 (2 байта), `B` — uint8 (1 байт), `I` — uint32 (4 байта).

---

## Чек-лист понимания DAY 7 (часть 1)

- [ ] Почему `while get_busy()` без флага зависает при выходе?
- [ ] Почему `_stopped = True` потокобезопасно без Lock?
- [ ] Где должен быть объявлен `pyqtSignal` — в классе или в `__init__`?
- [ ] Зачем `closed.emit()` ПЕРЕД `hide()`, а не после?
- [ ] Что делает `setWidgetResizable(True)` у QScrollArea?
- [ ] Зачем отдельно стилизовать `viewport()`, если уже стилизован `QScrollArea`?
- [ ] Что означает `0` в ширине/высоте записи ICONDIRENTRY?
