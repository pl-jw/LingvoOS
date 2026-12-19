"""
Автозапуск локального dubbing-сервера (озвучка видео) вместе с приложением.

Браузерное расширение не может само запустить Python-сервер, поэтому его поднимает
десктоп-приложение: при старте — start_server(), при выходе — stop_server().

Сервер требует тяжёлых зависимостей (torch/whisper/yt-dlp), которых нет в самом exe.
Поэтому его запускаем python-ом из venv:
  • dev (`python main.py`): текущий интерпретатор (он и есть venv-python);
  • собранный exe: ищем `venv/Scripts/python.exe` рядом с проектом (exe лежит в
    dist/, venv — на уровень выше).
Если venv или модуль tools не найдены (exe перенесли отдельно) — автозапуск мягко
пропускается. Функции никогда не бросают исключений: приложение важнее сервера.
"""
import socket
import subprocess
import sys
from pathlib import Path
from typing import Optional

from loguru import logger

_PORT = 8765


def is_server_running(port: int = _PORT) -> bool:
    """True, если на 127.0.0.1:port уже кто-то слушает (сервер уже запущен)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            return s.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False


def _project_root() -> Path:
    """Корень проекта: где лежат main.py и tools/.
    dev: на два уровня выше этого файла (src/core/); exe: на уровень выше dist/."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent
    return Path(__file__).resolve().parents[2]


def _python_for_server() -> Optional[Path]:
    """Интерпретатор для сервера (ему нужны torch/whisper из venv).

    Всегда предпочитаем pythonw.exe — он запускается БЕЗ консольного окна.
    Обычный python.exe оставлен как запасной вариант.
    dev: рядом с текущим интерпретатором; exe: venv/Scripts рядом с проектом."""
    scripts_dir = (
        _project_root() / "venv" / "Scripts"
        if getattr(sys, "frozen", False)
        else Path(sys.executable).parent
    )
    pythonw = scripts_dir / "pythonw.exe"
    if pythonw.exists():
        return pythonw
    python = scripts_dir / "python.exe"
    if python.exists():
        return python
    return None if getattr(sys, "frozen", False) else Path(sys.executable)


def start_server() -> Optional[subprocess.Popen]:
    """Запускает dubbing-сервер в фоне, если он ещё не поднят.

    Возвращает Popen запущенного процесса, либо None (уже запущен / нельзя запустить).
    Никогда не бросает исключений.
    """
    try:
        if is_server_running():
            logger.info("Dubbing-сервер уже слушает 8765 — повторно не поднимаем")
            return None

        root = _project_root()
        if not (root / "tools" / "dubbing").exists():
            logger.info("Dubbing: модуль tools/dubbing не найден рядом — автозапуск пропущен")
            return None

        python = _python_for_server()
        if python is None:
            logger.info("Dubbing: python из venv не найден (exe перенесён от проекта?) — "
                        "автозапуск пропущен, запустите start_dubbing_server.bat вручную")
            return None

        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [str(python), "-m", "tools.dubbing", "serve"],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        logger.info(f"Dubbing-сервер запущен в фоне (pid={proc.pid}, python={python})")
        return proc
    except Exception as e:
        logger.error(f"Dubbing: не удалось запустить сервер: {e}")
        return None


def stop_server(proc: Optional[subprocess.Popen]) -> None:
    """Гасит процесс сервера, который мы сами запускали (если запускали)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
