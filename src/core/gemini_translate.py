"""
Перевод через Google Gemini API (бесплатный tier, ключ из Google AI Studio).

Используется как запасной движок, когда DeepL исчерпан, и как основной для иврита
(качество выше Google, плюс LLM понимает глоссарий: «Яхве → Иегова»).

Батч: переводим список строк ОДНИМ запросом (важно из-за лимита ~1500 запросов/день).
Просим Gemini вернуть JSON-массив той же длины и порядка — это надёжнее построчной
склейки. При любом сбое/несовпадении длины бросаем исключение: вызывающий код
уходит на следующий движок (Google).

Без зависимостей от Qt/deepl — чистые функции, тестируются мокингом requests.
"""
import json
import re
import sys
import time
from pathlib import Path
from typing import Optional

import requests
from loguru import logger

# Модели по приоритету. Бесплатный тариф считает квоту ОТДЕЛЬНО для каждой модели,
# причём у «больших» flash она крошечная (gemini-3.6-flash — всего 20 запросов в сутки),
# а у lite-моделей заметно щедрее. Поэтому основной рабочей ставим lite, а при 429
# (дневная квота кончилась) автоматически переходим к следующей модели списка.
GEMINI_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]


def _endpoint(model: str) -> str:
    return f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


_KEY_IN_URL_RE = re.compile(r"([?&]key=)[^&\s'\"]+")


def scrub_secrets(text: str, api_key: str = "") -> str:
    """Вырезает API-ключ из произвольного текста перед записью в лог.

    Сетевые исключения requests содержат полный URL запроса; если ключ был в
    query-строке — он оказывался в лог-файле. Чистим и `key=…`, и сам ключ."""
    text = _KEY_IN_URL_RE.sub(r"\1***", text)
    if api_key:
        text = text.replace(api_key, "***")
    return text



# DeepL-коды → английские названия для промпта
_LANG_NAMES = {
    "RU": "Russian", "EN": "English", "EN-GB": "English", "EN-US": "English",
    "DE": "German", "FR": "French", "ES": "Spanish", "IT": "Italian",
    "PL": "Polish", "UK": "Ukrainian", "ZH": "Chinese", "JA": "Japanese",
    "KO": "Korean", "TR": "Turkish", "NL": "Dutch", "PT": "Portuguese",
    "PT-PT": "Portuguese", "PT-BR": "Portuguese", "CS": "Czech", "SV": "Swedish",
    "AR": "Arabic", "HE": "Hebrew",
}


def _lang_name(code: Optional[str]) -> str:
    if not code:
        return "Russian"
    return _LANG_NAMES.get(code.upper(), code.upper())


def _glossary_file() -> Path:
    """glossary.txt: рядом с exe (можно править) → в бандле exe → в корне проекта (dev)."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "dubbing_work" / "glossary.txt")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "dubbing_work" / "glossary.txt")
    candidates.append(Path(__file__).resolve().parents[2] / "dubbing_work" / "glossary.txt")
    for c in candidates:
        if c.exists():
            return c
    return candidates[-1]


def load_glossary_pairs() -> list[tuple[str, str]]:
    """Пары «оригинал → как писать по-русски» для промпта Gemini. Берём обе формы
    строк глоссария: «иврит — русский» (через тире — рендеринг имён/терминов) и
    «неправильно => правильно» (исправление). Комментарии (#) пропускаем."""
    path = _glossary_file()
    if not path.exists():
        return []
    pairs: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s*=>\s*|\s*—\s*|\s*=\s*", line, maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            pairs.append((parts[0].strip(), parts[1].strip()))
    return pairs


def _retry_delay_seconds(resp) -> float:
    """Сколько ждать по подсказке Google (RetryInfo.retryDelay, напр. '22s')."""
    try:
        for det in resp.json().get("error", {}).get("details", []):
            delay = det.get("retryDelay")
            if delay:
                return min(float(str(delay).rstrip("s")), 30.0)
    except Exception:
        pass
    return 0.0


def _request_with_model_fallback(body: dict, api_key: str, timeout: int) -> dict:
    """Шлёт запрос, перебирая модели: 429 (кончилась суточная квота модели) —
    переходим к следующей; короткий лимит частоты пережидаем по подсказке Google.
    Бросает последнюю ошибку, если ни одна модель не ответила."""
    last_error: Optional[Exception] = None
    for model in GEMINI_MODELS:
        for attempt in range(2):
            try:
                # Ключ — только в заголовке. В query-строке он попадал бы в текст
                # сетевых исключений requests, а оттуда — в лог-файл.
                resp = requests.post(
                    _endpoint(model), headers={"x-goog-api-key": api_key},
                    json=body, timeout=timeout,
                )
            except Exception as e:          # сеть недоступна — дальше пробовать смысла нет
                raise RuntimeError(
                    f"Gemini: нет соединения: {scrub_secrets(str(e), api_key)}"
                ) from None
            if resp.status_code == 200:
                logger.debug(f"Gemini: ответила модель {model}")
                return resp.json()
            if resp.status_code == 429:
                wait = _retry_delay_seconds(resp)
                # Короткая пауза = лимит частоты, ждём и повторяем; иначе — суточная квота.
                if wait and wait <= 10 and attempt == 0:
                    time.sleep(wait)
                    continue
                logger.warning(f"Gemini: модель {model} исчерпана (429) — пробуем следующую")
                last_error = RuntimeError(f"{model}: лимит запросов исчерпан")
                break
            if resp.status_code in (500, 502, 503, 504) and attempt == 0:
                time.sleep(1.5)
                continue
            last_error = RuntimeError(f"{model}: HTTP {resp.status_code}")
            break
    raise last_error or RuntimeError("Gemini: ни одна модель не ответила")


def translate_batch(
    texts: list[str],
    target_lang: str,
    api_key: str,
    glossary_pairs: Optional[list[tuple[str, str]]] = None,
    timeout: int = 30,
) -> list[str]:
    """Переводит список строк на target_lang одним запросом к Gemini.
    Возвращает список переводов той же длины. Бросает исключение при сбое."""
    if not texts:
        return []
    if not api_key:
        raise ValueError("Gemini: не задан API-ключ")

    target = _lang_name(target_lang)
    prompt = (
        f"You are a professional translator. Translate each string in the JSON array "
        f"below into {target}. Return ONLY a JSON array of the translations, with the "
        f"same length and order, and no extra text or explanations."
        f"{_glossary_block(glossary_pairs)}\n\n"
        f"Input JSON array:\n{json.dumps(texts, ensure_ascii=False)}"
    )
    result = _ask_for_list(prompt, len(texts), api_key, timeout)
    logger.info(f"Gemini: переведено {len(texts)} строк → {target}")
    return result


def translate_speech(
    sentences: list[str],
    target_lang: str,
    api_key: str,
    glossary_pairs: Optional[list[tuple[str, str]]] = None,
    context: Optional[list[str]] = None,
    timeout: int = 15,
) -> list[str]:
    """Перевод законченных предложений живой речи (живые субтитры).

    В отличие от translate_batch модель знает, что это расшифровка речи: слово
    бывает ослышано, а ссылка на стих искажена. Предыдущие предложения (context)
    она видит для связности, но заново их не переводит. Бросает исключение при сбое."""
    if not sentences:
        return []
    if not api_key:
        raise ValueError("Gemini: не задан API-ключ")

    target = _lang_name(target_lang)
    context_block = ""
    if context:
        context_block = ("\nPreceding sentences, for context only (do not translate them):\n"
                         f"{json.dumps(context, ensure_ascii=False)}\n")
    prompt = (
        f"You are a professional subtitle translator. The strings below are consecutive "
        f"sentences of an automatic speech-recognition transcript of live speech, so a word "
        f"may be misheard or a Bible reference garbled: translate what the speaker most "
        f"likely said, as natural {target} with normal word order. Write Bible references "
        f"in the usual {target} form, e.g. «Иисус Навин 1:16» in Russian. "
        f"Return ONLY a JSON array of the translations, with the same length and order."
        f"{_glossary_block(glossary_pairs)}\n{context_block}\n"
        f"Input JSON array:\n{json.dumps(sentences, ensure_ascii=False)}"
    )
    return _ask_for_list(prompt, len(sentences), api_key, timeout)


def _glossary_block(glossary_pairs: Optional[list[tuple[str, str]]]) -> str:
    if not glossary_pairs:
        return ""
    rules = "; ".join(f"'{w}' → '{r}'" for w, r in glossary_pairs)
    return f"\nAlways translate these terms exactly as specified: {rules}."


def _ask_for_list(prompt: str, count: int, api_key: str, timeout: int) -> list[str]:
    """Запрос к Gemini, ответ которого — JSON-массив ровно из count строк."""
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    data = _request_with_model_fallback(body, api_key, timeout)
    raw = data["candidates"][0]["content"]["parts"][0]["text"]
    result = json.loads(raw)
    if not isinstance(result, list) or len(result) != count:
        raise ValueError(
            f"Gemini: неожиданный ответ (ожидалось {count} переводов, "
            f"получено {len(result) if isinstance(result, list) else '?'})"
        )
    return [str(x) for x in result]
