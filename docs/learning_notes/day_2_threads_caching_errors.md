# DAY 2 — Threads, Caching, Errors: разбор того, что мы создали

> Сегодня LingvoOS научился реально переводить через DeepL. Под капотом — три темы: **когда async НЕ нужен**, **простой кэш** и **обработка исключений по-взрослому**.

---

## 1. Почему мы выбрали sync вместо async

В заглушке DAY 0 функция была объявлена как `async def translate(...)`. Сегодня мы переписали её как обычную `def translate(...)`. Не ошибка — сознательное упрощение. Разберёмся.

### Что async реально даёт

`async/await` нужен в одном случае: когда у тебя **много I/O-операций**, которые нужно делать **параллельно или вперемешку с другой работой**.

Пример: веб-сервер, который держит 1000 клиентов. На каждом запросе он 100 мс ждёт базу данных. Если делать sync — 1 поток на клиента, 1000 потоков, OOM. Если делать async — 1 поток, 1000 «корутин», ОС счастлива.

### Что async НЕ даёт

- **Не делает медленный код быстрым.** Запрос к DeepL занимает 200 мс что в sync, что в async.
- **Не помогает, если у тебя одна операция за раз.** У нас на `Ctrl+Shift+Q` — один перевод. Никакой параллельности нет.
- **Не упрощает код.** Наоборот: добавляет ключевые слова, требует event loop, мешается с потоками.

### Правило большого пальца

| Сценарий | Sync | Async |
|---|---|---|
| Один запрос за раз, GUI-приложение | ✅ | ❌ |
| Веб-сервер с тысячами соединений | ❌ | ✅ |
| CLI-скрипт, читающий файл и считающий | ✅ | ❌ |
| Скрейпер 100 сайтов параллельно | ❌ | ✅ |

**Правило:** не используй async, пока он не даёт измеримой выгоды. В десктопе с PyQt — почти никогда не даёт.

### А что с DAY 3 (Edge TTS, который async)?

Edge-tts SDK сам async. Когда дойдём, спрячем его внутри sync-метода:

```python
class TTS:
    def synthesize(self, text: str, path: Path) -> None:        # ← публично sync
        asyncio.run(self._do_synthesize(text, path))             # ← внутри запускаем event loop

    async def _do_synthesize(self, text, path) -> None: ...      # ← edge-tts требует
```

`asyncio.run()` создаёт event loop, прогоняет async-код, закрывает loop. Это OK для одиночного вызова. Для многих — есть лучшие способы, но нам пока не надо.

---

## 2. ThreadPoolExecutor — стандартный способ запускать в фоне

### Зачем мы вынесли перевод в фон

DeepL = ~200 мс. Если делать в главном потоке, окно замёрзнет на эти 200 мс. Незаметно, но раздражает на длинных текстах. Для DAY 4, когда подключим IPA + TTS, общее время может вырасти до секунды — там уже точно надо.

### Что такое ThreadPoolExecutor

Это **готовая фабрика потоков** из стандартной библиотеки. Ты не управляешь потоками руками — отдаёшь функцию, получаешь обратно «обещание» (Future).

```python
from concurrent.futures import ThreadPoolExecutor

executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="translator")

def task() -> None:
    result = translator.translate(text)
    bridge.translation_ready.emit(result)

executor.submit(task)   # task запустится в одном из потоков пула
```

`max_workers=2` — пул из двух потоков. Если придут 3 задачи одновременно, третья подождёт в очереди. Для нас одного хватит, но запас удобен.

`thread_name_prefix` — потоки в логах будут называться `translator_0`, `translator_1`. Помогает при дебаге.

### ThreadPoolExecutor vs QThreadPool

В Qt есть свой `QThreadPool` + `QRunnable`. Тоже работает. **Почему мы выбрали ThreadPoolExecutor:**

| Критерий | `ThreadPoolExecutor` (Python) | `QThreadPool` (Qt) |
|---|---|---|
| Откуда | стандартная библиотека | PyQt |
| Привязан к Qt? | нет | да |
| Жизненный цикл worker'а | прост | надо знать про `setAutoDelete` |
| Сигналы Qt | работают (через QObject-мост) | работают (через QObject-мост) |
| Переносимый код | да | нет |

Они **эквивалентны** для нашей задачи. ThreadPoolExecutor — более «питоничный» и переносимый, его знание пригодится за пределами Qt. Для проектов на чистом Qt без Python (C++) — естественно QThreadPool.

### Тонкий момент: emit() из фонового потока

```python
def task() -> None:
    result = translator.translate(text)
    bridge.translation_ready.emit(result)   # вызов из worker-потока
```

**Это безопасно.** Когда отправитель и получатель сигнала живут в разных потоках, Qt автоматически использует `QueuedConnection`:
1. `emit()` упаковывает аргументы в событие.
2. Событие кладётся в очередь главного потока.
3. Когда главный поток освободится, он достаёт событие и вызывает слот.

Слот (`show_result`) выполнится в главном потоке — там, где можно трогать виджеты. Безопасно по построению.

Этот же паттерн мы видели в DAY 1 для `pynput → Qt`. Сегодня применили его второй раз — для `ThreadPoolExecutor → Qt`. Это **универсальный мост** для любого фонового потока.

---

## 3. Простой кэш в памяти

### Идея

Зачем дёргать DeepL дважды на один и тот же текст? Если уже перевели — взять из кэша.

```python
self._cache: dict[CacheKey, TranslationResult] = {}

def translate(self, text, target_lang="RU", source_lang=None):
    cache_key = (text, target_lang, source_lang)
    if cache_key in self._cache:
        return self._cache[cache_key]
    
    # ... сетевой запрос ...
    
    self._cache[cache_key] = result
    return result
```

Простой `dict`. Ключ — кортеж из всего, что определяет уникальный запрос: исходный текст, целевой язык, исходный язык (или `None` для автоопределения).

### Почему ключ — кортеж, а не строка вроде `f"{text}|{target}"`?

**Кортеж надёжнее.** Если в тексте есть символ `|`, конкатенация может склеить два разных входа в один ключ. Кортежи же — структурно сравниваются, без сюрпризов с разделителями.

### Чего наш кэш НЕ умеет (и пока не нужно)

- **Ограничение размера.** Если переводить много разного — словарь будет расти бесконечно. На практике — не страшно, текста в день немного. На тысячи переводов перейдём на `functools.lru_cache` или `cachetools.LRUCache`.
- **Сохранение между запусками.** Кэш живёт в памяти процесса. Перезапустил приложение — пусто. На DAY 5/6 добавим SQLite-кэш на диске.
- **Инвалидация по времени.** Не нужна: переводы в DeepL стабильные.

### Что НЕ кэшируем

```python
def test_translate_errors_not_cached(...):
    ...
```

Если DeepL вернул ошибку (нет сети, лимит) — **не сохраняем её в кэш**. Иначе после первой неудачи мы бы навсегда залипли в режиме «ошибка». Тест это проверяет.

Правило: **кэшируй только успешные результаты.**

---

## 4. Обработка исключений: узко → широко

### Почему важен порядок `except`

Python проверяет `except`-блоки сверху вниз и **берёт первый подходящий**. Если ловить общее раньше частного, частное никогда не сработает:

```python
# ПЛОХО — конкретные exceptions недостижимы:
except deepl.DeepLException:
    ...
except deepl.AuthorizationException:   # ← никогда сюда не попадём
    ...
```

`AuthorizationException` наследуется от `DeepLException`. Первый блок поймает обоих.

```python
# ПРАВИЛЬНО — узко, потом широко:
except deepl.AuthorizationException:    # узкая ветка с конкретным сообщением
    ...
except deepl.QuotaExceededException:    # узкая ветка с конкретным сообщением
    ...
except deepl.DeepLException as e:       # общая для прочих DeepL-ошибок
    ...
except Exception as e:                  # последний рубеж — что-то совсем неожиданное
    logger.exception(...)               # exception() пишет stack trace в лог
```

### Зачем самый широкий `except Exception` в конце

Спорный момент. Обычно ловить `Exception` — антипаттерн (скрывает баги). Но здесь у нас правило: **переводчик НИКОГДА не падает**. Если в SDK баг или необычная сетевая ошибка — пользователь должен увидеть `[непредвиденная ошибка: ...]`, а не упавшее приложение.

Главное — **залогировать с stack trace** (`logger.exception(...)`), чтобы потом расследовать.

### Иерархия исключений DeepL

```
Exception
└── deepl.DeepLException
    ├── deepl.AuthorizationException     (HTTP 401)
    ├── deepl.QuotaExceededException     (HTTP 456)
    ├── deepl.TooManyRequestsException   (HTTP 429)
    └── deepl.ConnectionException        (сеть)
```

Мы обрабатываем вершины дерева (специфичные сообщения), плюс корень `DeepLException` (для остальных), плюс `Exception` (для всего остального).

---

## 5. pydantic-settings v2: `model_config` вместо `class Config`

В DAY 0 у нас было:
```python
class Settings(BaseSettings):
    ...
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
```

Pydantic v2 ругался deprecation warning'ом. Сегодня починили:
```python
from pydantic_settings import SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    ...
```

`SettingsConfigDict` — это TypedDict с конкретными полями. IDE подскажет валидные ключи. `extra="ignore"` — игнорировать неизвестные переменные в `.env` (по умолчанию pydantic v2 ругается).

**Почему так изменилось:** в v1 настройки клались во вложенный класс — это было «магия». В v2 они стали обычным полем класса с явным типом — меньше магии, больше явности. Тренд в Python вообще: убирать неявную магию.

---

## 6. Тестирование: иерархия фейков

В тестах мы создали **двухслойную имитацию**:

```python
class FakeTextResult:
    """Имитация TextResult из deepl SDK (нужны .text и .detected_source_lang)."""
    ...

class FakeDeepLClient:
    """Имитация deepl.Translator. Отвечает тем, что записано в self.response."""
    def translate_text(self, text, target_lang=None, source_lang=None):
        self.calls.append({...})
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response
```

`FakeDeepLClient` имеет два режима:
- `self.response = FakeTextResult(...)` → возвращает результат
- `self.response = SomeException(...)` → бросает исключение

Это позволило одной фикстурой покрыть **все** сценарии (успех, разные ошибки) — просто меняем `fake_client.response` в начале теста.

Преимущества над `unittest.mock.MagicMock`:
- Явный контракт: видно, какие методы есть и что они возвращают.
- Можно проверять `fake_client.calls` — что именно мы дёрнули.
- Читается как обычный класс — не нужно знать DSL моков.

### Патчим там, где импорт используется

```python
monkeypatch.setattr(translator_module.deepl, "Translator", lambda key: fake)
```

Не `monkeypatch.setattr(deepl, "Translator", ...)`. Хотя в данном случае это эквивалентно (модуль `deepl` один на весь Python-процесс), стиль «патч там, где используется» — надёжнее. Если бы в `translator.py` было `from deepl import Translator`, патч глобального `deepl.Translator` НЕ сработал бы.

(Это правило мы вывели в DAY 1, повторяем — закрепляется.)

---

## 7. Архитектура: разделение ответственности

Сегодня видно, как чисто разделились слои:

```
   pynput (поток слушателя)
        │ хоткей
        ▼
   CaptureService (захват) ──── pyqtSignal (text) ───┐
                                                      ▼
                                            on_captured(text)
                                                      │
                                  ┌───────────────────┴────────────────┐
                                  ▼                                    ▼
                 popup.show_translation("переводим…")   executor.submit(translate)
                                                                       │
                                                              translator.translate(text)
                                                                       │ pyqtSignal(result)
                                                                       ▼
                                                            show_result(result) → popup
```

Каждый компонент знает своё:
- `CaptureService` ничего не знает про переводы.
- `Translator` ничего не знает про Qt.
- `popup` ничего не знает ни про DeepL, ни про потоки.
- `main.py` склеивает всё через сигналы — без жёстких зависимостей.

Это паттерн **«склеивающий главный модуль» (composition root)**. Хорошая архитектура.

---

## Чек-лист понимания DAY 2

- [ ] В каких случаях async реально нужен, а в каких — overkill?
- [ ] Что произойдёт, если не вынести `translator.translate()` в фон?
- [ ] Почему `emit()` из worker-потока безопасен?
- [ ] Почему ключ кэша — кортеж, а не f-строка?
- [ ] Почему ошибки НЕ кэшируются?
- [ ] Что случится, если поменять порядок `except` (общее перед частным)?
- [ ] Чем `SettingsConfigDict` лучше старого `class Config`?
- [ ] В чём разница между `FakeDeepLClient` и `MagicMock`?

Когда что-то непонятно — спрашивай, разберём с примерами в коде.
