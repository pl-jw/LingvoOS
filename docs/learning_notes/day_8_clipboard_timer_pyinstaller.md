# DAY 8 — Буфер обмена, QTimer-ребёнок, PyInstaller

> Сегодня добавили кнопку «Копировать», столкнулись с крашем таймера в тестах и собрали первый `.exe`. Три темы: **QApplication.clipboard()**, **владение объектами в Qt**, **PyInstaller изнутри**.

---

## 1. QApplication.clipboard() — буфер обмена за одну строку

```python
from PyQt6.QtWidgets import QApplication

QApplication.clipboard().setText("Hello, world")   # записать
text = QApplication.clipboard().text()              # прочитать
```

`clipboard()` — статический метод, возвращает глобальный объект `QClipboard`. Он один на всё приложение, как и `QApplication` сам по себе.

### Почему это работает везде

`QClipboard` — это не просто переменная. Qt связывает его с системным буфером обмена через WinAPI (`SetClipboardData` / `GetClipboardData` под капотом). Запись через Qt немедленно видна в других приложениях.

### Ограничение: только в главном потоке

`QApplication.clipboard()` нельзя вызывать из фонового потока — Qt напомнит об этом предупреждением или крашем. Наш `_on_copy_clicked` вызывается из обработчика клика — это всегда главный поток, поэтому всё безопасно.

---

## 2. Владение объектами в Qt — почему QTimer(self) важен

### Проблема с QTimer.singleShot

Первая версия кнопки копирования:

```python
def _on_copy_clicked(self) -> None:
    QApplication.clipboard().setText(self._translated_text)
    self._btn_copy.setText("✓ Скопировано")
    self._btn_copy.setEnabled(False)
    QTimer.singleShot(1500, self._reset_copy_button)   # ← проблема
```

`QTimer.singleShot` — статический метод, создаёт **анонимный** `QTimer` без родителя. Таймер живёт в куче Qt и запустится через 1500 мс.

В тестах:
```
pytest fixture: popup создан → тест кликает → singleShot(1500, ...) → тест завершён
→ fixture вызывает popup.deleteLater() → C++ объект удалён
→ через 1500 мс таймер срабатывает → вызывает self._reset_copy_button
→ self — уже удалённый C++ объект → краш 0x8001010d
```

### Решение: QTimer как ребёнок виджета

```python
# В __init__:
self._copy_reset_timer = QTimer(self)        # ← self = родитель
self._copy_reset_timer.setSingleShot(True)
self._copy_reset_timer.setInterval(1500)
self._copy_reset_timer.timeout.connect(self._reset_copy_button)

# В _on_copy_clicked:
self._copy_reset_timer.start()               # ← запускаем таймер
```

Когда `popup` удаляется, Qt рекурсивно удаляет всех детей — в том числе `_copy_reset_timer`. Таймер отменяется до того как успевает сработать.

### Дерево объектов в Qt

Qt поддерживает иерархию объектов через параметр `parent`:

```
TranslationPopup (QWidget)
├── _loading_timer (QTimer, parent=self)
├── _copy_reset_timer (QTimer, parent=self)
├── _label_original (QLabel, parent=self через layout)
├── _btn_close (QPushButton, parent=self)
└── ... остальные виджеты
```

При удалении родителя Qt **автоматически удаляет** всех потомков. Это называется «ownership» — родитель владеет детьми.

### setSingleShot vs singleShot — сравнение

| | `QTimer.singleShot(ms, cb)` | `QTimer(parent)` + `setSingleShot(True)` |
|---|---|---|
| Родитель | нет (анонимный) | есть (передаётся в конструктор) |
| Отменяемый | нет | да (`stop()`) |
| Перезапускаемый | нет | да (`start()` сбрасывает) |
| Безопасен при удалении виджета | нет | да |
| Удобство | одна строка | нужен `__init__` |

**Правило:** если таймер связан с виджетом — всегда создавай его с `parent=self`.

---

## 3. Состояния кнопки копирования

Кнопка проходит через несколько состояний в течение жизни popup:

```
start_loading()         → скрыта, _translated_text = ""
show_translation(t)     → видима, текст «⎘ Копировать», enabled
_on_copy_clicked()      → текст «✓ Скопировано», disabled, таймер запущен
_reset_copy_button()    → текст «⎘ Копировать», enabled  (через 1.5 с)
start_loading()         → скрыта снова (новый запрос)
```

Этот паттерн — **кнопка с обратной связью** — встречается повсюду: «Отправлено!», «Сохранено!», «Скопировано!». Принцип: визуальное подтверждение действия + автовозврат к исходному состоянию.

---

## 4. Чистые функции — лучший объект для тестирования

### Было: логика внутри замыкания

```python
def on_captured(text: str) -> None:
    ...
    if len(text) > _TRANSLATE_MAX:
        cut = max(text.rfind(". ", ...), ...)
        translate_text = text[:cut+1] if cut > ... else text[:_TRANSLATE_MAX]
    else:
        translate_text = text
```

Эта логика **не тестируема** напрямую — она внутри замыкания `on_captured`, которое создаётся внутри `main()`. Чтобы её вызвать из теста, нужно запустить всё приложение.

### Стало: отдельная функция

```python
def truncate_for_translate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = max(
        text.rfind(". ", 0, limit),
        text.rfind("! ", 0, limit),
        text.rfind("? ", 0, limit),
        text.rfind("\n",  0, limit),
    )
    return text[:cut + 1] if cut > limit // 2 else text[:limit]
```

Теперь в тесте:
```python
from main import truncate_for_translate

def test_truncates_at_period_boundary():
    text = ("a" * 800) + ". " + ("b" * 1000)
    assert truncate_for_translate(text, 1500) == "a" * 800 + "."
```

**Признаки чистой функции:**
- Нет побочных эффектов (не меняет глобальное состояние)
- Детерминированная (одинаковый ввод → одинаковый вывод)
- Нет зависимостей от внешнего состояния

Чистые функции — самый простой объект для тестирования. Если логика сложная — вынеси её в чистую функцию.

### Ловушка: тест должен отражать реальное поведение

Первая версия теста была неправильной:
```python
# НЕВЕРНО: ожидали что граница на позиции 14 будет использована
sentence = "First sentence. "  # 16 символов
text = sentence + "x" * 1500
assert truncate_for_translate(text, 1500) == "First sentence."
```

Реальная логика: граница используется только если `cut > limit // 2` (= 750). Позиция 14 < 750 → жёсткий обрез по `text[:1500]`.

**Урок:** перед написанием теста разберись как работает код, а не как ты *думаешь* он работает.

---

## 5. PyInstaller — как работает сборка

### Что делает PyInstaller

```
main.py + все импорты
    ↓
PyInstaller анализирует граф зависимостей
    ↓
Собирает: Python-интерпретатор + все .py файлы + все .dll/.so
    ↓
dist/LingvoOS/
    ├── LingvoOS.exe          ← запускатор + bootloader
    ├── _internal/            ← Python runtime + все зависимости
    │   ├── python311.dll
    │   ├── PyQt6/
    │   ├── pygame/
    │   └── ... (~400 файлов)
    └── .env                  ← копируем вручную (API ключи)
```

### hiddenimports — почему они нужны

PyInstaller анализирует код **статически** (без запуска). Если импорт скрыт за условием или динамическим вызовом — PyInstaller его не видит.

```python
# Этот импорт PyInstaller НЕ видит:
async def _synthesize_async(text, voice, output_path):
    import edge_tts   # ← импорт внутри функции!
    communicate = edge_tts.Communicate(text, voice)
```

Поэтому в `.spec`:
```python
hiddenimports=[
    'edge_tts',
    'edge_tts.communicate',
    'pynput.keyboard._win32',   # ← Windows-бэкенд pynput
    'phonemizer.backend.espeak',
    ...
]
```

### `-y` флаг

```bash
pyinstaller LingvoOS.spec        # спрашивает подтверждение если dist/ не пуст
pyinstaller LingvoOS.spec -y     # перезаписывает без вопросов
```

### WinError 5 — exe заблокирован

Windows не позволяет перезаписать запущенный `.exe`. При попытке пересобрать запущенного LingvoOS:
```
PermissionError: [WinError 5] Отказано в доступе: 'dist\LingvoOS\LingvoOS.exe'
```
Решение: закрыть приложение через трей → «Выход», потом пересобирать.

---

## Чек-лист понимания DAY 8

- [ ] Почему `QTimer.singleShot` вызывает краш при удалении виджета?
- [ ] Что значит «QTimer(self)» — кто такой self в этом контексте?
- [ ] Какая разница между `setSingleShot(True) + start()` и `QTimer.singleShot(...)`?
- [ ] Что такое «чистая функция» и почему её легче тестировать?
- [ ] Почему тест с `"First sentence."` был неверным?
- [ ] Зачем `hiddenimports` в `.spec` файле?
- [ ] Почему нельзя пересобрать exe пока приложение запущено?
