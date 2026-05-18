"""
Прогресс изучения слов из словаря.
"""
import json
import os
from pathlib import Path

from loguru import logger


def _progress_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "LingvoOS" / "dict_progress.json"
    return Path(__file__).resolve().parent.parent.parent / "dict_progress.json"


class DictionaryProgress:
    def __init__(self) -> None:
        self._levels: dict[tuple[str, str], int] = {}

    def get_level(self, word: str, target_lang: str) -> int:
        return self._levels.get((word.lower(), target_lang), 0)

    def correct(self, word: str, target_lang: str) -> None:
        key = (word.lower(), target_lang)
        self._levels[key] = min(self._levels.get(key, 0) + 1, 5)

    def wrong(self, word: str, target_lang: str) -> None:
        key = (word.lower(), target_lang)
        self._levels[key] = max(self._levels.get(key, 0) - 1, 0)

    def save(self) -> None:
        path = _progress_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {"word": w, "target_lang": lang, "level": lvl}
            for (w, lang), lvl in self._levels.items()
        ]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.debug(f"DictionaryProgress saved: {len(data)} entries")

    @classmethod
    def load(cls) -> "DictionaryProgress":
        dp = cls()
        path = _progress_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data:
                if not isinstance(item, dict):
                    continue
                word = item.get("word")
                lang = item.get("target_lang")
                level = item.get("level")
                if not isinstance(word, str) or not isinstance(lang, str):
                    continue
                if not isinstance(level, int):
                    continue
                dp._levels[(word.lower(), lang)] = max(0, min(5, level))
            logger.debug(f"DictionaryProgress loaded: {len(dp._levels)} entries")
        except FileNotFoundError:
            logger.debug("DictionaryProgress: file not found, starting empty")
        except Exception as e:
            logger.warning(f"DictionaryProgress: load error: {e}")
        return dp
