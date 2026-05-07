# DAY 3 — Audio, IPA, asyncio.run: разбор того, что мы создали

> Сегодня LingvoOS научился произносить слова и показывать транскрипцию. Три новые темы: **как скрыть async за sync-интерфейсом**, **кэш на диске**, **graceful degradation**.

---

## 1. asyncio.run() — один звонок в async-мир

### Ситуация

`edge-tts` SDK написан как `async`-код: его функции возвращают корутины, которые надо `await`-ить. Наш `TTS.synthesize()` — синхронный. Как вызвать async из sync?

Ответ: **`asyncio.run(coro)`**.

```python
# Внутри TTS.synthesize():
asyncio.run(_synthesize_async(text, self.voice, cache_path))
```

Что происходит под капотом:
1. `asyncio.run()` создаёт **новый event loop** (если его нет в текущем потоке).
2. Запускает корутину `_synthesize_async(...)` до завершения.
3. Закрывает event loop.
4. Возвращает результат.

Всё это синхронно с точки зрения вызывающего кода. Вызов блокирует поток, пока аудио не скачано — но мы уже в worker-потоке `ThreadPoolExecutor`, так что главный поток (Qt UI) не зависает.

### Когда asyncio.run() — правильный выбор

| Сценарий | Что использовать |
|---|---|
| Редкий одиночный async-вызов в sync-коде | `asyncio.run()` ✅ |
| Много async-вызовов в sync-коде | `asyncio.get_event_loop().run_until_complete()` или рефакторинг в async |
| Код уже в async-функции | просто `await` ✅ |
| Нужно держать loop открытым (streaming) | `asyncio.get_event_loop()` + ручное управление |

Нельзя вызывать `asyncio.run()` **изнутри уже работающего event loop** — это вызовет ошибку `RuntimeError: This event loop is already running`. В нашем случае TTS работает в worker-потоке пула, который не имеет event loop — безопасно.

### Скрываем async за sync-интерфейсом

```python
class TTS:
    def synthesize(self, text: str) -> Optional[Path]:   # ← снаружи: чистый sync
        ...
        asyncio.run(_synthesize_async(text, self.voice, cache_path))   # ← скрытый async
        ...

    async def _synthesize_async(self, text, voice, path) -> None:      # ← приватное async-ядро
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(str(path))
```

Пользователи класса (`main.py`, тесты) не знают, что внутри async. Это **инкапсуляция**: деталь реализации скрыта за чистым интерфейсом.

---

## 2. Кэш на диске: хэш как имя файла

### Проблема с именованием кэша

Нам нужно хранить MP3 для каждого уникального текста. Как назвать файл?

**Плохо:** `resources/audio_cache/Hello_how_are_you.mp3`
- Пробелы в имени файла — проблема на некоторых системах.
- Разные тексты могут дать одинаковое начало.
- Слишком длинный путь для больших текстов.
- Не учитывает разные голоса.

**Хорошо:** `resources/audio_cache/eec8a0072adddf43.mp3`

Имя файла — первые 16 символов SHA-256 хэша от `f"{voice}|{text}"`.

```python
def _text_to_cache_path(text: str, voice: str) -> Path:
    key = f"{voice}|{text}"
    file_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return settings.audio_cache_dir / f"{file_hash}.mp3"
```

Свойства такого кэша:
- **Детерминированный:** одинаковый вход → всегда одинаковый хэш → один файл.
- **Уникальный:** разный текст или голос → разный хэш (вероятность коллизии ≈ 1 к 10^19).
- **Безопасный:** в имени файла только hex-символы `[0-9a-f]`, никаких пробелов и спецсимволов.
- **Компактный:** 16 символов всегда, независимо от длины исходного текста.

### Зачем 16 символов а не весь хэш (64 символа)?

При нашей нагрузке (тысячи слов) 16 hex-символов (64 бита) дают вероятность коллизии <0.0001%. Избыточная длина имён файлов создаёт визуальный шум без пользы. Для критических данных (пароли, криптография) нужен полный хэш — для кэша файлов достаточно 16.

---

## 3. Graceful degradation — деградируй с достоинством

`espeak-ng` — системная зависимость. Она может отсутствовать:
- На CI/CD (нет GUI-пакетов)
- На другом компьютере без установки
- Если путь к DLL изменился

Плохое поведение: `ImportError` или `RuntimeError` при старте приложения.  
Хорошее поведение: работаем без IPA, логируем предупреждение.

```python
# В phonetics.py:
_ESPEAK_AVAILABLE: bool = _setup_espeak_library()

if not _ESPEAK_AVAILABLE:
    logger.warning("espeak-ng недоступен — IPA отключена")

class Phonetics:
    def transcribe(self, text: str, ...) -> str:
        if not _ESPEAK_AVAILABLE:
            return ""   # ← тихо вернули пустую строку
        ...
```

В `main.py` мы уже обрабатываем пустую IPA:
```python
ipa = phonetics.transcribe(text)   # может вернуть "" — это ок
popup.show_translation(text, translated, ipa)   # IPA-поле просто не показывается
```

В UI:
```python
if ipa:
    self._label_ipa.setVisible(True)
    self._label_ipa.setText(ipa)
else:
    self._label_ipa.setVisible(False)   # ← скрыто, не занимает место
```

Это паттерн **feature flags через наличие зависимости**: функция либо работает (есть espeak), либо тихо отключена (нет espeak). Пользователь видит чуть меньше — но приложение не падает.

---

## 4. Поиск DLL на Windows: автообнаружение

На Linux/Mac phonemizer находит espeak-ng через системный PATH. На Windows установщик кладёт DLL в `C:\Program Files\eSpeak NG\`, но не добавляет её в PATH автоматически (только исполняемый бинарник).

Мы решили это через явный вызов `EspeakBackend.set_library(path)`:

```python
_WINDOWS_ESPEAK_PATHS = [
    r"C:\Program Files\eSpeak NG\libespeak-ng.dll",
    r"C:\Program Files (x86)\eSpeak NG\libespeak-ng.dll",
]

if sys.platform == "win32":
    for dll_path in _WINDOWS_ESPEAK_PATHS:
        if Path(dll_path).exists():
            EspeakBackend.set_library(dll_path)
            break
```

**Почему список путей, а не один?**
- 64-битные Windows: `Program Files`
- 32-битные или старые установщики: `Program Files (x86)`
- Берём первый найденный — `break` после успеха

Альтернатива: добавить `ESPEAK_LIBRARY` в `.env`. Пока не нужно — пути стандартные.

---

## 5. Pipeline: цепочка обработки

DAY 3 добавил IPA и TTS в существующую цепочку. Посмотрим на неё целиком:

```
[pynput поток]       [главный Qt поток]         [worker поток]
     │
     │ Ctrl+Shift+Q
     │
     ├─ pyperclip.paste() = "hello"
     │
     ├─ capture_bridge.emit("hello")
                          │
                          ├─ on_captured("hello")
                          │     ├─ popup: "hello / [переводим…]"
                          │     └─ executor.submit(pipeline_task)
                          │                              │
                          │                  translator.translate("hello")
                          │                              │ ~200ms DeepL
                          │                  phonetics.transcribe("hello")
                          │                              │ ~50ms espeak
                          │                  tts.synthesize("hello")
                          │                              │ ~1-2s edge-tts
                          │                              │
                          │         pipeline_bridge.result_ready.emit(result)
                          │
                          ├─ on_result(result)
                          │     ├─ popup: "hello / Привет / /hɛˈloʊ/"
                          │     └─ popup: [кнопка ▶ Играть]
                          │
                    [нажали Играть]
                          │
                    executor.submit(play_task)
                                         │
                                    tts.play(audio_path)  ~2-3s pygame
                                         │
                              tts_bridge.play_done.emit()
                          │
                          └─ popup: кнопка активна снова
```

**Ключевые моменты:**
- UI реагирует мгновенно (popup появляется сразу).
- Все тяжёлые операции (DeepL, espeak, edge-tts) в worker-потоке.
- Каждый этап получает результат через `pyqtSignal`.

---

## 6. Почему phonemize импортируется внутри функции

```python
def transcribe(self, text: str, ...) -> str:
    if not _ESPEAK_AVAILABLE:
        return ""
    try:
        from phonemizer import phonemize   # ← импорт внутри функции
        ...
```

Это **отложенный импорт**. Если бы мы писали `from phonemizer import phonemize` на уровне модуля, то при отсутствии espeak-ng модуль мог бы ругаться при инициализации. Импорт внутри функции:
1. Выполняется только когда функция реально вызвана (не при импорте модуля).
2. Если espeak недоступен — до этой строки мы вообще не доходим (return "" раньше).

**Следствие для тестов:** `patch("src.core.phonetics.phonemize")` не работает — в namespace модуля нет атрибута `phonemize`. Нужно патчить `"phonemizer.phonemize"` — там, где имя реально живёт.

---

## 7. QPushButton и состояния

```python
self._btn_play = QPushButton("▶  Играть")
self._btn_play.setVisible(False)          # скрыта пока аудио не готово
self._btn_play.clicked.connect(self._on_play_clicked)

def _on_play_clicked(self) -> None:
    self._btn_play.setEnabled(False)      # блокируем на время воспроизведения
    self._btn_play.setText("▶  …")
    self._play_callback()
```

Кнопка живёт в трёх состояниях:
1. **Скрыта** — IPA/TTS ещё считается.
2. **Активна** — аудио готово, можно нажать.
3. **Заблокирована** — воспроизведение идёт, повторное нажатие невозможно.

`setEnabled(False)` делает кнопку серой и не реагирующей на клики. После завершения воспроизведения `tts_bridge.play_done` → `popup.enable_play_button()` возвращает состояние 2.

---

## Чек-лист понимания DAY 3

- [ ] Что делает `asyncio.run()` и когда его нельзя использовать?
- [ ] Почему хэш удобнее человекочитаемого имени для кэша?
- [ ] Что значит «graceful degradation» на примере phonetics?
- [ ] Почему мы патчим `"phonemizer.phonemize"`, а не `"src.core.phonetics.phonemize"`?
- [ ] Какие три состояния есть у кнопки «▶ Играть»?
- [ ] Почему `asyncio.run()` в worker-потоке безопасен, а в Qt event loop — нет?
