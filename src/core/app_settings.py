"""
Настройки приложения — изменяются в рантайме и сохраняются между запусками.

ОБУЧЕНИЕ:
- Отличие от src/config.py: config.py читает .env один раз при старте
  (API-ключ, хоткей — менять «на ходу» опасно или бессмысленно).
  AppSettings — настройки, которые пользователь меняет через меню трея.
- json.dumps / json.loads — сериализация в человекочитаемый текст.
- dataclasses.asdict() — превращает @dataclass в обычный dict для json.dumps.
- %APPDATA% на Windows — пользовательская папка для данных приложений
  (C:\\Users\\<user>\\AppData\\Roaming). Правильное место для settings.json.
"""
import json
import os
from dataclasses import dataclass, asdict, field, fields as dc_fields
from pathlib import Path

from loguru import logger


LANGUAGES: list[tuple[str, str]] = [
    ("RU",    "Русский"),
    ("EN-US", "Английский (США)"),
    ("EN-GB", "Английский (UK)"),
    ("DE",    "Немецкий"),
    ("FR",    "Французский"),
    ("ES",    "Испанский"),
    ("IT",    "Итальянский"),
    ("PT",    "Португальский"),
    ("TR",    "Турецкий"),
    ("PL",    "Польский"),
    ("UK",    "Украинский"),
    ("HE",    "Иврит"),
    ("JA",    "Японский"),
    ("ZH",    "Китайский"),
    ("KO",    "Корейский"),
    ("AR",    "Арабский"),
    ("HI",    "Хинди"),
    ("KK",    "Казахский"),
    ("NL",    "Нидерландский"),
    ("SV",    "Шведский"),
]

TTS_VOICES: list[tuple[str, str]] = [
    ("en-US-GuyNeural",         "Guy  (США, муж.)"),
    ("en-US-JennyNeural",       "Jenny  (США, жен.)"),
    ("en-GB-RyanNeural",        "Ryan  (Великобритания, муж.)"),
    ("ru-RU-DmitryNeural",      "Dmitry  (Россия, муж.)"),
    ("ru-RU-SvetlanaNeural",    "Svetlana  (Россия, жен.)"),
]

# Голос для озвучки ПЕРЕВОДА — по коду целевого языка.
# Русский — Светлана: на Дмитрия и Дарью Microsoft сейчас отвечает «No audio
# received» (проверено 2026-11-25), и кнопка озвучки перевода не появлялась.
LANG_VOICES: dict[str, str] = {
    "RU":    "ru-RU-SvetlanaNeural",
    "EN-US": "en-US-GuyNeural",
    "EN-GB": "en-GB-RyanNeural",
    "EN":    "en-US-GuyNeural",
    "DE":    "de-DE-ConradNeural",
    "FR":    "fr-FR-HenriNeural",
    "ES":    "es-ES-AlvaroNeural",
    "IT":    "it-IT-DiegoNeural",
    "PT":    "pt-BR-AntonioNeural",
    "TR":    "tr-TR-AhmetNeural",
    "PL":    "pl-PL-MarekNeural",
    "UK":    "uk-UA-OstapNeural",
    "HE":    "he-IL-AvriNeural",
    "JA":    "ja-JP-KeitaNeural",
    "ZH":    "zh-CN-YunxiNeural",
    "KO":    "ko-KR-InJoonNeural",
    "AR":    "ar-SA-HamedNeural",
    "HI":    "hi-IN-MadhurNeural",
    "KK":    "kk-KZ-DauletNeural",
    "NL":    "nl-NL-MaartenNeural",
    "SV":    "sv-SE-MattiasNeural",
}

THEMES: list[tuple[str, str]] = [
    ("dark",  "Тёмная"),
    ("light", "Светлая"),
    ("auto",  "Авто (как в Windows)"),
]

CLOSE_TIMEOUTS: list[tuple[int, str]] = [
    (0,  "Выкл"),
    (5,  "5 с"),
    (8,  "8 с"),
    (10, "10 с"),
    (30, "30 с"),
]

# Варианты голосов для озвучки перевода — мужские и женские нейросети.
LANG_VOICE_OPTIONS: dict[str, list[tuple[str, str]]] = {
    "RU":    [("ru-RU-DmitryNeural",   "Dmitry (муж.)"),
              ("ru-RU-SvetlanaNeural",  "Svetlana (жен.)"),
              ("ru-RU-DariyaNeural",    "Dariya (жен.)")],
    "EN-US": [("en-US-GuyNeural",      "Guy (муж.)"),
              ("en-US-JennyNeural",    "Jenny (жен.)"),
              ("en-US-AriaNeural",     "Aria (жен.)"),
              ("en-US-ChristopherNeural", "Christopher (муж.)")],
    "EN-GB": [("en-GB-RyanNeural",     "Ryan (муж.)"),
              ("en-GB-SoniaNeural",    "Sonia (жен.)"),
              ("en-GB-ThomasNeural",   "Thomas (муж.)")],
    "DE":    [("de-DE-ConradNeural",   "Conrad (муж.)"),
              ("de-DE-KatjaNeural",    "Katja (жен.)"),
              ("de-DE-KillianNeural",  "Killian (муж.)")],
    "FR":    [("fr-FR-HenriNeural",    "Henri (муж.)"),
              ("fr-FR-DeniseNeural",   "Denise (жен.)"),
              ("fr-FR-AlainNeural",    "Alain (муж.)")],
    "ES":    [("es-ES-AlvaroNeural",   "Alvaro (муж.)"),
              ("es-ES-ElviraNeural",   "Elvira (жен.)"),
              ("es-ES-JorgeNeural",    "Jorge (муж.)")],
    "IT":    [("it-IT-DiegoNeural",    "Diego (муж.)"),
              ("it-IT-ElsaNeural",     "Elsa (жен.)")],
    "PT":    [("pt-BR-AntonioNeural",  "Antonio (муж., Бразилия)"),
              ("pt-BR-FranciscaNeural","Francisca (жен., Бразилия)"),
              ("pt-PT-DuarteNeural",   "Duarte (муж.)")],
    "TR":    [("tr-TR-AhmetNeural",    "Ahmet (муж.)"),
              ("tr-TR-EmelNeural",     "Emel (жен.)")],
    "PL":    [("pl-PL-MarekNeural",    "Marek (муж.)"),
              ("pl-PL-ZofiaNeural",    "Zofia (жен.)")],
    "UK":    [("uk-UA-OstapNeural",    "Ostap (муж.)"),
              ("uk-UA-PolinaNeural",   "Polina (жен.)")],
    "HE":    [("he-IL-AvriNeural",     "Avri (муж.)"),
              ("he-IL-HilaNeural",     "Hila (жен.)")],
    "JA":    [("ja-JP-KeitaNeural",    "Keita (муж.)"),
              ("ja-JP-NanamiNeural",   "Nanami (жен.)")],
    "ZH":    [("zh-CN-YunxiNeural",    "Yunxi (муж.)"),
              ("zh-CN-XiaoxiaoNeural", "Xiaoxiao (жен.)")],
    "KO":    [("ko-KR-InJoonNeural",   "InJoon (муж.)"),
              ("ko-KR-SunHiNeural",    "SunHi (жен.)")],
    "AR":    [("ar-SA-HamedNeural",    "Hamed (муж.)"),
              ("ar-SA-ZariyahNeural",  "Zariyah (жен.)")],
    "HI":    [("hi-IN-MadhurNeural",   "Madhur (муж.)"),
              ("hi-IN-SwaraNeural",    "Swara (жен.)")],
    "KK":    [("kk-KZ-DauletNeural",   "Daulet (муж.)"),
              ("kk-KZ-AigulNeural",    "Aigul (жен.)")],
    "NL":    [("nl-NL-MaartenNeural",  "Maarten (муж.)"),
              ("nl-NL-FennaNeural",    "Fenna (жен.)")],
    "SV":    [("sv-SE-MattiasNeural",  "Mattias (муж.)"),
              ("sv-SE-SofieNeural",    "Sofie (жен.)")],
}

HOTKEYS: list[tuple[str, str]] = [
    ("ctrl+shift+q", "Ctrl+Shift+Q"),
    ("ctrl+shift+w", "Ctrl+Shift+W"),
    ("ctrl+shift+e", "Ctrl+Shift+E"),
    ("ctrl+shift+t", "Ctrl+Shift+T"),
]

SRC_VOICES: dict[str, str] = {
    "RU": "ru-RU-SvetlanaNeural",
    "DE": "de-DE-ConradNeural",
    "FR": "fr-FR-HenriNeural",
    "ES": "es-ES-AlvaroNeural",
    "IT": "it-IT-DiegoNeural",
    "PT": "pt-PT-DuarteNeural",
    "NL": "nl-NL-MaartenNeural",
    "PL": "pl-PL-MarekNeural",
    "UK": "uk-UA-OstapNeural",
    "HE": "he-IL-AvriNeural",
    "TR": "tr-TR-AhmetNeural",
    "JA": "ja-JP-KeitaNeural",
    "ZH": "zh-CN-YunxiNeural",
    "KO": "ko-KR-InJoonNeural",
    "AR": "ar-SA-HamedNeural",
    "HI": "hi-IN-MadhurNeural",
    "KK": "kk-KZ-DauletNeural",
    "SV": "sv-SE-MattiasNeural",
}

LOADING_WORDS: dict[str, str] = {
    "RU":    "переводим",
    "DE":    "übersetze",
    "FR":    "traduction",
    "ES":    "traduciendo",
    "EN-GB": "translating",
    "EN-US": "translating",
    "HE":    "מתרגם",
    "IT":    "traduzione",
    "PT":    "traduzindo",
    "TR":    "çevriliyor",
    "PL":    "tłumaczenie",
    "UK":    "перекладаємо",
    "JA":    "翻訳中",
    "ZH":    "翻译中",
    "KO":    "번역 중",
}


def _settings_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "settings.json"
    # Запасной вариант: рядом с main.py
    return Path(__file__).resolve().parent.parent.parent / "settings.json"


@dataclass
class AppSettings:
    """Рантайм-настройки, хранятся в %APPDATA%\\LingvoOS\\settings.json."""
    target_lang: str = "RU"
    tts_voice:   str = "en-US-GuyNeural"
    theme:       str = "dark"
    hotkey:      str = "ctrl+shift+q"
    # Движок перевода: "auto" (DeepL→Gemini→Google) | "deepl" | "gemini" | "google"
    translation_engine: str = "auto"
    # Шрифт исходного текста
    orig_font_family: str  = ""
    orig_font_size:   int  = 13
    orig_color:       str  = ""      # hex или "" = цвет текущей темы
    # Шрифт перевода
    trans_font_family: str  = ""
    trans_font_size:   int  = 15
    trans_color:       str  = ""
    orig_font_style:   str  = "normal"   # normal | bold | italic
    trans_font_style:  str  = "bold"     # normal | bold | italic
    # Геометрия окна истории (восстанавливается при следующем открытии)
    history_win_x: int = -1
    history_win_y: int = -1
    history_win_w: int = 0
    history_win_h: int = 0
    # Геометрия главного окна
    main_win_x: int = -1
    main_win_y: int = -1
    main_win_w: int = 900
    main_win_h: int = 600
    # Таймаут автозакрытия popup (секунды; 0 = отключён)
    popup_close_timeout: int = 0
    # Авто-перевод при выделении текста с зажатым Space
    selection_translate: bool = False
    # Фильтры авто-перевода по выделению
    selection_min_len:     int  = 2
    selection_cooldown_ms: int  = 500
    # Использовать цвет акцента из Windows
    use_system_accent: bool = False
    # Переопределения голосов для озвучки перевода: {lang_code: voice_id}
    lang_voice_overrides: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "AppSettings":
        """Загружает настройки из файла. При любой ошибке — умолчания."""
        path = _settings_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {
                f.name: data[f.name]
                for f in dc_fields(cls)
                if f.name in data and type(data[f.name]) is f.type
            }
            return cls(**known)
        except FileNotFoundError:
            logger.debug("AppSettings: файл не найден, используем умолчания")
            return cls()
        except (json.JSONDecodeError, TypeError) as e:
            logger.warning(f"AppSettings: ошибка чтения настроек: {e}, используем умолчания")
            return cls()

    def save(self) -> None:
        """Сохраняет настройки в файл."""
        path = _settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.debug(f"AppSettings сохранены: {asdict(self)}")
