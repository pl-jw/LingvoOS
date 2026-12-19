"""
Конфигурация приложения.

ОБУЧЕНИЕ:
- pydantic-settings читает переменные из .env с валидацией типов.
- sys.frozen — атрибут, который PyInstaller выставляет в True когда код
  запускается из собранного .exe. Используем для выбора правильных путей.
- В dev-режиме корень проекта = parent(parent(config.py)) = E:\\Project\\LingvoOS\\
- В frozen-режиме (exe):
    - _ROOT = папка рядом с .exe → туда пишем logs/ и resources/ (writable)
    - .env ищем сначала рядом с exe, затем в _internal/ (PyInstaller bundle,
      sys._MEIPASS). pydantic-settings принимает список путей и берёт первый
      существующий.
"""
import sys
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


def _get_app_root() -> Path:
    """Корень для ЗАПИСИ данных (логи, кэш). Рядом с exe или папка dev."""
    if getattr(sys, "frozen", False):
        # PyInstaller: sys.executable = .../dist/LingvoOS/LingvoOS.exe
        return Path(sys.executable).parent
    # Dev: src/config.py → src/ → project_root/
    return Path(__file__).resolve().parent.parent


def _env_file_candidates() -> list[Path]:
    """Возвращает список мест для поиска .env (приоритет — первый существующий)."""
    root = _get_app_root()
    candidates = [root / ".env"]
    if getattr(sys, "frozen", False):
        # PyInstaller 6+: datas кладутся в _internal/ (sys._MEIPASS)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / ".env")
    return candidates


_ROOT = _get_app_root()


class Settings(BaseSettings):
    """Настройки приложения, загружаются из .env файла."""

    model_config = SettingsConfigDict(
        env_file=_env_file_candidates(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    deepl_api_key:  str = Field(default="", description="DeepL API ключ (основной переводчик)")
    gemini_api_key: str = Field(default="", description="Google Gemini API ключ (запасной, лучший для иврита)")
    log_level:      str = Field(default="INFO")
    hotkey:        str = Field(default="ctrl+shift+q")

    # Пути (вычисляются из корня проекта)
    project_root:    Path = _ROOT
    logs_dir:        Path = _ROOT / "logs"
    resources_dir:   Path = _ROOT / "resources"
    audio_cache_dir: Path = _ROOT / "resources" / "audio_cache"


settings = Settings()

settings.logs_dir.mkdir(exist_ok=True)
settings.audio_cache_dir.mkdir(parents=True, exist_ok=True)
