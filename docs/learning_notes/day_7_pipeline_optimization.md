# DAY 7 (продолжение) — Оптимизация pipeline: 3 фазы, сигналы, лимит текста

> Сегодня мы разобрались, почему перевод кажется медленным, и починили это — не ускорив DeepL, а **показав результат раньше**. Три темы: **многофазный pipeline**, **замыкания в Python**, **обрезка текста по границе предложения**.

---

## 1. Почему popup «тормозил» — анализ узкого места

### Было (до оптимизации)

```
Ctrl+Shift+Q
    ↓
pipeline_task()
    ├── translator.translate()      ← ~1–3 сек (сеть, DeepL)
    ├── phonetics.transcribe()      ← ~1–2 сек (eSpeak subprocess)
    ├── tts.synthesize(src)         ← ~2–10 сек (edge-tts, возможно чанки)
    └── tts.synthesize(tgt)         ← ~2–10 сек
                ↓
        pipeline_bridge.result_ready → popup показывает перевод
```

**Итого: пользователь ждёт 6–25 секунд до появления перевода.**

Корень проблемы: мы **ждали самый медленный шаг** перед тем, как показать самый нужный результат.

### Стало (3 фазы)

```
Ctrl+Shift+Q
    ↓
pipeline_task()
    ├── Phase 1: translator.translate()     ← ~1–3 сек
    │       └── pipeline_bridge.result_ready ─→ [POPUP ПОЯВЛЯЕТСЯ СРАЗУ]
    │
    ├── Phase 2: phonetics.transcribe()     ← ~1–2 сек (в том же потоке, но popup уже виден)
    │       └── ipa_bridge.ipa_ready ──────────→ [IPA дописывается]
    │
    └── Phase 3: tts.synthesize(src)        ← ~2–10 сек
                 tts.synthesize(tgt)
                 audio_bridge.src_ready ────→ [Кнопка ▶ EN появляется]
                 audio_bridge.tgt_ready ────→ [Кнопка ▶ RU появляется]
```

**Пользователь видит перевод через 1–3 секунды.** Остальное догружается фоном.

---

## 2. Несколько мостов вместо одного

### Старая архитектура: один результат — одно событие

```python
class PipelineResult:
    translation: TranslationResult
    ipa: str
    audio_path_src: Optional[Path]
    audio_path_tgt: Optional[Path]

class PipelineBridge(QObject):
    result_ready = pyqtSignal(object)   # всё сразу
```

Один сигнал означает «всё готово». Пока что-то не готово — ничего не показываем.

### Новая архитектура: каждый результат — свой сигнал

```python
class PipelineBridge(QObject):
    result_ready = pyqtSignal(object)   # перевод готов

class IpaBridge(QObject):
    ipa_ready = pyqtSignal(str)         # IPA готова

class AudioReadyBridge(QObject):
    src_ready = pyqtSignal(object, str) # (Path, label) — аудио оригинала
    tgt_ready = pyqtSignal(object, str) # (Path, label) — аудио перевода
```

**Принцип:** каждый сигнал несёт ровно одно событие. Получатель не знает о других сигналах.

### Подключение в main.py

```python
pipeline_bridge.result_ready.connect(on_result)          # показать перевод
ipa_bridge.ipa_ready.connect(popup.set_ipa)              # добавить IPA
audio_bridge.src_ready.connect(on_src_audio_ready)       # показать кнопку ▶ EN
audio_bridge.tgt_ready.connect(on_tgt_audio_ready)       # показать кнопку ▶ RU
```

Каждый сигнал → свой слот. Чистая схема без условий «а готово ли аудио?».

---

## 3. Замыкания и захват переменных

### Проблема: `pipeline_task` — вложенная функция

```python
def on_captured(text: str) -> None:
    # Обрезаем длинный текст
    translate_text = text[:1500] if len(text) > 1500 else text

    def pipeline_task() -> None:
        # Здесь используем translate_text и text
        translation = translator.translate(translate_text, ...)
        pipeline_bridge.result_ready.emit(
            PipelineResult(..., display_original=text)   # полный оригинал
        )
        audio_path_src = tts.synthesize(translate_text, ...)  # обрезанный
```

`pipeline_task` — **замыкание**: функция, которая помнит переменные из объемлющей области видимости (`text`, `translate_text`, `gen`).

### Когда замыкание захватывает значение?

```python
x = 10

def f():
    print(x)   # замкнуто на переменную x, не на значение 10

x = 20
f()   # выведет 20, не 10!
```

Замыкание захватывает **переменную**, а не её текущее значение. Когда `f()` вызывается позже, оно читает текущее `x`.

В нашем случае это безопасно: `text` и `translate_text` — локальные параметры `on_captured`, они **не меняются** после создания `pipeline_task`. Каждый вызов `on_captured` создаёт новое замыкание с новыми значениями.

### Опасная ситуация в цикле

```python
tasks = []
for i in range(3):
    tasks.append(lambda: print(i))   # все три замкнуты на одну переменную i

for t in tasks:
    t()
# Выведет: 2, 2, 2   ← все ссылаются на i=2 (последнее значение цикла)
```

**Фикс через default argument:**
```python
tasks.append(lambda i=i: print(i))   # i=i захватывает текущее значение
# Выведет: 0, 1, 2   ← правильно
```

Мы уже используем этот паттерн в истории:
```python
lambda checked, e=entry: popup.show_translation(e.original, e.translated)
```

---

## 4. Обрезка текста по границе предложения

### Наивный подход — обрезать по символу

```python
text[:1500]   # режет посередине слова/предложения
```

Результат: «...the main причина состоит в то» — перевод некорректен, предложение незакончено.

### Правильный подход — искать последнюю границу предложения

```python
_TRANSLATE_MAX = 1500

if len(text) > _TRANSLATE_MAX:
    cut = max(
        text.rfind(". ", 0, _TRANSLATE_MAX),
        text.rfind("! ", 0, _TRANSLATE_MAX),
        text.rfind("? ", 0, _TRANSLATE_MAX),
        text.rfind("\n",  0, _TRANSLATE_MAX),
    )
    translate_text = text[:cut + 1] if cut > _TRANSLATE_MAX // 2 else text[:_TRANSLATE_MAX]
```

### Как работает `str.rfind(sub, start, end)`?

```python
text = "Hello world. How are you? Fine!"
text.rfind(". ", 0, 20)   # ищем ". " в тексте[:20]
# "Hello world. How ar"
#             ^--- нашли на позиции 11
```

- `rfind` — **r**ight find — ищет с конца строки (справа), но внутри диапазона `[start, end)`
- Возвращает позицию **первого символа** найденного вхождения, или `-1` если не найдено

### Защита от несчастного случая

```python
cut > _TRANSLATE_MAX // 2
```

Если граница предложения нашлась в первых 750 символах — обрезаем там, получаем слишком короткий текст. В этом случае просто берём `text[:_TRANSLATE_MAX]` — лучше чуть некрасиво, чем слишком мало.

---

## 5. `display_original` — правильный оригинал в popup

### Проблема

`translator.translate(translate_text, ...)` возвращает `TranslationResult`, где `source_text = translate_text` (обрезанный). Но мы хотим показать пользователю **полный** оригинал.

### Решение — поле с дефолтным значением

```python
class PipelineResult:
    def __init__(
        self,
        translation: TranslationResult,
        ipa: str,
        audio_path_src: Optional[Path],
        audio_path_tgt: Optional[Path],
        display_original: str = "",          # ← новое поле
    ) -> None:
        self.translation = translation
        ...
        self.display_original = display_original or translation.source_text
        #                       ↑ если не передали — используем source_text как раньше
```

Логика `or`: если `display_original = ""` (falsy), берём `translation.source_text`. Обратная совместимость без `if`.

В pipeline_task передаём полный `text`:
```python
pipeline_bridge.result_ready.emit(
    PipelineResult(
        translation=translation,
        ipa="",
        audio_path_src=None,
        audio_path_tgt=None,
        display_original=text,   # ← полный оригинал, не translate_text
    )
)
```

---

## 6. `popup.set_ipa()` — обновление после показа

### Метод для отложенного обновления

```python
def set_ipa(self, ipa: str) -> None:
    """Обновляет IPA-транскрипцию после того, как уже показан перевод."""
    if ipa:
        self._label_ipa.setText(ipa)
        self._label_ipa.setVisible(True)
```

Простой метод: если IPA не пустая — показываем. Никакой перерисовки всего popup, только один `QLabel`.

### Почему не обновить через `show_translation`?

`show_translation` перезаписывает весь перевод, прячет кнопки, сбрасывает скролл. Это было бы деструктивно — к моменту готовности IPA в popup уже могут быть нажаты кнопки, показаны кнопки аудио. Отдельный метод обновляет только то, что нужно.

---

## Итоговая схема сигналов

```
Worker thread                          Main thread (Qt)
─────────────────────────────────────────────────────────
translate()
    │
    ├── pipeline_bridge.result_ready ──→ on_result()
    │                                       └─→ popup.show_translation()
    │
phonetics.transcribe()
    │
    ├── ipa_bridge.ipa_ready ──────────→ popup.set_ipa()
    │
tts.synthesize(src)
    │
    ├── audio_bridge.src_ready ────────→ on_src_audio_ready()
    │                                       └─→ popup.show_src_button()
    │
tts.synthesize(tgt)
    │
    └── audio_bridge.tgt_ready ────────→ on_tgt_audio_ready()
                                            └─→ popup.show_tgt_button()
```

---

## Чек-лист понимания DAY 7 (продолжение)

- [ ] Почему показ перевода до TTS ускоряет воспринимаемую скорость?
- [ ] Что такое замыкание и что оно захватывает — переменную или значение?
- [ ] Чем `rfind(sub, 0, N)` отличается от `find(sub, 0, N)`?
- [ ] Зачем `display_original = "" ` со значением по умолчанию, а не обязательный аргумент?
- [ ] Почему `set_ipa()` — отдельный метод, а не вызов `show_translation()` заново?
- [ ] Что произойдёт с кнопками аудио если пользователь нажал хоткей дважды быстро?
