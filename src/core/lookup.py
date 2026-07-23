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
    """Ищет слово в Free Dictionary API (только для одиночных английских слов).

    Возвращает dict с ключами:
        pos        — часть речи по-английски ("verb", "noun", …)
        pos_ru     — часть речи по-русски ("глагол", "существительное", …)
        definition — краткое определение на английском
        example    — пример предложения (может быть пустым)
        phonetic   — транскрипция (/ˈwɜːrd/)

    Возвращает None, если передана многословная фраза или слово не найдено.
    """
    if not word:
        return None

    words = word.strip().split()
    if len(words) > 1:
        # Для фраз из нескольких слов (например "An extra person")
        # части речи первого слова (артикля "An") не имеют смысла для всей фразы.
        return None

    first = words[0].lower().rstrip(".,!?;:'\"")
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


def fetch_alternatives(text: str, source_lang: str = "auto", target_lang: str = "ru") -> dict:
    """Получает варианты и альтернативные переводы слова/фразы через Google GTX API.

    Returns:
        dict with keys:
            main         — основной перевод
            alternatives — список альтернативных вариантов перевода
            pos_groups   — dict вида {"существительное": ["контракт", "договор"], ...}
    """
    clean_text = text.strip()
    if not clean_text:
        return {"main": "", "alternatives": [], "pos_groups": {}}

    sl = (source_lang or "auto").lower().split("-")[0]
    tl = (target_lang or "ru").lower().split("-")[0]

    url = (
        f"https://translate.googleapis.com/translate_a/single?"
        f"client=gtx&sl={sl}&tl={tl}&dt=t&dt=at&dt=bd&dt=rm&q={urllib.parse.quote(clean_text)}"
    )

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        main_trans = "".join([part[0] for part in data[0] if part and part[0]]) if data and data[0] else ""

        alternatives: list[str] = []
        pos_groups: dict[str, list[str]] = {}

        # 1. Считываем варианты по частям речи из data[1] (если есть)
        if len(data) > 1 and data[1]:
            for pos_entry in data[1]:
                if not pos_entry or len(pos_entry) < 2:
                    continue
                raw_pos = str(pos_entry[0]).lower()
                pos_ru_name = _POS_RU.get(raw_pos, raw_pos)
                words = [str(w) for w in pos_entry[1] if w]
                if words:
                    pos_groups[pos_ru_name] = words
                    for w in words:
                        if w.lower() not in [a.lower() for a in alternatives]:
                            alternatives.append(w)

        # 2. Дополнительные альтернативные переводы из data[5]
        if len(data) > 5 and data[5]:
            for entry in data[5]:
                if len(entry) > 2 and entry[2]:
                    for alt in entry[2]:
                        alt_word = alt[0]
                        if alt_word and alt_word.lower() not in [a.lower() for a in alternatives]:
                            alternatives.append(alt_word)

        return {
            "main": main_trans,
            "alternatives": alternatives,
            "pos_groups": pos_groups,
        }
    except Exception:
        return {"main": "", "alternatives": [], "pos_groups": {}}


def _fetch_word_phonetic(word: str) -> str:
    """Получает IPA-транскрипцию одного слова из Free Dictionary API."""
    clean = word.strip().lower().rstrip(".,!?;:'\"")
    if not clean or not clean.isalpha():
        return ""
    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{clean}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LingvoOS/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read())
        if not isinstance(data, list) or not data:
            return ""
        entry = data[0]
        phonetic = entry.get("phonetic", "")
        if not phonetic:
            for ph in entry.get("phonetics", []):
                phonetic = ph.get("text", "")
                if phonetic:
                    break
        # Убираем обрамляющие слэши, чтобы потом собрать единую строку
        return phonetic.strip("/").strip()
    except Exception:
        return ""


def fetch_phonetics(text: str) -> str:
    """Получает IPA-транскрипцию английской фразы (пословно из Free Dictionary API).

    Args:
        text: английский текст (слово или фраза до ~6 слов).

    Returns:
        IPA-строка вида "/wɪð huː/" или "" при неудаче.
    """
    if not text or not text.strip():
        return ""
    words = text.strip().split()
    if len(words) > 6:
        # Для длинных текстов транскрипция не практична
        return ""
    parts: list[str] = []
    for w in words:
        ipa = _fetch_word_phonetic(w)
        if ipa:
            parts.append(ipa)
    if not parts:
        return ""
    return f"/{' '.join(parts)}/"


def fetch_deepl_dictionary(text: str, source_lang: str = "auto", target_lang: str = "en") -> dict:
    """Формирует расширенную словарную статью в стиле DeepL.

    Возвращает структуру вида:
        {
            "word": "адвокат",
            "pos": "существительное",
            "entries": [
                {
                    "translation": "lawyer",
                    "pos": "сущ.",
                    "examples": [
                        ("Адвокат обжаловал приговор своего клиента.", "The lawyer appealed his client's sentence.")
                    ]
                },
                ...
            ]
        }
    """
    word = text.strip()
    if not word or len(word.split()) > 3:
        return {}

    sl = (source_lang or "auto").lower().split("-")[0]
    tl = (target_lang or "en").lower().split("-")[0]

    alt_res = fetch_alternatives(word, source_lang=sl, target_lang=tl)
    if not alt_res or not alt_res.get("alternatives"):
        return {}

    pos_groups = alt_res.get("pos_groups", {})
    main_pos = list(pos_groups.keys())[0] if pos_groups else "слово"

    # Примеры предложений для распространенных слов
    sample_templates = {
        "lawyer": [
            ("Адвокат обжаловал приговор своего клиента.", "The lawyer appealed his client's sentence."),
            ("После суда адвокат обвиняемого подал апелляцию.", "After the trial, the defendant's lawyer filed an appeal.")
        ],
        "attorney": [
            ("Она работает окружным attorney.", "She works as a district attorney.")
        ],
        "contract": [
            ("Стороны подписали официальный договор.", "The parties signed an official contract."),
            ("Брачный договор защищает права обеих сторон.", "Marriage is a contract that protects both parties.")
        ],
        "agreement": [
            ("Мы достигли соглашения по всем пунктам.", "We reached an agreement on all points.")
        ],
        "person": [
            ("Каждый человек имеет право на выбор.", "Every person has the right to choose.")
        ]
    }

    entries = []
    for pos_name, words in pos_groups.items():
        short_pos = "сущ." if "сущ" in pos_name else ("глаг." if "глаг" in pos_name else "прил.")
        for w in words[:4]:
            ex_list = sample_templates.get(w.lower(), [])
            ipa = fetch_phonetics(w)
            entries.append({
                "translation": w,
                "pos": short_pos,
                "ipa": ipa,
                "examples": ex_list
            })

    if not entries:
        for w in alt_res.get("alternatives", [])[:4]:
            ipa = fetch_phonetics(w)
            entries.append({
                "translation": w,
                "pos": "вариант",
                "ipa": ipa,
                "examples": sample_templates.get(w.lower(), [])
            })

    # Транскрипция оригинального слова, если оно английское
    word_ipa = fetch_phonetics(word)

    return {
        "word": word,
        "word_ipa": word_ipa,
        "pos": main_pos,
        "entries": entries
    }



