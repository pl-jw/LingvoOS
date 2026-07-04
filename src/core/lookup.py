"""
Определение языка и поиск английских слов в Free Dictionary API.

Используется вкладкой ручного перевода:
  - detect_lang(text) → ISO-код языка
  - lookup_english(word) → POS + определение + пример
"""
import json
import urllib.request
from typing import Optional


def _looks_like_code(text: str) -> bool:
    """True для технических строк (snake_case, camelCase, URL), которые не являются языком."""
    words = text.strip().split()
    if not words:
        return True
    if any(w.startswith(("http", "www", "://", "//")) for w in words):
        return True
    if len(words) == 1:
        w = words[0]
        if "_" in w:                                           # snake_case
            return True
        if any(c.isupper() for c in w[1:]) and any(c.islower() for c in w):
            return True                                        # camelCase
    return False


def detect_lang(text: str) -> str:
    """Возвращает ISO-код языка (en, ru, de, …) или '?' при ошибке/неуверенности."""
    if _looks_like_code(text):
        return "?"
    try:
        from langdetect import detect_langs
        results = detect_langs(text.strip())
        if not results or results[0].prob < 0.75:
            return "?"
        return str(results[0].lang)
    except Exception:
        return "?"


_LANG_NAMES: dict[str, str] = {
    "en": "Английский", "ru": "Русский", "de": "Немецкий",
    "fr": "Французский", "es": "Испанский", "it": "Итальянский",
    "zh-cn": "Китайский", "zh-tw": "Китайский (традиц.)", "ja": "Японский",
    "ko": "Корейский", "pl": "Польский", "nl": "Нидерландский",
    "pt": "Португальский", "tr": "Турецкий", "uk": "Украинский",
    "ar": "Арабский", "cs": "Чешский", "sv": "Шведский",
}

_POS_RU: dict[str, str] = {
    "noun": "существительное", "verb": "глагол",
    "adjective": "прилагательное", "adverb": "наречие",
    "pronoun": "местоимение", "preposition": "предлог",
    "conjunction": "союз", "interjection": "восклицание",
    "article": "артикль", "exclamation": "восклицание",
    "abbreviation": "аббревиатура", "numeral": "числительное",
    "particle": "частица", "determiner": "определитель",
}


def lang_name(code: str) -> str:
    """Возвращает русское название языка по ISO-коду."""
    if code == "?":
        return "Не определён"
    return _LANG_NAMES.get(code, code.upper())


def lookup_english(word: str) -> Optional[dict]:
    """Ищет слово в Free Dictionary API (только английский).

    Возвращает dict с ключами:
        pos        — часть речи по-английски ("verb", "noun", …)
        pos_ru     — часть речи по-русски ("глагол", "существительное", …)
        definition — краткое определение на английском
        example    — пример предложения (может быть пустым)
        phonetic   — транскрипция (/ˈwɜːrd/)

    Возвращает None, если слово не найдено или запрос не удался.
    """
    if not word:
        return None

    # Берём первое слово, убираем знаки препинания
    first = word.strip().lower().split()[0].rstrip(".,!?;:")
    if not first.isalpha():
        return None

    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{first}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LingvoOS/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())

        if not isinstance(data, list) or not data:
            return None

        entry = data[0]
        meanings = entry.get("meanings", [])
        if not meanings:
            return None

        meaning = meanings[0]
        pos = meaning.get("partOfSpeech", "")
        definitions = meaning.get("definitions", [])
        if not definitions:
            return None

        definition = definitions[0].get("definition", "")
        example = ""
        for defn in definitions:
            example = defn.get("example", "")
            if example:
                break

        # Ищем транскрипцию
        phonetic = entry.get("phonetic", "")
        if not phonetic:
            for ph in entry.get("phonetics", []):
                phonetic = ph.get("text", "")
                if phonetic:
                    break

        return {
            "pos": pos,
            "pos_ru": _POS_RU.get(pos, pos),
            "definition": definition,
            "example": example,
            "phonetic": phonetic,
        }
    except Exception:
        return None
