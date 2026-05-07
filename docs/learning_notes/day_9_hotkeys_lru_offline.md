# DAY 9 — Хоткей на лету, LRU-кэш, обработка offline

> Сегодня добавили три полезных улучшения: смена хоткея без перезапуска приложения, LRU-кэш переводов, и понятное сообщение при отсутствии интернета. Три темы: **горячий рестарт сервиса**, **OrderedDict как LRU**, **анализ сетевых ошибок**.

---

## 1. Горячий рестарт CaptureService

### Проблема

`CaptureService` запускается один раз при старте. Если пользователь хочет сменить хоткей — нужно остановить старый слушатель и запустить новый с другим хоткеем.

### Паттерн: list как мутируемая переменная в замыкании

```python
_capture: list[CaptureService] = []

def _start_capture(hotkey: str) -> None:
    if _capture:
        _capture[0].stop()
        _capture.clear()
    c = CaptureService(hotkey=hotkey)
    c.on_capture(capture_bridge.text_captured.emit)
    c.start()
    _capture.append(c)
    logger.info(f"Listening for hotkey: {hotkey}")
```

**Почему `list`, а не просто переменная?**

В Python замыкание читает переменную по имени. Присваивание `_capture = new_value` внутри вложенной функции создаёт **локальную** переменную вместо изменения внешней — если не написать `nonlocal _capture`.

`list` обходит это: мы не переприсваиваем `_capture`, мы **мутируем** объект (`.clear()`, `.append()`). Объект один и тот же, поэтому `nonlocal` не нужен.

```python
# НЕВЕРНО: создаёт локальную переменную
def _start_capture(hotkey):
    _capture = CaptureService(hotkey)  # ← новая локальная _capture!

# ВЕРНО через list:
def _start_capture(hotkey):
    _capture.clear()           # мутируем список — nonlocal не нужен
    _capture.append(new_svc)   # мутируем список
```

### Подменю хоткея в трее

Точно такой же паттерн, как для языка/голоса/темы:

```python
hotkey_menu  = tray_menu.addMenu("Хоткей")
hotkey_group = QActionGroup(hotkey_menu)
hotkey_group.setExclusive(True)
for hk_id, hk_label in HOTKEYS:
    act = hotkey_menu.addAction(hk_label)
    act.setCheckable(True)
    act.setChecked(hk_id == app_settings.hotkey)
    act.setData(hk_id)
    hotkey_group.addAction(act)

def on_hotkey_changed(action) -> None:
    app_settings.hotkey = action.data()
    app_settings.save()
    _start_capture(app_settings.hotkey)

hotkey_group.triggered.connect(on_hotkey_changed)
```

`QActionGroup.setExclusive(True)` — только один пункт может быть отмечен одновременно. Qt снимает галочку с предыдущего автоматически.

---

## 2. LRU-кэш через OrderedDict

### Зачем кэш?

Переводчик обращается к DeepL по сети. Если пользователь переводит один и тот же текст несколько раз — незачем тратить запросы к API (у DeepL лимит 500k символов в месяц).

### Проблема с обычным dict

```python
self._cache: dict[CacheKey, TranslationResult] = {}
```

`dict` растёт бесконечно. Приложение работает часами — память накапливается.

### OrderedDict + LRU

`OrderedDict` сохраняет порядок добавления. Самая старая запись — в начале, самая новая — в конце.

```python
from collections import OrderedDict

self._cache: OrderedDict[CacheKey, TranslationResult] = OrderedDict()
_CACHE_MAX = 200

# Перед записью:
if len(self._cache) >= _CACHE_MAX:
    self._cache.popitem(last=False)   # выбросить самую старую
self._cache[cache_key] = result
```

`popitem(last=False)` — удаляет и возвращает **первый** (самый старый) элемент.  
`popitem(last=True)` — удаляет **последний** (самый новый) — нам не нужно.

### Сравнение с functools.lru_cache

| | `OrderedDict` вручную | `functools.lru_cache` |
|---|---|---|
| Гибкость ключа | любой hashable | только аргументы функции |
| Инвалидация | `del cache[key]` | `func.cache_clear()` |
| Статистика | — | `func.cache_info()` |
| Подходит для методов класса | да | с оговорками (self в кэше) |
| Код | 5 строк | одна строка `@lru_cache` |

Для нашего случая `OrderedDict` лучше: ключ составной `(text, target_lang, source_lang)` и кэш привязан к объекту `Translator`, а не к глобальной функции.

---

## 3. Анализ сетевых ошибок DeepL

### Проблема

DeepL SDK бросает `deepl.DeepLException` для всех ошибок подключения. Сообщение технически точное, но для пользователя непонятное:

```
Connection error: HTTPSConnectionPool(host='api-free.deepl.com', port=443): Max retries...
```

### Решение: keyword detection

```python
except deepl.DeepLException as e:
    msg = str(e).lower()
    if any(w in msg for w in ("connection", "timeout", "network", "refused", "unreachable")):
        return self._error_result(text, target_lang, source_lang,
                                  "[нет интернета — проверьте подключение]")
    # другие DeepL ошибки — обычная обработка
    return self._error_result(text, target_lang, source_lang, f"[ошибка DeepL: {e}]")
```

`any(w in msg for w in (...))` — элегантный способ проверить «содержит ли строка хотя бы одно из слов». Эквивалентно:

```python
if "connection" in msg or "timeout" in msg or "network" in msg or ...:
```

### Иерархия исключений DeepL

```
Exception
└── deepl.DeepLException        ← базовый класс
    ├── deepl.AuthorizationException  ← неверный ключ
    ├── deepl.QuotaExceededException  ← лимит исчерпан
    └── (остальные сетевые ошибки)    ← нет интернета, таймаут
```

Порядок `except` важен: более конкретные классы — выше, иначе базовый перехватит их раньше.

---

## 4. Счётчик переводов в tooltip

Простая техника отслеживания статистики сессии:

```python
_session_count: list[int] = [0]   # list для мутации в замыкании

def on_result(result: PipelineResult) -> None:
    ...
    if not trans.is_error:
        _session_count[0] += 1
        tray.setToolTip(f"LingvoOS — переведено: {_session_count[0]}")
```

`list[int]` вместо `int` — снова тот же приём: мутируем объект вместо переприсваивания.

Пользователь сразу видит в трее сколько текстов он перевёл за сессию.

---

## Чек-лист понимания DAY 9

- [ ] Почему `_capture: list[CaptureService]` вместо `_capture: CaptureService`?
- [ ] Что происходит если написать `_capture = new_service` внутри вложенной функции?
- [ ] Что делает `popitem(last=False)` у `OrderedDict`?
- [ ] Когда лучше `OrderedDict` вместо `functools.lru_cache`?
- [ ] Почему `AuthorizationException` ловим раньше `DeepLException`?
- [ ] Что делает `any(w in msg for w in (...))`?
