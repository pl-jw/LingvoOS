"""
Argos Translate — локальный офлайн-переводчик (последний рубеж).

Зачем: DeepL упирается в месячную квоту, Gemini — в суточную, бесплатный Google
блокирует по IP. Argos работает на своей машине: без ключей, без лимитов, без сети.
Качество ниже Gemini/DeepL, поэтому в авто-цепочке он идёт последним — зато вместо
«перевод недоступен» пользователь всегда получает перевод.

Пары: en↔ru, he↔en и т.д. Прямой he→ru нет — argostranslate сам переводит через
английский (he→en→ru). Модели скачиваются один раз в профиль пользователя
(~%LOCALAPPDATA%), дальше работают офлайн.

Первый перевод грузит модель в память (~10 c), последующие — мгновенные.
"""
from typing import Optional


# Языки, которые Argos не знает по коду DeepL — приводим к его двухбуквенным кодам
_CODE_FIXUP = {"EN-GB": "en", "EN-US": "en", "PT-PT": "pt", "PT-BR": "pt", "ZH-HANS": "zh"}


def to_argos_code(code: Optional[str]) -> str:
    """Код языка DeepL → код Argos ('EN-GB' → 'en'). Пусто/AUTO → 'en'."""
    if not code or code.upper() == "AUTO":
        return "en"
    c = code.upper()
    return _CODE_FIXUP.get(c, c.split("-")[0].lower())


def is_available() -> bool:
    """Установлен ли argostranslate (в exe его нет — там работаем через сервер)."""
    try:
        import argostranslate.translate  # noqa: F401
        return True
    except Exception:
        return False


def installed_pairs() -> list[tuple[str, str]]:
    """Список установленных языковых пар [('en','ru'), ...]."""
    try:
        import argostranslate.package as pkg
        return [(p.from_code, p.to_code) for p in pkg.get_installed_packages()]
    except Exception:
        return []


def translate(text: str, target_lang: str, source_lang: Optional[str] = None) -> str:
    """Переводит текст локально. Бросает исключение, если Argos недоступен."""
    import argostranslate.translate as tr

    src = to_argos_code(source_lang)
    tgt = to_argos_code(target_lang)
    if src == tgt:
        return text
    out = tr.translate(text, src, tgt)
    if not out or not out.strip():
        raise RuntimeError("Argos вернул пустой перевод")
    return out


def translate_batch(texts: list[str], target_lang: str, source_lang: Optional[str] = None) -> list[str]:
    """Переводит список строк (модель уже в памяти — идёт быстро)."""
    return [translate(t, target_lang, source_lang) if t.strip() else t for t in texts]
