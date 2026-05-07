# DAY 10 — Диалог настройки шрифтов

> Сегодня добавили полноценный диалог настройки шрифтов для popup: семейство, размер, начертание и цвет для обоих текстов. Три темы: **строгая проверка типов в dataclass**, **QComboBox с userData**, **динамические атрибуты через setattr/getattr**.

---

## 1. Строгая проверка типов при загрузке настроек

### Проблема

`AppSettings.load()` читает JSON и должен отбросить значения неверного типа. Например, если в файле оказался `{"target_lang": 123}` — это должно игнорироваться.

Первая версия использовала `isinstance(v, str)` — работала только для строк. После добавления `int` и `bool` полей понадобилось расширить проверку.

### isinstance vs type()

```python
# isinstance — учитывает наследование
isinstance(True, int)   # True  ← bool — подкласс int!
isinstance(True, bool)  # True

# type() — точное сравнение, без наследования
type(True) is int   # False
type(True) is bool  # True
type(13)   is int   # True
type(13)   is bool  # False
```

**Ловушка `isinstance`:** если поле `orig_font_size: int` и JSON содержит `true` (JSON-булев), `isinstance(True, int)` вернёт `True` и `True` попадёт в числовое поле. С `type(v) is f.type` это невозможно.

### Решение через dataclasses.fields()

```python
from dataclasses import fields as dc_fields

known = {
    f.name: data[f.name]
    for f in dc_fields(cls)
    if f.name in data and type(data[f.name]) is f.type
}
```

`dc_fields(cls)` возвращает кортеж `Field`-объектов. Каждый `Field` имеет атрибут `.type` — фактический тип поля (`str`, `int`, `bool`). Проверяем `type(значение) is тип_поля` — строго и безопасно.

---

## 2. QComboBox с userData — видимое и скрытое значение

### Проблема

Нужно показать пользователю «Обычный / Жирный / Курсив», а в коде работать со значениями `"normal" / "bold" / "italic"`.

### addItem + itemData

```python
style_combo = QComboBox()
for val, label in [("normal", "Обычный"), ("bold", "Жирный"), ("italic", "Курсив")]:
    style_combo.addItem(label, val)   # label — видимый текст, val — скрытые данные
```

Чтение:
```python
selected_val = style_combo.currentData()   # "normal" / "bold" / "italic"
```

Установка по значению (при загрузке настроек):
```python
for i in range(style_combo.count()):
    if style_combo.itemData(i) == current_value:
        style_combo.setCurrentIndex(i)
        break
```

**Принцип:** `userData` — это любой Python-объект, привязанный к пункту. UI показывает `label`, код работает с `userData`. Разделение представления и логики.

---

## 3. Динамические атрибуты: setattr / getattr

### Проблема

В `_make_group()` один метод создаёт виджеты и для «orig», и для «trans» блоков. Нужно сохранить ссылки на виджеты в атрибуты с разными именами.

### setattr / getattr

```python
def _make_group(self, title, prefix, settings):
    ...
    setattr(self, f"_{prefix}_style_combo", style_combo)
    setattr(self, f"_{prefix}_spin",        spin)
```

После вызова для `prefix="orig"` у объекта появятся:
- `self._orig_style_combo`
- `self._orig_spin`

После вызова для `prefix="trans"`:
- `self._trans_style_combo`
- `self._trans_spin`

Читаем обратно:
```python
def apply_to(self, settings):
    settings.orig_font_style  = self._orig_style_combo.currentData()
    settings.trans_font_style = self._trans_style_combo.currentData()
    settings.orig_font_size   = self._orig_spin.value()
```

**Когда использовать:** когда имена атрибутов формируются программно (шаблон с префиксом). Альтернатива — `dict`, но `dict` неудобен когда атрибутов мало и их имена известны заранее.

---

## 4. Импорт внутри метода — обход циклических зависимостей

### Проблема

`font_settings_dialog.py` нужен доступ к `_THEMES` из `popup.py`. Если добавить `from src.ui.popup import _THEMES` на уровне модуля — это создаёт риск кругового импорта при расширении проекта.

### Решение: импорт внутри функции

```python
class FontSettingsDialog(QDialog):
    def __init__(self, settings, theme="dark", parent=None):
        ...
        from src.ui.popup import _THEMES   # импорт внутри метода
        c = _THEMES.get(theme, _THEMES["dark"])
```

Импорт внутри функции выполняется только при вызове. Python кэширует модули в `sys.modules`, поэтому повторные вызовы не перечитывают файл — производительность не страдает. Этот паттерн стандартен для разрыва циклических зависимостей.

---

## 5. Применение CSS-шрифта через stylesheet

Вместо `setFont(QFont(...))` используем CSS-свойства в `setStyleSheet()`:

```python
self._label_original.setStyleSheet(
    f"color: {orig_color}; "
    f"font-size: {self._orig_font_size}px; "
    f"font-weight: {orig_weight}; "   # "bold" или "normal"
    f"font-style: {orig_italic}; "    # "italic" или "normal"
    f"font-family: '{self._orig_font_family}';"
)
```

Вычисление `weight` и `italic` из единственной строки стиля:

```python
orig_weight = "bold"   if self._orig_font_style == "bold"   else "normal"
orig_italic = "italic" if self._orig_font_style == "italic" else "normal"
```

**Почему не `setFont`:** `setFont` и `setStyleSheet` с font-свойствами конкурируют друг с другом в Qt. Если смешать — поведение непредсказуемо. Лучше использовать только один способ.

---

## Чек-лист понимания DAY 10

- [ ] Почему `type(True) is int` возвращает `False`?
- [ ] Чем `dc_fields(cls)` полезнее ручного перечисления полей?
- [ ] Как в `QComboBox` хранить скрытое значение рядом с видимым текстом?
- [ ] Зачем `setattr(self, f"_{prefix}_combo", widget)` вместо прямого присваивания?
- [ ] Почему импорт внутри метода не замедляет код при повторных вызовах?
- [ ] Что произойдёт если использовать `setFont()` и `setStyleSheet(font-size:...)` одновременно?
