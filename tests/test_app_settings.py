"""
Тесты AppSettings — сохранение и загрузка настроек.

ОБУЧЕНИЕ:
- tmp_path — встроенная фикстура pytest: даёт временную папку, уникальную
  для каждого теста. Автоматически удаляется после теста.
- monkeypatch.setattr() на функцию из другого модуля: позволяет подменить
  _settings_path() так, чтобы тесты не трогали реальный %APPDATA%.
- dataclasses.asdict() — нам не нужно здесь, но полезно знать что json.dumps
  не умеет напрямую сериализовать dataclass (нужен asdict или __dict__).
"""
import json
from pathlib import Path

import pytest

from src.core import app_settings as app_settings_module
from src.core.app_settings import AppSettings


@pytest.fixture(autouse=True)
def patch_settings_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Все тесты в этом файле пишут в tmp_path, не в реальный APPDATA."""
    monkeypatch.setattr(
        app_settings_module, "_settings_path",
        lambda: tmp_path / "settings.json",
    )


# --- Загрузка ---

def test_load_returns_defaults_when_no_file() -> None:
    """Если файл не существует — используем умолчания."""
    s = AppSettings.load()
    assert s.target_lang == "RU"
    assert s.tts_voice   == "en-US-GuyNeural"


def test_load_restores_saved_values(tmp_path: Path) -> None:
    """load() возвращает то, что было сохранено save()."""
    s = AppSettings(target_lang="DE", tts_voice="en-US-JennyNeural")
    s.save()
    s2 = AppSettings.load()
    assert s2.target_lang == "DE"
    assert s2.tts_voice   == "en-US-JennyNeural"


def test_load_ignores_unknown_keys(tmp_path: Path) -> None:
    """Лишние ключи в JSON не вызывают ошибку."""
    path = tmp_path / "settings.json"
    path.write_text('{"target_lang": "FR", "mystery_key": 42}', encoding="utf-8")
    s = AppSettings.load()
    assert s.target_lang == "FR"


def test_load_returns_defaults_on_invalid_json(tmp_path: Path) -> None:
    """Испорченный JSON → умолчания, не исключение."""
    (tmp_path / "settings.json").write_text("not valid json {{", encoding="utf-8")
    s = AppSettings.load()
    assert s.target_lang == "RU"


def test_load_returns_defaults_on_wrong_types(tmp_path: Path) -> None:
    """Неверные типы значений → умолчания."""
    (tmp_path / "settings.json").write_text('{"target_lang": 123}', encoding="utf-8")
    s = AppSettings.load()
    assert s.target_lang == "RU"


# --- Сохранение ---

def test_save_creates_file(tmp_path: Path) -> None:
    """save() создаёт файл настроек."""
    AppSettings().save()
    assert (tmp_path / "settings.json").exists()


def test_save_writes_valid_json(tmp_path: Path) -> None:
    """Файл содержит валидный JSON с нужными ключами."""
    AppSettings(target_lang="ES").save()
    data = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert data["target_lang"] == "ES"


def test_save_creates_parent_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """save() создаёт вложенные директории если их нет."""
    nested = tmp_path / "deep" / "nested" / "settings.json"
    monkeypatch.setattr(app_settings_module, "_settings_path", lambda: nested)
    AppSettings().save()
    assert nested.exists()


def test_popup_close_timeout_default() -> None:
    """popup_close_timeout по умолчанию равен 0 (отключён)."""
    s = AppSettings()
    assert s.popup_close_timeout == 0


def test_popup_close_timeout_roundtrip() -> None:
    """popup_close_timeout сохраняется и восстанавливается из JSON."""
    s = AppSettings(popup_close_timeout=10)
    s.save()
    s2 = AppSettings.load()
    assert s2.popup_close_timeout == 10


def test_selection_translate_defaults_to_false() -> None:
    """selection_translate по умолчанию отключён."""
    assert AppSettings().selection_translate is False


# --- DAY 18: новые поля ---

def test_new_fields_have_defaults() -> None:
    """selection_min_len=2, selection_cooldown_ms=500, use_system_accent=False."""
    s = AppSettings()
    assert s.selection_min_len == 2
    assert s.selection_cooldown_ms == 500
    assert s.use_system_accent is False


def test_load_tolerates_old_json_without_new_keys(tmp_path: Path) -> None:
    """Старый settings.json без новых полей грузится без ошибок, новые поля = дефолты."""
    old = {"target_lang": "DE", "theme": "light", "hotkey": "ctrl+shift+w"}
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    s = AppSettings.load()
    assert s.target_lang == "DE"
    assert s.hotkey == "ctrl+shift+w"
    assert s.selection_min_len == 2
    assert s.selection_cooldown_ms == 500
    assert s.use_system_accent is False


# --- DAY 19: lang_voice_overrides ---

def test_lang_voice_overrides_default_is_empty_dict() -> None:
    """lang_voice_overrides по умолчанию — пустой dict."""
    s = AppSettings()
    assert s.lang_voice_overrides == {}


def test_lang_voice_overrides_roundtrip() -> None:
    """lang_voice_overrides сохраняется и восстанавливается из JSON."""
    overrides = {"RU": "ru-RU-SvetlanaNeural", "DE": "de-DE-KatjaNeural"}
    s = AppSettings(lang_voice_overrides=overrides)
    s.save()
    s2 = AppSettings.load()
    assert s2.lang_voice_overrides == overrides


def test_lang_voice_overrides_missing_in_old_json_becomes_empty(tmp_path: Path) -> None:
    """Старый JSON без lang_voice_overrides → пустой dict после загрузки."""
    old = {"target_lang": "FR"}
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    s = AppSettings.load()
    assert s.lang_voice_overrides == {}
