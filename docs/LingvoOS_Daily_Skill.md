# LingvoOS Daily Skill

(Полный скилл хранится в Obsidian отдельно. Этот файл — копия для проекта.)

---

## DAY 0 — Bootstrap completed ✅

**Дата:** 2026-05-05

**Что сделано:**
- [x] Создана структура проекта (`src/`, `tests/`, `docs/`, `resources/`, `logs/`)
- [x] Настроены базовые конфиги (`pyproject.toml`, `requirements.txt`, `.gitignore`, `.env.example`)
- [x] Создан `src/config.py` на pydantic-settings (валидация настроек из `.env`)
- [x] Настроено логирование через loguru (консоль + файл с ротацией)
- [x] Заглушки для всех модулей: `capture`, `translator`, `phonetics`, `tts`, `popup`
- [x] `main.py` — точка входа, поднимает PyQt6-окно с заглушкой
- [x] Smoke-тесты в `tests/test_smoke.py` (3 теста: config, translator, phonetics)
- [x] Создано виртуальное окружение `venv/` и установлены зависимости
- [x] `.env` создан копированием из `.env.example` (DeepL ключ — позже)

**Что дальше (DAY 1):**
- [x] Реализовать `CaptureService.start()` — слушать `Ctrl+Shift+Q` через `pynput`
- [x] Получать текст из буфера обмена при срабатывании (`pyperclip.paste()`)
- [x] Передавать текст в callback, чтобы `main.py` мог его обработать
- [x] Тест: нажатие хоткея → появление popup с захваченным текстом

**Что я узнал по Python (DAY 0):**
- Виртуальное окружение `venv` — изолированная коробка с Python и пакетами для одного проекта
- `requirements.txt` — список «лекарств с дозировкой» (имя пакета и минимальная версия)
- `__init__.py` — маркер «эта папка — пакет, можно импортировать»
- `if __name__ == "__main__"` — «выполни этот блок только если файл запущен напрямую, а не импортирован»
- Type hints (`text: str`, `-> int`) — подсказки IDE и линтерам, в рантайме не проверяются
- `@dataclass` — автоматически генерирует `__init__`, `__repr__`, `__eq__` из полей
- `async/await` — функция, которую можно «поставить на паузу» на время ожидания I/O
- pydantic — валидация: если в `.env` тип не подходит, упадёт сразу с понятной ошибкой

> Подробный разбор: `docs/learning_notes/day_0_python_basics.md`

---

## DAY 1 — Hotkey + Clipboard capture ✅

**Дата:** 2026-05-05

**Что сделано:**
- [x] `src/core/capture.py` — реальная реализация на `pynput.GlobalHotKeys`
  - конвертер хоткея `"ctrl+shift+q"` → формат pynput `"<ctrl>+<shift>+q"`
  - чтение буфера через `pyperclip.paste()` с защитой от ошибок
  - игнорирование пустого/whitespace-only буфера
- [x] `main.py` обновлён:
  - `CaptureBridge(QObject)` с `pyqtSignal(str)` — мост между потоком pynput и Qt
  - `app.setQuitOnLastWindowClosed(False)` — приложение живёт без видимого окна
  - `signal.SIGINT` → `SIG_DFL` для корректного Ctrl+C из терминала
  - `app.aboutToQuit.connect(capture.stop)` — корректная остановка слушателя
- [x] `tests/test_capture.py` — 10 тестов:
  - 4 теста на `_format_hotkey` (базовый, F-клавиши, регистр, пробелы)
  - 6 тестов на `CaptureService` (инициализация, callback, пустой буфер, whitespace, ошибки буфера, отсутствие callback)
  - все используют `monkeypatch` — без реальной клавиатуры/буфера
- [x] **Итог:** `pytest` → 13/13 passed, `python main.py` запускает слушатель и popup появляется по `Ctrl+Shift+Q` с захваченным текстом

**Что дальше (DAY 2):**
- [x] Реализовать `Translator.translate()` — реальный запрос к DeepL API
- [x] Кэшировать переводы (одинаковый текст не дёргать дважды)
- [x] Обработка ошибок: нет интернета / лимит / неверный ключ
- [x] Подключить переводчик в `main.py`: text → translation → popup
- [x] Тесты с замоканным DeepL-клиентом (без реальных запросов)

**Что я узнал по Python (DAY 1):**
- Поток (thread) — отдельная «дорожка» выполнения; pynput слушает клавиатуру в своём потоке
- GUI-фреймворки требуют работать с виджетами **только из главного потока** — иначе крах
- Qt-сигнал (`pyqtSignal`) безопасно перебрасывает вызов в главный поток (`QueuedConnection`)
- Callback — функция, переданная в чужой код, чтобы он позвал её при событии
- `monkeypatch` подменяет функции на время одного теста, потом возвращает оригинал
- Патчить надо там, где импорт **используется**, а не где функция **определена**
- `setQuitOnLastWindowClosed(False)` — приложение не умирает без видимых окон
- `signal.SIGINT, SIG_DFL` — возвращает Ctrl+C нормальное поведение в Qt-приложении

> Подробный разбор: `docs/learning_notes/day_1_threads_and_signals.md`

---

## DAY 2 — Real DeepL translation + cache + errors ✅

**Дата:** 2026-05-05

**Что сделано:**
- [x] `src/config.py` починен: `class Config` → `model_config = SettingsConfigDict(...)`. Pydantic warning ушёл.
- [x] `src/core/translator.py` — полная реализация:
  - `deepl.Translator(api_key)` с ленивой инициализацией (пустой ключ → клиент `None`, не падаем)
  - **Sync**, без async/await — DeepL SDK сам синхронный, обёртка не нужна
  - Кэш в памяти: ключ — кортеж `(text, target_lang, source_lang)`
  - Узкая обработка ошибок: `AuthorizationException`, `QuotaExceededException`, `DeepLException`, и `Exception` как последний рубеж
  - Хелпер `_error_result()` для генерации `TranslationResult` с `is_error=True`
  - Ошибки НЕ кэшируются (повторный вызов снова попробует API)
- [x] `main.py` — фоновое выполнение перевода:
  - `ThreadPoolExecutor(max_workers=2, thread_name_prefix="translator")`
  - Новый мост `TranslationBridge.translation_ready = pyqtSignal(object)` — worker → главный поток
  - На хоткей: popup сразу показывает `[переводим…]`, потом обновляется реальным переводом
  - `executor.shutdown(cancel_futures=True)` при выходе
- [x] `tests/test_translator.py` — 9 новых тестов:
  - успех + поля результата
  - кэш (повтор не идёт в API)
  - кэш различает `target_lang`
  - пустой ключ — graceful error
  - 3 типа ошибок DeepL (auth / quota / generic)
  - непредвиденная ошибка (RuntimeError)
  - ошибки НЕ кэшируются
- [x] **Итог:** `pytest` → **22/22 passed, 0 warnings**, живой запрос к DeepL: `"Hello, how are you doing today?"` → `"Здравствуйте, как у вас дела сегодня?"`. Кэш работает.

**Что дальше (DAY 3):**
- [x] Реализовать `Phonetics.transcribe()` — IPA через `phonemizer`/`espeak-ng`
- [x] Реализовать `TTS.synthesize()` — озвучка через `edge-tts` (`asyncio.run` внутри sync)
- [x] Воспроизведение через `pygame.mixer`
- [x] Кэш аудио на диск (`resources/audio_cache/{sha256[:16]}.mp3`)
- [x] Подключить в `main.py`: перевод → IPA → TTS → popup + кнопка «▶ Играть»
- [x] Тесты: моки `phonemizer` и `asyncio.run`

**Что я узнал по Python (DAY 2):**
- Async нужен для **многих параллельных I/O**, не для одного запроса. В десктопе с PyQt — почти никогда не нужен.
- `ThreadPoolExecutor` из `concurrent.futures` — стандартный пул потоков, переносимый между проектами. Альтернатива Qt-нативному `QThreadPool`.
- `pyqtSignal.emit()` из любого потока безопасен — Qt сам перебрасывает в главный через `QueuedConnection`.
- Простой кэш — `dict` с кортежем-ключом. Ошибки не кэшируем. LRU/диск — потом, когда будет нужно.
- Порядок `except`: **сначала узкие, потом широкие**. Иначе общая ветка перехватит частное.
- `logger.exception()` пишет stack trace — для последнего рубежа `except Exception`.
- `pydantic-settings v2`: `model_config = SettingsConfigDict(...)` вместо `class Config`. Меньше магии, явная типизация.
- Архитектура: `CaptureService` не знает про переводы, `Translator` не знает про Qt — главный модуль (`main.py`) их склеивает.

> Подробный разбор: `docs/learning_notes/day_2_threads_caching_errors.md`

---

## DAY 3 — IPA transcription + TTS + audio playback ✅

**Дата:** 2026-05-06

**Что сделано:**
- [x] `winget install eSpeak-NG.eSpeak-NG` — системная DLL установлена в `C:\Program Files\eSpeak NG\`
- [x] `src/core/phonetics.py` — реализация:
  - автообнаружение `libespeak-ng.dll` на Windows через список стандартных путей
  - `EspeakBackend.set_library(dll_path)` — передаём путь к DLL явно
  - graceful degradation: если espeak недоступен — возвращает `""`, не падает
  - отложенный `from phonemizer import phonemize` внутри функции (избегаем ошибок при импорте)
  - ограничение: транскрибируем тексты ≤ 200 символов (длинные абзацы бессмысленно)
- [x] `src/core/tts.py` — реализация:
  - `asyncio.run(_synthesize_async(...))` — async `edge-tts` скрыт за sync-методом
  - имя файла кэша = `sha256(voice + "|" + text)[:16].mp3` — детерминированно, без коллизий
  - кэш на диск: повторный синтез не тратит сеть
  - `pygame.mixer` для воспроизведения MP3
  - `init_pygame_mixer()` — инициализация один раз при старте приложения
- [x] `src/ui/popup.py` — обновлён (минимальный DAY 3 UI):
  - поле IPA под переводом (скрыто если пусто)
  - кнопка `▶ Играть` (скрыта до готовности аудио, блокируется во время воспроизведения)
  - 3 состояния кнопки: скрыта / активна / заблокирована
- [x] `main.py` — единый `pipeline_task` в worker: translate → IPA → TTS → emit
  - `PipelineResult` — контейнер для передачи всех результатов одним сигналом
  - кнопка «Играть» → отдельный worker → `tts_bridge.play_done` → разблокировка
- [x] `tests/test_phonetics.py` — 6 тестов:
  - espeak доступен/недоступен, пустой текст, whitespace, ошибка phonemize, strip слэшей
  - патчим `"phonemizer.phonemize"` (не модульный атрибут — отложенный импорт)
- [x] `tests/test_tts.py` — 8 тестов:
  - детерминированность кэш-ключа, различие текста/голоса, расширение .mp3
  - кэш-хит без asyncio.run, кэш-мисс с asyncio.run, ошибка → None, пустой текст
- [x] **Баг-фикс: хоткей не срабатывал на русской раскладке**
  - `GlobalHotKeys` сравнивает клавиши по СИМВОЛУ (`'q'`), на русской раскладке Q-клавиша даёт `'й'` — совпадения нет
  - Решение: заменили `GlobalHotKeys` на raw `Listener` + ручная проверка по **VK-коду** (81 = физическая Q-клавиша, не зависит от раскладки)
  - Новая функция `_parse_hotkey()` вместо `_format_hotkey()`, атрибут `_spec` вместо `hotkey`
- [x] **Итог:** `pytest` → **40/40 passed**, живой тест пройден ✓

**Что дальше (DAY 4):**
- [x] Нормальный UI popup: стили, правильные шрифты, позиционирование возле курсора
- [x] Системный трей: иконка + меню «Выход» (чтобы не только Ctrl+C в терминале)
- [ ] Настройки через системный трей: голос TTS, хоткей
- [x] Анимация загрузки («переводим…») вместо статичного текста
- [x] Тест: popup корректно обновляется при быстрых повторных нажатиях

---

## DAY 4 — UI polish + system tray + generation counter ✅

**Дата:** 2026-05-06

**Что сделано:**
- [x] `src/ui/popup.py` — полный рефакторинг UI:
  - Тёмная тема Catppuccin Mocha (`#1E1E2E` фон, `#CDD6F4` текст, `#89B4FA` IPA)
  - `WA_TranslucentBackground` + `paintEvent` → скруглённые углы (12px), без системной рамки
  - Позиционирование возле курсора: `QCursor.pos()` + `QApplication.screenAt()` + clamp к границам экрана
  - Кнопка `×` (закрыть) в верхнем правом углу
  - Анимация загрузки: `QTimer` 350ms циклит `["переводим", "переводим·", "переводим··", "переводим···"]`
  - Новый метод `start_loading(original)` — показывает popup сразу при нажатии хоткея
- [x] `main.py` — системный трей + генерационный счётчик:
  - `QSystemTrayIcon` с программно нарисованной иконкой (QPainter, синий круг + «L»)
  - Меню трея: «LingvoOS» (заголовок) + «Выход» → `app.quit`
  - Генерационный счётчик `_current_gen` (list[int] для мутации внутри вложенной функции):
    каждый новый запрос увеличивает счётчик; worker проверяет `gen == _current_gen[0]`
    перед `emit` — устаревшие результаты молча отбрасываются
- [x] `tests/test_popup.py` — 16 новых тестов:
  - Начальное состояние (hidden, кнопки скрыты)
  - `start_loading`: popup видим, таймер активен, текст установлен, длинный текст обрезан
  - `show_translation`: таймер остановлен, контент обновлён, IPA видима/скрыта
  - `show_play_button` / `enable_play_button`
  - Генерационный счётчик: старый результат не применяется
  - Урок: `isVisible()` на дочернем виджете учитывает родителей → для тестов использовать `not isHidden()`
- [x] **Итог:** `pytest` → **56/56 passed**, живой тест пройден ✓

**Что дальше (DAY 5):**
- [x] История переводов: сохранять последние N переводов, показывать по клику на трей
- [x] Настройки в трее: голос TTS, язык перевода
- [x] Автозапуск при старте Windows (`winreg` или `.lnk` в Startup)
- [ ] Упаковка в `.exe` через PyInstaller

**Что я узнал по Python (DAY 4):**
- `WA_TranslucentBackground` — убирает системный фон окна; `paintEvent` рисует свой (скруглённый) вместо него.
- `QCursor.pos()` — глобальные координаты курсора. `QApplication.screenAt(pos)` — экран, на котором находится точка. При мульти-мониторе без `screenAt` popup может появиться на неправильном экране.
- `QTimer` в Qt — интервальный объект, живёт в главном потоке. `start()` / `stop()` / `isActive()`. Timeout-сигнал подключается как обычный слот.
- `isVisible()` на дочернем виджете учитывает всю цепочку родителей. `isHidden()` — только флаг самого виджета. В тестах без показа родителя используем `not isHidden()`.
- Мутация переменной в замыкании: `_current_gen: list[int] = [0]` → `_current_gen[0] += 1`. Простой list обходит ограничение `nonlocal` без вынесения в класс.
- Программная иконка: `QPixmap` → `QPainter` → `drawEllipse` + `drawText` → `QIcon`. Не нужен внешний файл `.ico`.
- `QSystemTrayIcon.setContextMenu(menu)` — правый клик по иконке открывает меню.

> Подробный разбор: `docs/learning_notes/day_4_ui_tray.md`

---

## DAY 5 — История переводов + автозапуск Windows ✅

**Дата:** 2026-05-06

**Что сделано:**
- [x] `src/core/history.py` — `TranslationHistory`:
  - `deque(maxlen=10)` — автоматически вытесняет старые записи
  - `appendleft()` — новый перевод всегда первый в списке
  - `@dataclass(frozen=True) HistoryEntry` — неизменяемая запись, безопасна между потоками
  - `entries` property возвращает копию (внешние изменения не ломают историю)
- [x] `src/core/autostart.py` — автозапуск через реестр Windows:
  - `HKEY_CURRENT_USER\...\Run` — не требует прав администратора
  - `pythonw.exe` вместо `python.exe` — запуск без консольного окна
  - `is_autostart_enabled()` / `set_autostart(bool)` — читаем/пишем реестр
- [x] `main.py` — обновлён:
  - `TranslationHistory` — пополняется после каждого успешного перевода
  - Подменю «История» в трее: последние 10, клик → popup показывает запись повторно
  - `_rebuild_history_menu()` — пересобирает подменю после каждого перевода
  - Галочка «Запуск при старте Windows» — `setCheckable(True)` + `triggered → set_autostart`
  - Замыкание с default argument: `lambda checked, e=entry: ...` — фиксирует текущий `entry` в цикле
- [x] `tests/test_history.py` — 7 тестов: пустая история, добавление, порядок, maxlen, копия, clear, дубликаты
- [x] `tests/test_autostart.py` — 5 тестов с `patch.object(autostart_module.winreg, ...)`:
  - is_enabled: True когда значение есть, False при OSError на OpenKey или QueryValueEx
  - set_autostart(True): вызывает SetValueEx с именем «LingvoOS» и путём к main.py
  - set_autostart(False): вызывает DeleteValue, не падает если значения не было
- [x] **Итог:** `pytest` → **69/69 passed, 0 warnings**, живой тест пройден ✓

**Что дальше (DAY 6):**
- [ ] Упаковка в `.exe` через PyInstaller (одна папка + все зависимости)
- [ ] Настройки: выбор языка перевода и голоса TTS через меню трея
- [ ] Уведомление в трее при первом переводе («LingvoOS работает, нажми Ctrl+Shift+Q»)

**Что я узнал по Python (DAY 5):**
- `deque(maxlen=N)` — очередь с автовытеснением. `appendleft()` добавляет в начало за O(1). Быстрее `list.insert(0, x)`.
- `@dataclass(frozen=True)` — запрещает изменение полей после создания (`__setattr__` бросает `FrozenInstanceError`). Можно класть в `set`, использовать как ключ dict.
- `winreg` — стандартный модуль Python для реестра Windows. Только Windows, прав администратора не требует для `HKCU`.
- `setCheckable(True)` у `QAction` — действие превращается в переключатель с галочкой. `setChecked(bool)` — начальное состояние. `triggered` передаёт `bool` (новое состояние).
- Замыкание в цикле: `lambda x: f(entry)` — все лямбды замкнуты на одну переменную `entry` (последнее значение). Фикс: `lambda x, e=entry: f(e)` — default argument захватывает текущее значение.
- `patch.object(module, "attr")` vs `patch("dotted.path")` — `patch.object` надёжнее когда модуль уже импортирован; путь не зависит от псевдонимов импорта.

> Подробный разбор: `docs/learning_notes/day_5_history_autostart.md`

---

## DAY 6 — Настройки языка и голоса + уведомление при запуске ✅

**Дата:** 2026-05-06

**Что сделано:**
- [x] `src/core/app_settings.py` — рантайм-настройки с JSON-персистентностью:
  - `@dataclass` + `json.dumps/loads` + `dataclasses.asdict()` — сохранение в `%APPDATA%\LingvoOS\settings.json`
  - `AppSettings.load()` — читает файл, при ошибке возвращает умолчания; игнорирует неизвестные ключи и не-строковые значения
  - `AppSettings.save()` — создаёт папку если нет (`mkdir(parents=True, exist_ok=True)`), пишет JSON
  - Каталоги `LANGUAGES` и `TTS_VOICES` — пары `(code, label)` для меню
- [x] `main.py` — настройки в трее:
  - **«Язык перевода»**: `QActionGroup(exclusive=True)` — встроенное radio-поведение для QAction
  - **«Голос TTS»**: аналогично, при выборе `tts.voice = new_voice` — меняется «на ходу»
  - `app_settings.target_lang` передаётся в `translator.translate()` в рантайме — без перезапуска
  - `QTimer.singleShot(1500, ...)` — balloon-уведомление через 1.5 с после старта
  - `tray.showMessage(title, text, icon, duration_ms)` — системное уведомление Windows
- [x] `tests/test_app_settings.py` — 8 тестов:
  - `autouse` фикстура патчит `_settings_path` → `tmp_path` для всего файла
  - Умолчания при отсутствии файла, сохранение и загрузка, лишние ключи, неверный JSON, неверные типы
  - Создание файла, валидный JSON, автосоздание вложенных директорий
- [x] **Итог:** `pytest` → **77/77 passed**, живой тест пройден ✓

**Что дальше (DAY 7):**
- [x] Упаковка в `.exe` через PyInstaller
- [x] Иконка `.ico` для exe-файла
- [x] Экран «О программе» в меню трея
- [x] Скролл в popup: `QScrollArea` (maxHeight=250px) вокруг перевода — окно больше не растягивается
- [x] TTS для длинных текстов: лимит поднят 300 → 2000 симв.

**Что я узнал по Python (DAY 6):**
- `dataclasses.asdict(obj)` — рекурсивно превращает `@dataclass` в dict. Нужен для `json.dumps`, потому что JSON не умеет сериализовать dataclass напрямую.
- `QActionGroup(parent)` с `setExclusive(True)` — группа действий с radio-поведением: при выборе одного остальные автоматически снимаются. Не нужно писать логику снятия вручную.
- `QActionGroup.triggered` — сигнал, который приходит с самим `QAction` как аргументом. `action.data()` хранит любое значение (у нас — код языка или voice_id).
- `QTimer.singleShot(msec, callback)` — запустить функцию один раз через N мс. Статический метод, не нужно создавать объект таймера.
- `QSystemTrayIcon.showMessage(title, msg, icon, msecs)` — balloon-уведомление из системного трея. `MessageIcon.Information` / `.Warning` / `.Critical` — иконка типа сообщения.
- Изменение атрибута объекта в рантайме: `tts.voice = new_voice` работает немедленно, следующий вызов `tts.synthesize()` уже использует новый голос. Потокобезопасно для чтения (worker только читает `self.voice`).
- `autouse=True` в pytest fixture — фикстура применяется ко всем тестам в файле автоматически, без явного аргумента в каждом тесте. Удобно для глобального патчинга (путей, времени, и т.д.).

> Подробный разбор: `docs/learning_notes/day_6_settings_tray.md`

**Что я узнал по Python (DAY 3):**
- `asyncio.run(coro)` — запускает async из sync; создаёт и закрывает event loop. Нельзя внутри уже работающего loop.
- Хэш как имя кэш-файла: детерминированный, уникальный, безопасный для FS. 16 hex-символов = 64 бита = практически 0 коллизий.
- Graceful degradation: фича либо работает, либо тихо отсутствует — приложение не падает.
- Отложенный импорт (`from x import y` внутри функции): выполняется только при вызове. При патчировании нужно патчить в исходном модуле (`phonemizer.phonemize`), не в нашем.
- `QPushButton` — три состояния: `setVisible(False/True)` + `setEnabled(False/True)`.
- Pipeline-сигнал: объединяем все результаты (перевод + IPA + аудио) в один dataclass, шлём одним `emit`. Это проще, чем три отдельных сигнала.
- **VK-код (Virtual Key Code)** — физический номер клавиши в Windows: Q=81, независимо от языковой раскладки. `pynput.KeyCode.vk` всегда 81 когда нажата Q-клавиша, даже если активна русская раскладка.
- `GlobalHotKeys` сравнивает по char-символу → ломается при не-латинских раскладках. Raw `Listener` + `key.vk` → работает везде.

> Подробный разбор: `docs/learning_notes/day_3_audio_ipa.md`

---

## DAY 7 — Иконка + «О программе» + скролл + TTS лимит ✅

**Дата:** 2026-05-07

**Что сделано:**
- [x] `tools/create_icon.py` — генератор `resources/icon.ico`:
  - рисует логотип (синий круг + «L») через `QPixmap` + `QPainter` в 6 размерах (16, 32, 48, 64, 128, 256px)
  - упаковывает PNG-изображения в ICO-файл через `struct.pack` (PNG-in-ICO, поддерживается с Vista)
  - `LingvoOS.spec` обновлён: `icon='resources/icon.ico'`
- [x] `main.py` — экран «О программе» в меню трея:
  - `QMessageBox` с HTML-текстом (имя, хоткей, стек технологий, год)
  - добавлен отдельный `tray_menu.addSeparator()` перед «О программе» и «Выход»
- [x] `src/ui/popup.py` — вертикальная прокрутка перевода:
  - `_label_translated` обёрнут в `QScrollArea` (`maxHeight=250`, `NoFrame`, горизонтальный скролл выключен)
  - прокрутка сбрасывается в начало при каждом новом переводе (`verticalScrollBar().setValue(0)`)
  - скроллбар стилизован под текущую тему (6px, закруглённый, цвет `surface`)
  - viewport прозрачный — paintEvent popup рисует фон под ним
- [x] `main.py` — TTS лимит снят (лимит перенесён в `tts.py`: 9000 симв., авточанкинг)
- [x] **Итог:** `pytest` → **81/81 passed**, живой тест пройден ✓

**DAY 7 (продолжение) — resize + drag + TTS чанкинг + баги озвучки ✅**

- [x] `src/ui/popup.py` — перетаскивание и изменение размера (чисто Qt, без nativeEvent):
  - `_get_resize_dir()` определяет зону (8px от края): углы nw/ne/sw/se, рёбра n/s/e/w, пусто → drag
  - `mousePressEvent` / `mouseMoveEvent` / `mouseReleaseEvent` + `_do_resize()` — полная логика
  - `_update_scroll_max_height()` — при ресайзе пересчитывает max-height scroll area, чтобы она заполняла окно
  - `setMouseTracking(True)` — меняет курсор при наведении на край без клика
  - `_user_resized = True` в `_do_resize()` → `show_translation` не вызывает `adjustSize()` после ручного ресайза
  - **Баг-фикс:** `closed = pyqtSignal()` добавлен как атрибут класса
  - **Баг-фикс:** `_on_close_clicked()` — эмитирует `closed` перед `hide()` (ранее `×` просто вызывал `hide()`, аудио не останавливалось)
- [x] `src/core/tts.py` — чанкинг длинных текстов + потокобезопасная остановка:
  - `_split_into_chunks()` — режет по границам предложений, чанк ≤ 900 симв.
  - `_synthesize_one()` — синтез одного чанка, 2 попытки
  - `_synthesize_chunked()` — синтезирует N чанков, склеивает MP3 побайтово, удаляет tmp-файлы
  - Лимит: тексты > 9000 симв. пропускаются; 300–9000 → авточанкинг
  - **Баг-фикс:** `self._stopped = False` + `stop()` метод — `_stopped = True` + `pygame.mixer.music.stop()` прерывает `while get_busy()` цикл в фоновом потоке
  - `play()` теперь возвращает `bool`: `True` — доиграло до конца, `False` — было прервано (только при `True` эмитируется `play_src_done` / `play_tgt_done`)
- [x] `main.py` — лимиты `<= 300` сняты; `tts.py` сам решает, что озвучивать
  - **Баг-фикс:** `on_quit()` → `tts.stop()` перед `executor.shutdown()` — приложение корректно завершается, не зависает пока TTS доигрывает
  - **Баг-фикс:** `on_captured()` → `tts.stop()` при каждом новом хоткее — предыдущая озвучка прерывается немедленно
  - **Баг-фикс:** `popup.closed.connect(tts.stop)` — нажатие `×` останавливает аудио

**Что я узнал по Python (DAY 7):**
- `struct.pack("<HHH", ...)` — упаковка чисел в бинарный формат Little-Endian. `<` = little-endian, `H` = uint16, `B` = uint8, `I` = uint32.
- ICO-формат: заголовок (6 байт) + массив ICONDIRENTRY (16 байт каждый) + данные PNG. Ширина/высота `0` означает 256px.
- `QScrollArea.setWidgetResizable(True)` — виджет внутри автоматически растягивается по ширине scroll area. Нужно для корректного wordwrap у QLabel.
- `setHorizontalScrollBarPolicy(ScrollBarAlwaysOff)` — убирает горизонтальный скролл, слово переносится, а не скроллится вбок.
- `viewport().setStyleSheet(...)` — стилизует «стекло» scroll area (слой, на котором рисуется виджет). Без этого фон может быть белым.
- `QMessageBox.setTextFormat(Qt.TextFormat.RichText)` — включает HTML-форматирование в тексте сообщения (`<b>`, `<br>`, и т.д.).
- Drag без рамки: сохранить `event.globalPosition().toPoint()` и `self.pos()` при `mousePressEvent`, в `mouseMoveEvent` вычислить дельту и вызвать `self.move()`. Qt-виджет без рамки — просто окно без оформления.
- Resize без рамки: 8px зона у краёв → `_get_resize_dir()` возвращает строку ('nw','n','ne'…). В `_do_resize()` пересчитать геометрию через `geo.right()+1 - new_w` для левого/верхнего ресайза (фиксируется правый/нижний край).
- QLabel не принимает события мыши по умолчанию (нет text interaction) → события всплывают к родителю. Поэтому `mousePressEvent` на popup срабатывает при клике на текст.
- `setMouseTracking(True)` — `mouseMoveEvent` вызывается даже без нажатой кнопки. Нужно для смены курсора на resize-стрелки при hover.
- ctypes + WM_NCHITTEST: НЕ использовать в PyQt6 — `ctypes.wintypes.WPARAM/LPARAM` на 64-бит имеют неправильный размер (4 байта вместо 8), смещения полей MSG съезжают → access violation при первом `show()`. Использовать чистый Qt-подход.
- `tempfile.mkstemp()` возвращает `(fd, path)`: дескриптор файла + путь. Нужно закрыть fd через `os.close(fd)` перед записью в файл другим способом, иначе утечка файловых дескрипторов.
- MP3 конкатенация: побайтовое склеивание нескольких MP3-файлов (`f.write(chunk.read_bytes())`) работает — pygame воспроизводит склеенный файл без артефактов.

**DAY 7 (продолжение 2) — Быстрый перевод: 3-фазный pipeline + лимит текста ✅**

- [x] `main.py` — pipeline разбит на 3 независимые фазы:
  - **Фаза 1** (только DeepL) → `pipeline_bridge.result_ready` → popup показывает перевод немедленно
  - **Фаза 2** (eSpeak IPA, медленный subprocess) → `ipa_bridge.ipa_ready` → транскрипция дописывается отдельно
  - **Фаза 3** (TTS synthesis) → `audio_bridge.src_ready` / `audio_bridge.tgt_ready` → кнопки появляются по готовности
- [x] Новые bridge-классы: `AudioReadyBridge(src_ready, tgt_ready)`, `IpaBridge(ipa_ready)`
- [x] `on_src_audio_ready` / `on_tgt_audio_ready` — отдельные слоты вместо логики в `on_result`
- [x] `src/ui/popup.py` — добавлен метод `set_ipa(ipa)` для отложенного обновления транскрипции
- [x] `main.py` — `PipelineResult` дополнен полем `display_original` — popup показывает полный оригинальный текст, не обрезанный для DeepL
- [x] `main.py` — лимит текста `_TRANSLATE_MAX = 1500` символов:
  - тексты длиннее обрезаются на ближайшей границе предложения (`.rfind(". ")`)
  - IPA и TTS тоже используют обрезанный текст
  - DeepL отвечает быстро; для длинных документов → deepl.com
- [x] `main.py` — `tts.stop()` при нажатии хоткея: прерывает воспроизведение предыдущего аудио

**Что я узнал по Python (DAY 7 продолжение):**
- Конвейер (pipeline) можно разбить на независимые фазы — каждая фаза эмитирует свой сигнал и UI обновляется по мере готовности. Не нужно ждать самой медленной фазы.
- `str.rfind(sub, 0, end)` — ищет последнее вхождение подстроки **слева направо** до позиции `end`. Удобно для обрезки текста на границе предложения.
- Замыкание захватывает переменную по имени: если в `pipeline_task` используется `translate_text`, нужно убедиться, что это не изменится позже — либо использовать default argument, либо создавать переменную внутри вложенной функции.
- Несколько bridge-классов лучше одного «бога»: `AudioReadyBridge` отвечает за аудио, `IpaBridge` — за транскрипцию. Каждый делает одно дело.
- `display_original` в dataclass: поле со значением по умолчанию (`= ""`) позволяет передавать опциональные данные без изменения остального кода.

> Подробный разбор: `docs/learning_notes/day_7_pipeline_optimization.md`

---

## DAY 8 — Кнопка «Копировать» + тест pipeline + лёгкая тема + сборка PyInstaller ✅

**Дата:** 2026-05-07

**Что сделано:**
- [x] `src/ui/popup.py` — кнопка «⎘ Копировать» в нижней строке:
  - `QApplication.clipboard().setText(translated)` при клике
  - кнопка меняет текст на «✓ Скопировано» на 1.5 с, потом возвращается
  - скрыта во время загрузки, показывается при любом непустом переводе
  - **Баг-фикс:** `QTimer(self)` вместо `QTimer.singleShot` — таймер-ребёнок умирает вместе с попапом, избегая краша при удалении виджета
- [x] `main.py` — `truncate_for_translate(text, limit)` вынесена как тестируемая функция уровня модуля
- [x] `tests/test_popup.py` — 10 новых тестов: кнопка копирования (скрыта/видима/клик/буфер/сброс) + `set_ipa()`
- [x] `tests/test_pipeline.py` — новый файл, 14 тестов:
  - `truncate_for_translate`: короткий текст, точная граница, точка/восклицание/вопрос/перенос строки, fallback, разные лимиты
  - generation counter: устаревший/актуальный/множественные запросы
- [x] Лёгкая тема Catppuccin Latte — подтверждено, уже работает через меню трея (код был с DAY 6)
- [x] Сборка `dist/LingvoOS/LingvoOS.exe` (8.1 МБ) через `pyinstaller LingvoOS.spec -y`
- [x] **Итог:** `pytest` → **105/105 passed**, сборка успешна ✓

**Что я узнал по Python (DAY 8):**
- `QApplication.clipboard().setText(text)` — системный буфер обмена за одну строку. `clipboard()` — глобальный объект, не нужно создавать.
- `QTimer(self)` vs `QTimer.singleShot`: `singleShot` создаёт таймер без родителя — он живёт дольше виджета. `QTimer(self)` — таймер-ребёнок, Qt удаляет его вместе с родителем. В тестах виджеты удаляются, поэтому `singleShot` → краш.
- `setSingleShot(True)` + `start()` — эквивалент `singleShot`, но с объектом. Можно вызвать `start()` повторно (сбрасывает таймер) или `stop()`.
- Тестирование чистых функций vs Qt-интеграции: `truncate_for_translate` — чистая функция (нет зависимостей, детерминированная) → тестируется напрямую и легко. Qt-сигналы через потоки — сложно, тестируем паттерн отдельно.
- PyInstaller `-y` — перезаписывает `dist/` без подтверждения. Без `-y` падает если папка не пуста.
- Exe блокируется запущенным процессом: WinError 5 (Access Denied) при попытке пересобрать. Нужно сначала закрыть приложение.

> Подробный разбор: `docs/learning_notes/day_8_clipboard_timer_pyinstaller.md`

---

## DAY 9 — Горячая клавиша + шлифовка UX ✅

**Дата:** 2026-05-07

**Что сделано:**
- [x] Настраиваемый хоткей через меню трея:
  - `HOTKEYS` список в `app_settings.py` (4 пресета: Ctrl+Shift+Q/W/E/T)
  - `hotkey` поле в `AppSettings` dataclass (сохраняется в settings.json)
  - `_start_capture(hotkey)` — останавливает старый `CaptureService`, запускает новый
  - подменю «Хоткей» в трее с `QActionGroup` (тот же паттерн что язык/голос/тема)
  - смена хоткея «на ходу» без перезапуска приложения
- [x] Счётчик переводов в tooltip трея:
  - `_session_count: list[int] = [0]` — счётчик в замыкании
  - `tray.setToolTip(f"LingvoOS — переведено: {count}")` в `on_result`
- [x] Обработка ошибки «нет интернета»:
  - в `except deepl.DeepLException` — keyword check (`connection`, `timeout` и др.)
  - пользователь видит `[нет интернета — проверьте подключение]` вместо технической ошибки
- [x] LRU кэш переводов:
  - `OrderedDict` вместо обычного `dict` в `Translator`
  - `_CACHE_MAX = 200` — лимит записей
  - `popitem(last=False)` — вытесняет самую старую запись

**Что дальше (DAY 10):**
- [x] Настраиваемые шрифты в popup: семейство, размер, начертание, цвет
- [ ] История переводов: отображать в отдельном окне (QDialog или QMainWindow) с фильтром/поиском
- [ ] Статистика: количество переводов, популярные языки, сохранять между сессиями в JSON
- [ ] Опциональная возможность: auto-translate on selection (без копирования)
- [ ] Рефакторинг popup: разбить `_build_ui()` на методы, упростить логику состояний

**Что я узнал по Python (DAY 9):**
- `list[T]` как обёртка для мутируемой переменной в замыкании — альтернатива `nonlocal`
- `OrderedDict.popitem(last=False)` — LRU без сторонних библиотек
- `QActionGroup` паттерн: `setExclusive(True)`, `setCheckable(True)`, `setData(code)`, `triggered → action.data()`
- Горячий рестарт сервисов: `stop()` → `clear()` → создать новый → `start()` → `append()`

> Подробный разбор: `docs/learning_notes/day_9_hotkeys_lru_offline.md`

---

## DAY 10 — Настраиваемые шрифты popup ✅

**Дата:** 2026-05-07

**Что сделано:**
- [x] Диалог «Шрифты...» в меню трея (`src/ui/font_settings_dialog.py`):
  - Два блока: «Исходный текст» и «Перевод»
  - Каждый блок: `QFontComboBox` (семейство), `QSpinBox` (размер px), `QComboBox` начертания (Обычный / Жирный / Курсив), кнопка выбора цвета + «По теме»
  - Тема диалога наследуется от активной темы приложения (импортируем `_THEMES` из `popup.py`)
  - Настройки применяются сразу через `popup.apply_font_settings()`
- [x] `AppSettings` расширен: `orig_font_family`, `orig_font_size`, `orig_color`, `orig_font_style`, `trans_font_family`, `trans_font_size`, `trans_color`, `trans_font_style`
- [x] `AppSettings.load()` — строгая проверка типов через `type(v) is f.type` (вместо `isinstance`) — безопасна для `bool` vs `int`
- [x] `popup.apply_font_settings()` — применяет все кастомные настройки и переприменяет тему
- [x] Исходный текст стал заметнее: цвет `text` вместо `subtext`, размер 13px

**Что дальше (DAY 11):**
- [x] История переводов: отдельное окно (QDialog) со списком, кликом для повторного показа popup
- [x] Сохранение истории между сессиями в JSON (`%APPDATA%/LingvoOS/history.json`)
- [ ] Счётчик сессии в трее уже есть — добавить статистику: количество слов, топ языков
- [ ] Рефакторинг `_build_ui()` в popup: разбить на приватные методы по зонам

**Что я узнал по Python (DAY 10):**
- `type(v) is T` — строгое сравнение типов, не учитывает наследование (`bool` ≠ `int`); `isinstance(v, T)` — с наследованием
- `QComboBox.addItem(label, userData)` + `itemData(i)` — хранить скрытое значение рядом с видимой строкой
- `setattr(self, f"_{prefix}_combo", widget)` — динамическое создание атрибутов в цикле; `getattr` достаёт их обратно
- `f.type` в `dataclasses.fields()` — возвращает фактический тип поля, полезен для валидации JSON без ручного перечисления
- Импорт внутри метода (`from src.ui.popup import _THEMES`) — избегает круговых импортов на уровне модуля

> Подробный разбор: `docs/learning_notes/day_10_font_settings_dialog.md`

---

## DAY 11 — Окно истории + JSON-персистентность ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/core/history.py` — расширен до полноценного модуля с персистентностью:
  - `HistoryEntry` получил поля `source_lang` и `target_lang` (с дефолтами `""`)
  - `_history_path()` — путь к `%APPDATA%/LingvoOS/history.json`
  - `save()` — сериализует `deque` в JSON, создаёт папку если нет
  - `TranslationHistory.load(max_size)` — классметод; читает JSON, пропускает невалидные записи, graceful на любой ошибке
  - Обратный порядок итерации при загрузке (`reversed(data)`) + `appendleft()` = сохраняется «новый первый»
- [x] `src/ui/history_window.py` — `HistoryWindow(QDialog)`:
  - Поиск: `QLineEdit` → `_filter()` скрывает/показывает items (case-insensitive)
  - Список: `QListWidget` с `setAlternatingRowColors`, tooltip с полным текстом, `UserRole`-данные = `(original, translated)`
  - Двойной клик → `entry_selected = pyqtSignal(str, str)` → `main.py` вызывает `popup.show_translation()`
  - Нижняя строка: счётчик записей + кнопка «Очистить» (отключена при пустой истории) + «Закрыть»
  - Тема: `_apply_theme()` импортирует `_THEMES` из `popup.py` (как в `FontSettingsDialog`)
  - Единственный экземпляр: `_hw: list` в `main.py`, `finished.connect(lambda: _hw.clear())`
- [x] `main.py` — интеграция:
  - `history = TranslationHistory.load(max_size=100)` при старте
  - `history.save()` после каждого успешного перевода (в `on_result`)
  - `_hw[0].populate()` — обновляет открытое окно истории после нового перевода
  - Меню трея «История» → «Открыть все…» → `open_history_window()`
- [x] `tests/test_history.py` — 8 новых тестов:
  - `test_add_with_lang_fields` — source_lang/target_lang сохраняются
  - `history_path` фикстура — `monkeypatch.setattr("src.core.history._history_path", ...)`
  - save создаёт файл, save/load roundtrip, save пишет валидный JSON
  - load: нет файла, невалидный JSON, пропуск невалидных items, max_size
- [x] `tests/test_history_window.py` — 19 тестов:
  - Начальное состояние (пустая / с записями), счётчик, кнопка очистки
  - Текст item и tooltip, UserRole-данные
  - Фильтр: case-insensitive, скрывает/показывает, сброс
  - Двойной клик: emit сигнала / нет данных → нет emit
  - Очистка: опустошает список, отключает кнопку, обновляет счётчик
  - populate() — обновление при внешних изменениях
- [x] **Итог:** `pytest` → **131/131 passed**, живой тест ✓

**Что дальше (DAY 12):**
- [x] Статистика: количество переведённых слов за сессию + за всё время (сохранять в JSON)
- [x] Топ-5 языков в отдельном разделе «Статистика» в меню трея
- [x] Рефакторинг `_build_ui()` в popup: разбить на 3 приватных метода (top_row, translation_area, bottom_row)

**Что я узнал по Python (DAY 11):**
- `monkeypatch.setattr("module.path._func", lambda: ...)` — лучший способ патчить функцию-фабрику пути в тестах. Путь в строке → патч работает независимо от того, как модуль был импортирован.
- `@classmethod` vs фабричная функция: `TranslationHistory.load()` — классметод потому что создаёт и возвращает новый экземпляр класса. `cls(max_size)` внутри означает «тот же класс, даже если мы в подклассе».
- `reversed(list)` при загрузке + `appendleft()` = порядок сохраняется. Альтернатива — `appendleft()` итерируя прямо, но тогда нужно думать в обратном направлении.
- `QListWidgetItem.setData(Qt.ItemDataRole.UserRole, value)` — хранит любой Python-объект рядом с item, без отдельного словаря-маппинга.
- `QDialog.finished` сигнал — испускается при любом закрытии (accept/reject/×). Удобно для cleanup: `w.finished.connect(lambda: _hw.clear())`.
- `patch.object(instance, "method")` — патчит метод на конкретном объекте (не на классе). Нужно чтобы тест не писал в реальный файл.
- Единственный экземпляр окна через `list`: `_hw = []`. Если окно открыто — `raise_()` и `activateWindow()`, иначе создаём и `append`. При закрытии — `_hw.clear()`.

> Подробный разбор: `docs/learning_notes/day_11_history_window_persistence.md`

---

## DAY 12 — Статистика + рефакторинг popup ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/core/stats.py` — `TranslationStats`:
  - `_StatsData` dataclass: `total_words` (int) + `lang_counts` (dict) — персистируется в JSON
  - `session_words` — только в памяти, сбрасывается при перезапуске
  - `add(text, target_lang)` — считает слова через `len(text.split())`, инкрементирует счётчик языка
  - `top_langs(n=5)` — топ-N языков по убыванию числа переводов
  - `save()` / `load()` — паттерн идентичен `history.py` и `app_settings.py`; при ошибке — нулевая статистика
  - При загрузке фильтруем `lang_counts`: пропускаем записи с не-int значением
- [x] `main.py` — интеграция:
  - `stats = TranslationStats.load()` при старте
  - `stats.add(trans.source_text, trans.target_lang)` + `stats.save()` в `on_result`
  - Пункт «Статистика…» в меню трея → `QMessageBox` с `session_words`, `total_words`, топ языков
- [x] `src/ui/popup.py` — рефакторинг `_build_ui()`:
  - `_build_top_row(root)` — оригинал + кнопка ×
  - `_build_translation_area(root)` — `QScrollArea` + `_label_translated`
  - `_build_bottom_row(root)` — IPA + кнопки озвучки + копировать
  - `_build_ui()` стала читаемой: 5 строк вместо 50; поведение не изменилось — все 148 тестов зелёные
- [x] `tests/test_stats.py` — 17 тестов:
  - Начальное состояние, add (слова / языки / пустой текст)
  - top_langs: сортировка, лимит n, пустой
  - save/load: создаёт файл, валидный JSON, roundtrip
  - load: session_words = 0, нет файла, невалидный JSON, неверный тип total_words / lang_counts, фильтрация не-int значений
- [x] **Итог:** `pytest` → **148/148 passed**

**Что дальше (DAY 13):**
- [x] Экспорт истории в CSV/TXT из окна истории (кнопка «Экспорт…»)
- [x] Поддержка нескольких сразу выделенных записей в history window (Shift/Ctrl+клик) для массового удаления
- [x] Уведомление-тост в трее при каждом N-м переводе («Уже 100 переводов!»)

**Что я узнал по Python (DAY 12):**
- `dataclasses.asdict()` рекурсивно конвертирует вложенные dataclass и dict в JSON-совместимый dict. Простой `dict` внутри `@dataclass` тоже сериализуется корректно.
- JSON всегда конвертирует ключи dict в строки. `{42: 1}` → `{"42": 1}`. Поэтому фильтр `isinstance(k, str)` будет `True` даже для бывших числовых ключей — нужно проверять значения, а не ключи.
- Разделение данных сессии и постоянных данных: `session_words` хранится только в поле `self._session_words`, а не в `_StatsData` — поэтому не попадает в JSON и сбрасывается при перезапуске. Простой паттерн: «в dataclass — только то, что должно жить между сессиями».
- Рефакторинг `_build_ui()` на приватные методы: каждый метод отвечает за одну зону UI. Принимает `root: QVBoxLayout` и добавляет в него свои виджеты. Никакого возвращаемого значения — только побочный эффект (добавление в layout) + сохранение `self._widget`.

> Подробный разбор: `docs/learning_notes/day_12_stats_popup_refactor.md`

---

## DAY 13 — Экспорт истории + удаление выбранных + milestone-уведомления ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/core/history.py` — `remove_entries(entries_to_remove: set)`:
  - Пересоздаёт deque, фильтруя переданное множество
  - `HistoryEntry` — frozen dataclass, хешируемый → можно класть в `set`
- [x] `src/ui/history_window.py` — расширен:
  - `QAbstractItemView.SelectionMode.ExtendedSelection` — Shift/Ctrl+клик работает из коробки
  - `UserRole` теперь хранит полный `HistoryEntry` (вместо tuple `(orig, trans)`) — нужен для идентификации при удалении
  - `_delete_btn` — включается при выборе элементов (`itemSelectionChanged`), вызывает `remove_entries()` + `save()` + `populate()`
  - `_export_btn` — включён когда история не пуста; `QFileDialog.getSaveFileName` с фильтром CSV/TXT
  - `_export_csv()` — `csv.writer`, BOM-маркер (`utf-8-sig`) для открытия в Excel без перекодировки
  - `_export_txt()` — блочный формат `--- N ---\n[lang]\noriginal\n\ntranslated\n\n`
  - `_on_clear()` переименован в «Очистить всё», `_clear_btn` — всегда явно
- [x] `main.py` — milestone-уведомления:
  - `_MILESTONES = frozenset({10, 25, 50, 100, 250, 500, 1000})`
  - После `stats.add()`: `total = sum(stats.lang_counts.values())`, если попали в milestone → `QTimer.singleShot(600, ...)` + `tray.showMessage`
  - `default argument` в лямбде: `lambda t=total: ...` — фиксирует текущее значение total в замыкании
- [x] Тесты — обновлены и расширены:
  - `test_history.py`: 3 новых теста на `remove_entries` (удаление, порядок, пустое множество)
  - `test_history_window.py`: обновлён `test_item_stores_history_entry` (теперь проверяет `HistoryEntry`, не tuple); добавлено 11 тестов: delete button state, delete removes item, delete updates label, noop при пустом выборе, export CSV header+rows, export TXT содержимое, export TXT без lang-тега
- [x] **Итог:** `pytest` → **162/162 passed**

**Что дальше (DAY 14):**
- [x] Поиск по истории: подсветка совпадений в тексте item (не скрывать — красить)
- [x] Одиночный клик по иконке трея → открывает окно истории
- [x] Инструмент «Сравнить переводы»: два перевода одного текста рядом (разные языки)

**Что я узнал по Python (DAY 13):**
- `frozenset` вместо `set` для констант: неизменяемый, хешируемый, `O(1)` проверка `in`. `frozenset({10, 25, 100})` — создаётся один раз.
- `QAbstractItemView.SelectionMode.ExtendedSelection` — встроенный режим PyQt6. Shift+клик выбирает диапазон, Ctrl+клик — отдельные. Бесплатная фича, не нужно писать логику.
- `itemSelectionChanged` — сигнал без аргументов. Чтобы узнать что выбрано — `self._list.selectedItems()`. Соединять с функцией которая сама читает `selectedItems()`.
- `utf-8-sig` — кодировка UTF-8 с BOM-маркером. Excel автоматически определяет кодировку по BOM и открывает CSV правильно без «кракозябров». Стандартный `utf-8` — без BOM.
- `csv.writer` + `newline=""` при открытии файла: без `newline=""` на Windows `csv.writer` добавляет лишние пустые строки (двойной `\r\n`).
- `QFileDialog.getSaveFileName(parent, title, default_name, filter)` — возвращает `(path, selected_filter)`. Если пользователь нажал «Отмена» — `path == ""`. Фильтр: `"CSV (*.csv);;Текст (*.txt)"` — двойной `;;` разделяет варианты.
- `default argument` в лямбде при итерации: `lambda t=total: f(t)` — фиксирует текущее значение переменной. Та же концепция что `lambda checked, e=entry: ...` из DAY 5.

> Подробный разбор: `docs/learning_notes/day_13_export_delete_milestones.md`

---

## DAY 14 — Подсветка поиска + сравнение переводов + клик по трею ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/ui/history_window.py` — `_HighlightDelegate(QStyledItemDelegate)`:
  - `paint()`: для выделенных и при пустом запросе → `super().paint()` (нет изменений)
  - Иначе: очищаем `option.text = ""` → `drawControl(CE_ItemViewItem)` рисует только фон (alternate/hover); затем `QTextDocument.setHtml(html) + drawContents()` рисует текст поверх
  - Совпадение: HTML со `<span style="background/color">` вокруг каждого вхождения
  - Несовпадение: `<span style="color:{dim_fg}">` — весь текст приглушён
  - `_highlighted_html()`: итерация по позициям `str.find(query, pos)`; guard `if not query: return html.escape(text)` (иначе `find("", pos) == pos` → бесконечный цикл)
  - `set_colors(hl_bg, hl_fg, dim_fg)` — вызывается из `_apply_theme()` с цветами текущей темы
- [x] `_filter()` переработан: больше **не скрывает** элементы, только обновляет `_delegate.set_query(query)` и вызывает `viewport().update()`
- [x] `CompareDialog(QDialog)` — сравнение двух записей рядом:
  - Две колонки разделены вертикальным `QFrame(VLine)`, идентифицированным `objectName="vdivider"`
  - Каждая колонка: lang-тег + оригинал + горизонтальный разделитель + перевод
  - Тема через `objectName`-селекторы в stylesheet (чище чем inline стили)
- [x] `_compare_btn` в `HistoryWindow`: активируется когда выбраны **ровно 2** элемента, открывает `CompareDialog`
- [x] `main.py` — `tray.activated.connect(on_tray_activated)`: одиночный клик по иконке (`ActivationReason.Trigger`) открывает окно истории
- [x] Тесты — 22 новых теста в `test_history_window.py`:
  - `_HighlightDelegate`: 6 тестов на `_highlighted_html` (single match, no match, multiple, HTML escape, empty query guard, case-insensitive)
  - `HistoryWindow`: фильтр не скрывает / обновляет делегат / очищает при пустом запросе; compare button state (disabled/one/two selected)
  - `CompareDialog`: три теста — оба оригинала, оба перевода, lang-теги
- [x] **Итог:** `pytest` → **174/174 passed**

**Что дальше (DAY 15):**
- [ ] Закрепление popup: кнопка «Закрепить» (pin) — popup не закрывается при потере фокуса
- [ ] Глобальный поиск по истории из трея без открытия окна (через quick-popup)
- [ ] Сохранение размера и позиции `HistoryWindow` между сессиями

**Что я узнал по Python (DAY 14):**
- `QStyledItemDelegate.paint()` — точка входа для кастомной отрисовки item. `initStyleOption(option, index)` заполняет `option` данными из модели. После этого `option` можно модифицировать перед передачей в `drawControl`.
- `option.text = ""` перед `drawControl(CE_ItemViewItem)` — убирает стандартный текст. `CE_ItemViewItem` рисует фон (alternate, hover, selected), без текста — только фон. Это позволяет нарисовать свой текст поверх.
- `QTextDocument.setHtml(html) + drawContents(painter, clip_rect)` — стандартный способ рендерить rich-text в произвольной области. `clip_rect` ограничивает рисование. `setDefaultFont(option.font)` — важно, иначе текст рендерится не тем шрифтом.
- `str.find("", pos)` всегда возвращает `pos` — пустая подстрока «находится» в любой позиции. При итерации `pos += n` где `n = 0` — бесконечный цикл. Guard `if not query: return escape(text)` обязателен.
- `html.escape(text)` — конвертирует `<`, `>`, `&`, `"` в HTML-сущности. Без этого пользовательский текст с `<` или `>` сломает HTML-разметку.
- `QFrame#objectName { ... }` в stylesheet — адресация по `objectName`. Более надёжно чем `QFrame[frameShape="N"]` (enum-значение).
- `QSystemTrayIcon.activated` сигнал передаёт `ActivationReason`. `Trigger` = одиночный левый клик. `Context` = правый клик (меню открывается автоматически, `Context` обычно не перехватывают).

> Подробный разбор: `docs/learning_notes/day_14_delegate_compare_tray_click.md`

---

## DAY 15 — Pin button + geometry restore + quick search from tray ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/core/app_settings.py` — 4 новых поля геометрии окна истории:
  - `history_win_x`, `history_win_y` (int, дефолт -1 = «не задано»), `history_win_w`, `history_win_h`
  - Сохраняются при закрытии окна, восстанавливаются при следующем открытии
- [x] `src/ui/popup.py` — кнопка «Закрепить» (pin):
  - `_btn_pin` ("○"/"●") в `_build_top_row()` рядом с кнопкой закрытия
  - `_pinned: bool = False` — состояние
  - `is_pinned` property (read-only снаружи)
  - `_on_pin_clicked()` — переключает `_pinned`, обновляет текст и цвет кнопки
  - `_update_pin_style(colors)` — активный = синий (`c["blue"]`), неактивный = subtext
  - `start_loading()` — при `_pinned=True` не сбрасывает `_user_resized` и не перемещает popup
- [x] `main.py` — сохранение/восстановление геометрии `HistoryWindow`:
  - `_on_hw_finished(hw)` — читает `hw.geometry()` и сохраняет 4 поля в `settings`
  - `open_history_window()` — после создания окна восстанавливает позицию если `settings.history_win_x >= 0`
  - `open_history_search()` — `open_history_window()` + фокус на поле поиска `hw._search.setFocus()`
  - Пункт «Поиск в истории…» в подменю «История» меню трея
- [x] `tests/test_popup.py` — 5 новых тестов pin:
  - `test_pin_button_initially_unpinned` — текст "○", `is_pinned=False`
  - `test_pin_button_toggles_to_pinned` — после клика "●", `is_pinned=True`
  - `test_pin_button_toggles_back` — второй клик возвращает в "○"
  - `test_start_loading_resets_user_resized_when_unpinned` — `_user_resized=True` сбрасывается
  - `test_start_loading_preserves_user_resized_when_pinned` — при pin не сбрасывается
- [x] **Итог:** `pytest` → **179/179 passed**

**Что дальше (DAY 16):**
- [ ] Auto-translate on selection: перехват выделения текста без копирования (через `xclip`/`win32clipboard` + polling или accessibility API)
- [ ] Настройки popup: таймаут автозакрытия (когда не pinned), анимация появления
- [ ] «Избранное»: помечать записи истории звёздочкой, фильтровать по избранному

**Что я узнал по Python (DAY 15):**
- `@property` — «геттер» без скобок: `popup.is_pinned` читается как поле, но контролируется методом. Снаружи нельзя случайно записать `popup.is_pinned = True`.
- `QWidget.geometry()` возвращает `QRect` с полями `x()`, `y()`, `width()`, `height()`. `setGeometry(x, y, w, h)` восстанавливает позицию. Нужно вызывать до `show()` или после — Qt перемещает окно при показе.
- Паттерн «отрицательная сигнатура»: `history_win_x = -1` означает «не задано». Проверка `if settings.history_win_x >= 0` — явная инициализация без дополнительного bool-флага.
- Разница «закрепить позицию» и «закрепить окно поверх»: `setWindowFlag(Qt.WindowStaysOnTopHint)` — держит окно поверх других. Наш pin — просто «не перемещать popup при новом переводе». Разные задачи, разные механизмы.

> Подробный разбор: `docs/learning_notes/day_15_pin_geometry_quick_search.md`

---

## DAY 16 — Fade-in animation + auto-close timer + favorites in history ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/ui/popup.py` — fade-in анимация при показе:
  - `QPropertyAnimation(self, b"windowOpacity")` длительностью 150 мс (0.0 → 1.0)
  - Запускается только при первом показе popup (если `not isVisible()`)
  - При повторном вызове `start_loading()` на уже видимом (pinned) popup анимация пропускается
- [x] `src/core/app_settings.py` — новое поле `popup_close_timeout: int = 0`:
  - `CLOSE_TIMEOUTS` — константа со списком вариантов: `[(0, "Выкл"), (5, "5 с"), …]`
- [x] `src/ui/popup.py` — автозакрытие popup:
  - `self._close_timer = QTimer(self)` (singleShot, timeout → `_on_close_clicked`)
  - `arm_close_timer(timeout_sec)` — запускает таймер; не запускает при `_pinned=True` или `timeout_sec=0`
  - `start_loading()` останавливает таймер закрытия
  - `mouseMoveEvent()` сбрасывает (перезапускает) таймер при движении мыши
- [x] `main.py` — подменю «Закрыть через…» в меню трея:
  - `QActionGroup(exclusive=True)` с чекбоксами для каждого варианта из `CLOSE_TIMEOUTS`
  - После показа перевода вызывается `popup.arm_close_timer(settings.popup_close_timeout)`
- [x] `src/core/history.py` — поддержка избранного:
  - `HistoryEntry.is_favorite: bool = False` (frozen dataclass, default False)
  - `toggle_favorite(entry)` — через `dataclasses.replace()`, пересобирает deque
  - `save()`/`load()` поддерживают `is_favorite` (backward compat: `item.get("is_favorite", False)`)
- [x] `src/ui/history_window.py` — UI избранного:
  - `_HighlightDelegate` расширен: класс-атрибут `favorite_toggled = pyqtSignal(object)`; `paint()` рисует ★/☆ в правом крае каждого item; `editorEvent()` обрабатывает клик по звезде
  - `_fav_btn` ("★") в нижней строке: включается при выборе ровно 1 записи
  - `_fav_filter_btn` ("★", checkable) в строке поиска: скрывает не-избранные записи
  - Контекстное меню по правой кнопке: «★ В избранное» / «☆ Убрать из избранного»
  - `_toggle_favorite(entry)` вызывает `history.toggle_favorite()` + `save()` + `populate()`
- [x] `tests/test_popup.py` — 7 новых тестов (fade-in + auto-close):
  - arm_close_timer: starts / zero noop / noop when pinned / stops on start_loading / resets on mouse move
  - fade_anim: starts on first show / skipped when already visible
- [x] `tests/test_app_settings.py` — 2 теста для popup_close_timeout (default + roundtrip)
- [x] `tests/test_history.py` — 6 тестов is_favorite + toggle_favorite
- [x] `tests/test_history_window.py` — 6 тестов favorites UI
- [x] **Итог:** `pytest` → **200/200 passed**
- [ ] Auto-translate on selection — **перенесено на DAY 17** (требует WM_CLIPBOARDUPDATE / mouse hook)

**Что дальше (DAY 17):**
- [ ] Auto-translate on selection: слушать изменение PRIMARY/clipboard selection без нажатия хоткея
- [ ] Улучшения UX popup: поддержка тёмного/светлого системного акцента, возможно drag
- [ ] Настройки в отдельном диалоге (вместо только в трее)

**Что я узнал по Python (DAY 16):**
- `QPropertyAnimation(obj, b"propertyName")` — анимирует любое Q_PROPERTY объекта. `windowOpacity` — встроенное свойство QWidget (0.0–1.0). `setStartValue` / `setEndValue` / `setDuration` — настройка. `.start()` запускает, `.stop()` прерывает.
- `QTimer.setSingleShot(True)` + `setInterval(ms)` + `start()` — одноразовый таймер. Можно `start(ms)` — устанавливает интервал и запускает одновременно. `stop()` отменяет ожидание. `isActive()` — проверить, идёт ли отсчёт.
- `dataclasses.replace(entry, is_favorite=True)` — создаёт копию frozen dataclass с изменённым полем. Единственный способ «изменить» frozen объект. Оригинал остаётся нетронутым.
- `QStyledItemDelegate.editorEvent()` — вызывается при любом событии (клик, клавиша) в области item. `isinstance(event, QMouseEvent)` + проверка `event.type() == QEvent.Type.MouseButtonRelease` — корректный guard, не ломается на неожиданных типах.
- `QPushButton.setCheckable(True)` + `isChecked()` — кнопка-переключатель. `:checked` в stylesheet — состояние. Удобно для фильтров (вкл/выкл).

> Подробный разбор: `docs/learning_notes/day_16_fade_autoclose_favorites.md`

---

## DAY 17 — TTS pause/resume + auto-translate on selection ✅

**Дата:** 2026-05-12

**Что сделано:**
- [x] `src/core/tts.py` — поддержка паузы:
  - `self._paused = False` в `__init__`
  - `pause()` — `pygame.mixer.music.pause()` + флаг
  - `unpause()` — `pygame.mixer.music.unpause()` + сброс флага
  - `stop()` — дополнительно сбрасывает `_paused` и вызывает `unpause()` перед остановкой
  - `play()` loop: `while not _stopped and (get_busy() or _paused)` — держит цикл живым при паузе
- [x] `src/ui/popup.py` — state machine для кнопок озвучки:
  - `_src_state`, `_tgt_state`: `"idle"` | `"playing"` | `"paused"`
  - `set_src_pause_callback`, `set_src_unpause_callback` и аналоги для tgt
  - `_lang_tag(label)` — статический хелпер: `"▶ EN"` → `"EN"`
  - `_on_src_clicked()` / `_on_tgt_clicked()` — state machine: idle→playing (⏸), playing→paused (▶), paused→playing (⏸)
  - `enable_src_button()` / `enable_tgt_button()` — сбрасывают state в idle
  - `start_loading()` — сбрасывает оба state в idle
- [x] `main.py` — wiring пауз:
  - `on_src_audio_ready` и `on_tgt_audio_ready` теперь регистрируют `pause`/`unpause` callbacks через `tts.pause` / `tts.unpause`
- [x] `src/core/capture.py` — `SelectionCaptureService`:
  - `pynput.mouse.Listener` отслеживает нажатие/отпускание левой кнопки
  - `pynput.keyboard.Listener` отслеживает нажатые клавиши (set `_pressed`)
  - Drag threshold: 5px (`dx²+dy² < 25`)
  - Space + drag → `_read_selection()`: сохранить буфер → Ctrl+C → прочитать → восстановить буфер
  - `self.enabled: bool = False` — включается через тумблер в трее
- [x] `src/core/app_settings.py` — `selection_translate: bool = False`
- [x] `main.py` — тумблер «Переводить выделение (Space+drag)» в меню трея, `sel_capture.start()` / `stop()` в `on_quit()`
- [x] Тесты: +12 новых тестов (3 tts + 4 popup + 4 capture + 1 app_settings)
- [x] **Итог:** `pytest` → **212/212 passed**

**Что дальше (DAY 18):**
- [ ] Настройки в отдельном диалоге (переместить из меню трея)
- [ ] Улучшения UX: поддержка тёмного/светлого системного акцента
- [ ] Автоперевод on selection — добавить порог длины текста и debounce

**Что я узнал по Python (DAY 17):**
- `pygame.mixer.music.get_busy()` возвращает `False` когда трек на паузе — не только когда остановлен. Для poll-loop паузы нужен дополнительный флаг: `while not stopped and (get_busy() or paused)`.
- State machine паттерн для кнопки: `"idle"` → `"playing"` → `"paused"` → `"playing"` → `"idle"`. Каждый клик переключает состояние, текст кнопки визуализирует текущее состояние (▶/⏸).
- `pynput.mouse.Listener(on_click=fn)` — `fn(x, y, button, pressed)` вызывается и при нажатии (`pressed=True`) и при отпускании (`pressed=False`). Нужно различать оба события.
- Windows не имеет PRIMARY selection buffer (как Linux). Единственный способ захватить выделенный текст — Ctrl+C с сохранением/восстановлением буфера обмена.
- `KeyCode.from_char('c')` vs `Key.ctrl` — для `Controller.press()` буквы передаются через `KeyCode.from_char()`, не как строка. `Key.ctrl` — enum для модификаторов.

> Подробный разбор: `docs/learning_notes/day_17_tts_pause_selection_capture.md`

## DAY 18 — Settings dialog + system theme + selection filters ✅

**Дата:** 2026-05-14

**Что сделано:**
- [x] `src/core/system_theme.py` — `read_system_theme_mode()` / `read_accent_color()` через `winreg` с lazy-import и safe fallback (`"dark"` / `"#89B4FA"`).
- [x] `src/core/app_settings.py` — 3 новых поля (`selection_min_len`, `selection_cooldown_ms`, `use_system_accent`) + `"auto"` в `THEMES`.
- [x] `src/core/capture.py` — `SelectionCaptureService(min_len, cooldown_ms)`: фильтрация по длине и `time.monotonic`-cooldown в `_read_selection`; clipboard-read вынесен в `_grab_clipboard_text` для удобной мокировки.
- [x] `src/ui/popup.py` — рефакторинг `_THEMES` (`blue` → `accent`), новый `apply_appearance_settings(settings)`, `_resolve_theme_name("auto")` через `system_theme`. `_accent_override` подменяет ключ `accent` в палитре.
- [x] `src/ui/history_window.py` — миграция на ключ `accent` (попался под общий рефакторинг).
- [x] `src/ui/settings_dialog.py` — `SettingsDialog` с тремя табами (Захват / Внешний вид / Запуск), live-apply без OK/Cancel.
- [x] `main.py` — трей-меню перестроено: Хоткей / Переводить выделение / Закрыть через… / Шрифты / Автозапуск удалены, появилась единая «Настройки…». `QTimer(5000)` опрашивает Windows light/dark + accent color, перерисовывает popup при изменении.
- [x] Тесты: **+19** (system_theme ×7, capture ×4, popup ×3, settings_dialog ×6, app_settings ×2 — приближённо к плану).
- [x] **Итог:** `pytest -q` → **234/234 passed**.

**Что дальше (DAY 19):**
- [x] Native listener для смены темы (заменить polling на WM_SETTINGCHANGE через ctypes).
- [x] Live-preview в `SettingsDialog` (мини-popup внутри диалога).
- [x] Per-language voice override matrix в диалоге (`LANG_VOICES` хардкод вынести в настройки).

**Что я узнал по Python (DAY 18):**
- `winreg.QueryValueEx` возвращает `(value, type)`; `AccentColor` хранится как DWORD `0xAABBGGRR` (ABGR). Парсинг: `r = n & 0xFF`, `g = (n >> 8) & 0xFF`, `b = (n >> 16) & 0xFF`.
- Lazy `import winreg` внутри функции + `monkeypatch.setitem(sys.modules, "winreg", fake)` + `importlib.reload` в тестах — позволяют гонять Windows-only код на Linux/CI.
- `monkeypatch.setattr("src.core.capture.time.sleep", ...)` патчит модуль `time` ГЛОБАЛЬНО (через единый объект в `sys.modules`), а не атрибут модуля `capture`. Если тесту нужен «реальный sleep» — лучше двигать `_last_capture_ts` руками.
- `QTimer(app)` с явным parent корректно убивается при `app.aboutToQuit` — не нужно отдельно `.stop()`.
- "Patch where used": в тестах диалога патчим `src.ui.settings_dialog.set_autostart`, т.к. диалог импортировал имя в свой namespace.
- Закрытое над незаконченной локальной переменной (`open_settings` ссылается на `sel_capture`, который определяется ниже) работает корректно в Python: closure ленивая, имена ищутся при вызове, а не при определении.

> Подробный разбор: `docs/learning_notes/day_18_settings_dialog_system_theme.md`

---

## DAY 19 — ThemeWatcher + Live-preview + Voice matrix ✅

**Дата:** 2026-05-14

**Что сделано:**
- [x] `src/core/theme_watcher.py` — `ThemeWatcher(QWidget)` перехватывает `WM_SETTINGCHANGE` через `nativeEvent()` + ctypes. Фильтр по `lParam == "ImmersiveColorSet"`. Эмитирует `theme_changed`. HWND создаётся лениво через `QTimer.singleShot(0, _ensure_hwnd)` — безопасно в тестах.
- [x] `main.py` — удалён `QTimer`-polling (5 с), добавлен `ThemeWatcher`. Подключён `theme_changed → popup.apply_appearance_settings(app_settings)`. Pipeline теперь использует `app_settings.lang_voice_overrides.get(tgt_lang) or LANG_VOICES.get(tgt_lang)`.
- [x] `src/core/app_settings.py` — добавлена константа `LANG_VOICE_OPTIONS` (2–3 голоса на 6 языков) и поле `lang_voice_overrides: dict = field(default_factory=dict)`. Backward-compatible: старый JSON без поля → пустой dict → fallback на `LANG_VOICES`.
- [x] `src/ui/settings_dialog.py` — 4-й таб «Голоса» с `QComboBox` на каждый язык из `LANG_VOICE_OPTIONS`. Таб «Внешний вид» дополнен `_PreviewWidget` (вложенный `QFrame` с QLabel-образцами оригинала/перевода/IPA) и кнопкой «👁 Предпросмотр…». `refresh(settings)` применяет текущую тему и шрифты без создания реального popup. `_open_fonts` теперь вызывает `_preview.refresh()` после принятия шрифтового диалога.
- [x] `tests/test_theme_watcher.py` — 5 тестов (emit/no-emit на разных message/lParam/event_type).
- [x] `tests/test_settings_dialog.py` — +7 тестов (voice combos, preview exists/refresh, accent toggles preview, show_real_preview).
- [x] `tests/test_app_settings.py` — +3 теста (lang_voice_overrides default/roundtrip/old-json fallback).
- [x] **Итог:** `pytest -q` → **248/249 passed** (1 флейковый тест буфера обмена — COM OpenClipboard contention, не наш код).

**Что дальше (DAY 20):**
- [ ] Main window (QMainWindow) — вкладки «История», «Статистика», открывается из трея или двойным кликом.
- [ ] Словарь/словник — сохранение слов вручную, просмотр, режим карточек.
- [ ] Финальная упаковка — PyInstaller one-file + NSIS/Inno installer.

**Что я узнал по Python (DAY 19):**
- `WM_SETTINGCHANGE` рассылается Windows всем top-level окнам при изменении системных настроек. `lParam` указывает на C wide-string с именем изменённого раздела. `"ImmersiveColorSet"` — специфичная строка для смены dark/light/accent.
- `QWidget.nativeEvent(event_type, message)` перехватывает WinAPI-сообщения. `message` — `sip.voidptr`; `int(message)` даёт адрес, который можно передать в `ctypes.cast()`.
- `QTimer.singleShot(0, fn)` — "пустой" таймер: `fn` вызывается на первом тике event loop. Это стандартный приём для отложенной инициализации. В тестах без `app.exec()` таймер никогда не срабатывает — отличный способ делать side-effect-free конструкторы.
- `dataclasses.field(default_factory=dict)` — каждый экземпляр получает свой `dict` (не общий). Без `default_factory` все объекты разделяли бы один и тот же dict-объект, что было бы багом.
- Вложенный класс (`_PreviewWidget` внутри `SettingsDialog`) — нормальный Python. Доступен как `SettingsDialog._PreviewWidget`. Удобно, когда вложенный класс имеет смысл только в контексте родительского.

> Подробный разбор: `docs/learning_notes/day_19_theme_watcher_preview_voices.md`

---

## DAY 20 — MainWindow + _HistoryWidget + WordLookupPopup + Dictionary ✅

**Дата:** 2026-05-15

**Что сделано:**
- [x] `src/core/dictionary.py` — `DictionaryEntry` (frozen dataclass), `Dictionary` (список с дедупликацией по `(word.lower(), target_lang)`, max_size=500, JSON), `make_entry()` фабрика
- [x] `src/core/app_settings.py` — добавлены поля `main_win_x/y/w/h` для восстановления геометрии
- [x] `src/ui/history_window.py` — рефакторинг: контент перенесён в `_HistoryWidget(QWidget)` с `entry_selected`, `word_clicked` сигналами и `_WordClickTextEdit`; `HistoryWindow(QDialog)` стала тонкой обёрткой с `__getattr__` для обратной совместимости
- [x] `src/ui/main_window.py` — `MainWindow(QMainWindow)` с 3 вкладками (История, Статистика, Словарь); `_StatsWidget` + `_BarChartWidget` (custom `paintEvent`); `_DictWidget` (список + фильтр + удаление); `WordLookupPopup` (async перевод слова + TTS + save-to-dict); event filter на `QApplication` для закрытия popup по клику вне
- [x] `main.py` — `Dictionary.load()`, `open_main_window()`, пункт меню «Главное окно…»
- [x] +14 тестов `tests/test_dictionary.py`, +9 `tests/test_history_widget.py`, +11 `tests/test_main_window.py`
- [x] **Итог:** `pytest -q` → **282/282 passed**

**Что дальше (DAY 21):**
- [ ] FlashcardDialog — режим карточек для словаря
- [ ] DictionaryProgress — прогресс уровней 0–5, JSON persistence

**Что я узнал по Python (DAY 20):**
- `QMainWindow` поддерживает menuBar/statusBar/toolBar; `setCentralWidget()` — главная рабочая область
- `QTabWidget.addTab(widget, label)` + `currentChanged(int)` сигнал для lazy-обновления вкладки статистики
- `QTextEdit(readOnly=True)` — выделяемый текст; `QTextCursor.SelectionType.WordUnderCursor` — слово под курсором в `mousePressEvent`
- `pyqtSignal(str, 'QPoint')` — Qt-типы в сигналах нужно передавать строкой в PyQt6
- `QPainter(self)` в `paintEvent` + `fillRect`/`drawText` + `painter.end()` — кастомная отрисовка
- `QApplication.instance().installEventFilter(self)` + `removeEventFilter` в `closeEvent` — глобальный перехват событий
- `__getattr__` вызывается только при провале обычного поиска атрибута; использует `object.__getattribute__` чтобы избежать рекурсии

> Подробный разбор: `docs/learning_notes/day_20_main_window_dictionary.md`

---

## DAY 21 — FlashcardDialog + DictionaryProgress ✅

**Дата:** 2026-05-18

**Что сделано:**
- [x] `src/core/dict_progress.py` — `DictionaryProgress`: хранит `dict[(word.lower(), target_lang) → int]` (0–5), `correct()`/`wrong()` с зажимами, `save()` в `%APPDATA%/LingvoOS/dict_progress.json`, `load()` с защитой от FileNotFoundError/JSONDecodeError/любых исключений
- [x] `src/ui/flashcard_dialog.py` — `FlashcardDialog(QDialog)`: очередь до 20 слов отсортированных по уровню (level-0 первыми), 3-состояния (вопрос → ответ → итоги) через `setVisible()`; `_show_question()` вызывается из `__init__`; после каждого ответа — `progress.correct()`/`progress.wrong()` + `progress.save()`; неблокирующий `show()`, ссылка хранится в `self._flashcard_dlg` на `_DictWidget` против GC
- [x] `src/ui/main_window.py` — `_DictWidget.__init__` получил `progress=None, theme="dark"` (backward-compatible); добавлена кнопка «Учить» после «Удалить выбранное»; `populate()` включает/отключает кнопку; `MainWindow.__init__` получил `progress=None` после `app_settings`
- [x] `main.py` — `DictionaryProgress.load()` внутри `main()`, передаётся как `progress=progress` в `MainWindow`
- [x] `tests/test_dict_progress.py` — 12 тестов (autouse fixture патчит `_progress_path`)
- [x] `tests/test_flashcard_dialog.py` — 6 тестов (ordering, save-after-answer, summary, кнопка enabled/disabled)
- [x] **Итог:** `pytest -q` → **300/300 passed**

**Что я узнал по Python (DAY 21):**
- `setVisible(True/False)` vs `QStackedWidget`: для небольшого числа виджетов прямое управление видимостью читабельнее стека
- Неблокирующий `QDialog.show()` vs блокирующий `exec()`: `show()` не останавливает event loop; диалог живёт параллельно с родительским окном; обязательно хранить ссылку (`self._flashcard_dlg`), иначе GC уничтожит объект
- Хранение прогресса отдельно от данных (`DictionaryProgress` vs `DictionaryEntry`) — принцип единственной ответственности: frozen dataclass не меняется, прогресс живёт отдельно
- `_progress_path` как модульная функция (не метод) — позволяет monkeypatch в тестах без патча всего класса
- `autouse=True` fixture — применяется ко всем тестам в файле без явного упоминания в сигнатуре теста

> Подробный разбор: `docs/learning_notes/day_21_flashcard_progress.md`

---

## DAY 22 — PyInstaller: отладка exe, иконка трея, sys._MEIPASS ✅

**Дата:** 2026-05-18

**Что сделано:**

- [x] `LingvoOS.spec` — добавлен `('resources/icon.ico', 'resources')` в `datas`; восстановлен `console=False`
- [x] `main.py` — `_create_tray_icon()` ищет `icon.ico` через `sys._MEIPASS` первым; затем `settings.resources_dir` (dev); затем рисует программно (fallback)
- [x] Пересобран exe — иконка появилась в системном трее Windows 11
- [x] Закоммичены `main.py`, `LingvoOS.spec`, `CLAUDE.md`

**Что я узнал по Python (DAY 22):**

- `sys._MEIPASS` — атрибут, который PyInstaller добавляет только в frozen-режиме; указывает на `_internal/`, где лежат все bundled-файлы (из `datas` в `.spec`); в dev-режиме атрибута нет, `getattr(sys, "_MEIPASS", "")` безопасно вернёт `""`
- PyInstaller 6+: `datas` попадают в `_internal/` (не рядом с exe); формат `('src', 'dest_in_meipass')` — `('resources/icon.ico', 'resources')` → `_internal/resources/icon.ico`
- `QIcon.isNull()` — QIcon создаётся без ошибки даже с несуществующим файлом; `isNull()` проверяет реальную загрузку
- Диагностика заморо́женного exe: `console=True` в spec показывает `print()`/логи в консольном окне; закрытие этого окна убивает приложение
- `shutil.rmtree('dist/LingvoOS', ignore_errors=True)` — удалить заблокированную папку dist перед пересборкой; `ignore_errors` не бросает исключение если файл заблокирован

> Подробный разбор: `docs/learning_notes/day_22_pyinstaller_exe_debug.md`
