"""
Чтение ключей из .env проекта без импорта src (чтобы не тянуть настройки приложения).
"""
import os
from pathlib import Path


def read_env_value(name: str) -> str:
    value = os.environ.get(name, "")
    if value:
        return value
    env_file = Path(__file__).resolve().parent.parent.parent / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""
