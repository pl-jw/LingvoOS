"""
Настройка логирования через loguru.

ОБУЧЕНИЕ:
- loguru проще стандартного logging
- Логи пишутся и в консоль, и в файл
- Ротация: новый файл каждый день, хранятся 7 дней
"""
from loguru import logger
import sys
from src.config import settings


def setup_logger() -> None:
    """Настраивает логгер для всего приложения."""
    logger.remove()

    # sys.stderr = None в windowed PyInstaller .exe (нет консоли)
    if sys.stderr is not None:
        logger.add(
            sys.stderr,
            level=settings.log_level,
            format="<green>{time:HH:mm:ss}</green> | <level>{level}</level> | {message}",
        )

    # Файл — детальный лог с ротацией
    logger.add(
        settings.logs_dir / "lingvoos_{time:YYYY-MM-DD}.log",
        level="DEBUG",
        rotation="00:00",
        retention="7 days",
        encoding="utf-8",
    )

    logger.info("Logger initialized")
