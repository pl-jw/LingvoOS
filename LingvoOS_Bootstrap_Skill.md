# LingvoOS Bootstrap Skill

> **Когда использовать:** ОДИН РАЗ, в самом начале проекта.
>
> **Как использовать:** открой Claude Code в Antigravity, создай папку `LingvoOS/`, открой её как проект, и скажи Claude:
>
> > "Прочитай `LingvoOS_Bootstrap_Skill.md` и выполни его полностью. В конце создай первую запись DAY 0 в `LingvoOS_Daily_Skill.md`."

---

## Роль

Ты — senior Python-разработчик. Создаёшь скелет проекта **LingvoOS** — desktop-приложения для перевода и изучения языков. Пользователь — Павел, начинающий в Python, поэтому **каждый создаваемый файл должен содержать подробные комментарии на русском языке**, объясняющие что и зачем.

## Контекст проекта

**LingvoOS** — Windows desktop-приложение на Python + PyQt6:
- Пользователь выделяет английский текст где угодно (браузер, PDF, Word)
- Нажимает глобальный хоткей `Ctrl+Shift+Q`
- Появляется маленькое popup-окно с переводом на русский, IPA-транскрипцией и озвучкой
- На старте используем облачные API (DeepL, Edge TTS)
- Потом постепенно переведём на локальные модели

## Технологический стек (фаза 1 — облачный)

```
Python 3.11+
PyQt6              — UI
pyperclip          — буфер обмена
pynput             — глобальные хоткеи
deepl              — перевод (бесплатный до 500k симв/мес)
edge-tts           — озвучка (бесплатно)
phonemizer         — IPA транскрипция
pygame             — воспроизведение аудио
python-dotenv      — переменные окружения
loguru             — логирование
pydantic           — валидация данных
pytest             — тесты
ruff               — линтер
black              — форматирование
```

## Что нужно создать

### 1. Структура папок

```
LingvoOS/
├── .gitignore
├── .env.example
├── README.md
├── pyproject.toml
├── requirements.txt
├── main.py
├── src/
│   ├── __init__.py
│   ├── config.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── capture.py
│   │   ├── translator.py
│   │   ├── phonetics.py
│   │   └── tts.py
│   ├── ui/
│   │   ├── __init__.py
│   │   └── popup.py
│   └── utils/
│       ├── __init__.py
│       └── logger.py
├── tests/
│   ├── __init__.py
│   └── test_smoke.py
├── resources/
│   └── .gitkeep
├── docs/
│   ├── LingvoOS_Daily_Skill.md
│   └── learning_notes/
│       └── .gitkeep
└── logs/
    └── .gitkeep
```

### 2. Содержимое файлов

#### `.gitignore`
```
# Python
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
venv/
.venv/
env/
build/
dist/
*.egg-info/

# IDE
.vscode/
.idea/
*.swp

# Environment
.env

# Logs
logs/*.log

# OS
.DS_Store
Thumbs.db

# Cache
.pytest_cache/
.ruff_cache/
.mypy_cache/

# Audio cache
resources/audio_cache/
```

#### `.env.example`
```
# DeepL API ключ (получить на https://www.deepl.com/pro-api)
DEEPL_API_KEY=your_key_here

# Лог-уровень: DEBUG, INFO, WARNING, ERROR
LOG_LEVEL=INFO

# Хоткей по умолчанию
HOTKEY=ctrl+shift+q
```

#### `README.md`
```markdown
# LingvoOS

Desktop AI-помощник для перевода и изучения языков.

## Требования

- Python 3.11+
- Windows 10/11
- DeepL API ключ (бесплатный)

## Установка

\`\`\`bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Открыть .env и вставить свой DeepL ключ
\`\`\`

## Запуск

\`\`\`bash
python main.py
\`\`\`

## Использование

1. Выдели любой английский текст в любом приложении
2. Скопируй его (Ctrl+C)
3. Нажми Ctrl+Shift+Q
4. Появится popup с переводом, IPA и озвучкой
```

#### `pyproject.toml`
```toml
[project]
name = "lingvoos"
version = "0.1.0"
description = "AI language assistant for translation and learning"
requires-python = ">=3.11"

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.black]
line-length = 100
target-version = ['py311']

[tool.pytest.ini_options]
testpaths = ["tests"]
```

#### `requirements.txt`
```
PyQt6>=6.6.0
pyperclip>=1.8.2
pynput>=1.7.6
deepl>=1.16.0
edge-tts>=6.1.9
phonemizer>=3.2.1
pygame>=2.5.0
python-dotenv>=1.0.0
loguru>=0.7.0
pydantic>=2.5.0
pydantic-settings>=2.1.0
pytest>=7.4.0
ruff>=0.1.0
black>=23.0.0
```

#### `src/config.py` (с обучающими комментариями)
```python
"""
Конфигурация приложения.

ОБУЧЕНИЕ:
- pydantic.BaseSettings автоматически читает переменные из .env
- Это лучше, чем os.getenv(), потому что есть валидация типов
- Класс Settings — единая точка правды для всех настроек
"""
from pathlib import Path
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Настройки приложения, загружаются из .env файла."""

    # API ключи
    deepl_api_key: str = Field(default="", description="DeepL API ключ")

    # Логирование
    log_level: str = Field(default="INFO")

    # Хоткей
    hotkey: str = Field(default="ctrl+shift+q")

    # Пути
    project_root: Path = Path(__file__).parent.parent
    logs_dir: Path = project_root / "logs"
    resources_dir: Path = project_root / "resources"
    audio_cache_dir: Path = resources_dir / "audio_cache"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


# Singleton — один экземпляр на всё приложение
settings = Settings()

# Создаём нужные папки при импорте
settings.logs_dir.mkdir(exist_ok=True)
settings.audio_cache_dir.mkdir(parents=True, exist_ok=True)
```

#### `src/utils/logger.py`
```python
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
    # Убираем дефолтный обработчик
    logger.remove()

    # Консоль — цветной вывод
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
```

#### `src/core/capture.py` (заглушка для DAY 1)
```python
"""
Захват текста из буфера обмена и обработка глобального хоткея.

ОБУЧЕНИЕ:
- pyperclip.paste() читает буфер обмена
- pynput слушает клавиатуру глобально, даже когда наше окно неактивно
- Callback — функция, которая вызовется при срабатывании хоткея

TODO (DAY 1): полная реализация
"""
from typing import Callable
from loguru import logger


class CaptureService:
    """Сервис захвата текста через хоткей и буфер обмена."""

    def __init__(self, hotkey: str = "ctrl+shift+q") -> None:
        self.hotkey = hotkey
        self._callback: Callable[[str], None] | None = None
        logger.info(f"CaptureService initialized with hotkey: {hotkey}")

    def on_capture(self, callback: Callable[[str], None]) -> None:
        """Регистрирует функцию, которая вызовется при захвате текста."""
        self._callback = callback

    def start(self) -> None:
        """Запускает прослушивание хоткея. TODO: реализовать в DAY 1."""
        logger.warning("CaptureService.start() not yet implemented")

    def stop(self) -> None:
        """Останавливает прослушивание."""
        logger.info("CaptureService stopped")
```

#### `src/core/translator.py` (заглушка)
```python
"""
Перевод текста через DeepL API.

ОБУЧЕНИЕ:
- DeepL даёт бесплатно 500к символов в месяц — нам хватит надолго
- async/await для неблокирующих запросов
- Возвращаем не строку, а dataclass — это типобезопасно

TODO (DAY 2): полная реализация
"""
from dataclasses import dataclass
from loguru import logger


@dataclass
class TranslationResult:
    """Результат перевода."""
    source_text: str
    translated_text: str
    source_lang: str
    target_lang: str


class Translator:
    """Переводчик через DeepL."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        logger.info("Translator initialized")

    async def translate(
        self,
        text: str,
        target_lang: str = "RU",
        source_lang: str | None = None,
    ) -> TranslationResult:
        """Переводит текст. TODO: реализовать в DAY 2."""
        logger.warning("Translator.translate() not yet implemented")
        return TranslationResult(
            source_text=text,
            translated_text="[перевод появится в DAY 2]",
            source_lang=source_lang or "EN",
            target_lang=target_lang,
        )
```

#### `src/core/phonetics.py` (заглушка)
```python
"""IPA транскрипция через phonemizer. TODO: DAY 3."""
from loguru import logger


class Phonetics:
    """Генератор IPA-транскрипции."""

    def transcribe(self, text: str, lang: str = "en-us") -> str:
        """Возвращает IPA-транскрипцию. TODO: DAY 3."""
        logger.warning("Phonetics.transcribe() not yet implemented")
        return "[IPA появится в DAY 3]"
```

#### `src/core/tts.py` (заглушка)
```python
"""Озвучка через Edge TTS. TODO: DAY 3."""
from pathlib import Path
from loguru import logger


class TTS:
    """Сервис озвучки текста."""

    def __init__(self, voice: str = "en-US-GuyNeural") -> None:
        self.voice = voice
        logger.info(f"TTS initialized with voice: {voice}")

    async def synthesize(self, text: str, output_path: Path) -> None:
        """Озвучивает текст в WAV файл. TODO: DAY 3."""
        logger.warning("TTS.synthesize() not yet implemented")
```

#### `src/ui/popup.py` (заглушка)
```python
"""
Popup-окно с переводом.

ОБУЧЕНИЕ:
- PyQt6 — это Python обёртка над C++ библиотекой Qt
- QWidget — базовый класс для любого окна
- Frameless = окно без рамки и заголовка (как у DeepL)

TODO (DAY 4): полная реализация
"""
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel
from PyQt6.QtCore import Qt
from loguru import logger


class TranslationPopup(QWidget):
    """Маленькое окно, появляющееся возле курсора."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.resize(400, 200)

        layout = QVBoxLayout()
        self.label = QLabel("LingvoOS — DAY 0\nЗаглушка готова, popup работает!")
        layout.addWidget(self.label)
        self.setLayout(layout)

        logger.info("TranslationPopup created")

    def show_translation(self, original: str, translated: str, ipa: str = "") -> None:
        """Показывает перевод. TODO: DAY 4."""
        self.label.setText(f"{original}\n\n{translated}\n\n{ipa}")
        self.show()
```

#### `main.py`
```python
"""
LingvoOS — точка входа в приложение.

ОБУЧЕНИЕ:
- if __name__ == "__main__" — выполняется только при прямом запуске файла
- QApplication — главный объект Qt-приложения, нужен один на программу
- sys.exit(app.exec()) — запускает event loop, программа живёт пока он работает
"""
import sys
from PyQt6.QtWidgets import QApplication
from src.utils.logger import setup_logger
from src.ui.popup import TranslationPopup
from loguru import logger


def main() -> int:
    """Главная функция приложения."""
    setup_logger()
    logger.info("=" * 50)
    logger.info("LingvoOS starting...")

    app = QApplication(sys.argv)
    app.setApplicationName("LingvoOS")

    # DAY 0: показываем заглушку popup, чтобы убедиться что Qt работает
    popup = TranslationPopup()
    popup.show()

    logger.info("LingvoOS started, entering event loop")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
```

#### `tests/test_smoke.py`
```python
"""
Smoke-тесты — проверяем, что всё импортируется и базовая логика работает.

ОБУЧЕНИЕ:
- pytest находит все функции test_* в файлах test_*.py и запускает их
- assert проверяет условие, если False — тест провален
"""
from src.config import settings
from src.core.translator import Translator, TranslationResult
from src.core.phonetics import Phonetics


def test_config_loads() -> None:
    """Настройки загружаются без ошибок."""
    assert settings is not None
    assert settings.hotkey == "ctrl+shift+q"


def test_translator_creates() -> None:
    """Переводчик создаётся."""
    t = Translator(api_key="test")
    assert t.api_key == "test"


def test_phonetics_creates() -> None:
    """Phonetics создаётся."""
    p = Phonetics()
    assert p is not None
```

#### `src/__init__.py`, `src/core/__init__.py`, `src/ui/__init__.py`, `src/utils/__init__.py`, `tests/__init__.py`
Все эти файлы должны быть **пустыми** (важно для Python — это маркер, что папка является пакетом).

### 3. Файлы для Obsidian

#### `docs/LingvoOS_Daily_Skill.md`
Скопируй сюда ровно содержимое отдельного файла **`LingvoOS_Daily_Skill.md`**, который Павел уже сохранил отдельно. Не дублируй его, оставь ссылку:

```markdown
# LingvoOS Daily Skill

(Полный скилл хранится в Obsidian отдельно. Этот файл — копия для проекта.)

## DAY 0 — Bootstrap completed

**Дата:** [дата выполнения]

**Что сделано:**
- Создана структура проекта
- Настроены все базовые файлы
- Установлены зависимости
- Заглушки модулей готовы
- Smoke-тесты проходят
- Приложение запускается, показывает пустой popup

**Что дальше (DAY 1):**
- Реализовать `CaptureService.start()` — слушать `Ctrl+Shift+Q`
- Получать текст из буфера обмена при срабатывании
- Передавать текст в callback

**Что я узнал по Python:**
- (заполняется после разбора кода с Claude)
```

## Финальные шаги

После создания всех файлов:

1. Запусти команды:
   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   pytest
   python main.py
   ```

2. Убедись, что:
   - `pytest` показывает 3 passed
   - `python main.py` запускает окно с текстом "LingvoOS — DAY 0"

3. **Сделай разбор обучения для Павла.** Объясни ему простыми словами:
   - Что такое виртуальное окружение и зачем `venv`
   - Что такое `requirements.txt`
   - Что такое `__init__.py`
   - Что делает `if __name__ == "__main__"`
   - Что такое type hints (`text: str`, `-> int`)
   - Что такое dataclass и зачем он лучше словаря
   - Что такое async/await на пальцах

4. Запиши это объяснение в `docs/learning_notes/day_0_bootstrap.md`.

5. Обнови `LingvoOS_Daily_Skill.md` — добавь блок DAY 0 с фактической датой и галочками.

## Правила

- **Каждый файл с комментариями на русском** для обучения
- **Type hints везде** — Павел учится правильному Python
- **Никаких "магических" сокращений** — пишем понятно
- **Сначала тесты проходят, потом главное окно запускается** — иначе остановись и почини
- В конце спроси Павла, что было непонятно — и объясни глубже
