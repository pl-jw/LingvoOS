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
    ("DE",    "Немецкий"),
    ("FR",    "Французский"),
    ("ES",    "Испанский"),
    ("EN-GB", "Английский (EN)"),
    ("HE",    "Иврит"),
]

TTS_VOICES: list[tuple[str, str]] = [
    ("en-US-GuyNeural",   "Guy  (США, муж.)"),
    ("en-US-JennyNeural", "Jenny  (США, жен.)"),
    ("en-GB-RyanNeural",  "Ryan  (Великобритания, муж.)"),
]

# Голос для озвучки ПЕРЕВОДА — по коду целевого языка.
# edge-tts поддерживает все эти голоса.
LANG_VOICES: dict[str, str] = {
    "RU":    "ru-RU-DmitryNeural",
    "DE":    "de-DE-ConradNeural",
    "FR":    "fr-FR-HenriNeural",
    "ES":    "es-ES-AlvaroNeural",
    "EN-GB": "en-US-GuyNeural",
    "HE":    "he-IL-AvriNeural",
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

HOTKEYS: list[tuple[str, str]] = [
    ("ctrl+shift+q", "Ctrl+Shift+Q"),
    ("ctrl+shift+w", "Ctrl+Shift+W"),
    ("ctrl+shift+e", "Ctrl+Shift+E"),
    ("ctrl+shift+t", "Ctrl+Shift+T"),
]

# Голос для озвучки ОРИГИНАЛА — по коду исходного языка (DeepL возвращает в uppercase).
# Для английского (EN) voice берётся из tts.voice (настройка пользователя в трее).
SRC_VOICES: dict[str, str] = {
    "RU": "ru-RU-DmitryNeural",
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
}

# Слово «переводим» на каждом целевом языке — для анимации загрузки.
LOADING_WORDS: dict[str, str] = {
    "RU":    "переводим",
    "DE":    "übersetze",
    "FR":    "traduction",
    "ES":    "traduciendo",
    "EN-GB": "translating",
    "HE":    "מתרגם",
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
    # Таймаут автозакрытия popup (секунды; 0 = отключён)
    popup_close_timeout: int = 0
    # Авто-перевод при выделении текста с зажатым Space
    selection_translate: bool = False
    # Фильтры авто-перевода по выделению
    selection_min_len:     int  = 2
    selection_cooldown_ms: int  = 500
    # Использовать цвет акцента из Windows
    use_system_accent: bool = False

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
