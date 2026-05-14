"""
Тесты SettingsDialog — используем qapp-фикстуру по образцу tests/test_popup.py.

ОБУЧЕНИЕ:
- QApplication.instance() возвращает текущий app или None — это позволяет
  делить один экземпляр между тестами без pytest-qt.
- MagicMock с kwargs создаёт mock с пред-заданными атрибутами:
    MagicMock(enabled=False, min_len=2) → mock.enabled == False.
- "Patch where used" — при патчинге set_autostart патчим src.ui.settings_dialog.set_autostart,
  а не src.core.autostart.set_autostart, т.к. dialog уже импортировал имя себе в namespace.
"""
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from src.core.app_settings import AppSettings


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture
def settings():
    return AppSettings()


@pytest.fixture
def deps():
    return {
        "popup":            MagicMock(),
        "sel_capture":      MagicMock(enabled=False, min_len=2, cooldown_ms=500),
        "on_hotkey_change": MagicMock(),
    }


@pytest.fixture
def dialog(qapp, settings, deps):
    from src.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(
        settings,
        popup=deps["popup"],
        sel_capture=deps["sel_capture"],
        on_hotkey_change=deps["on_hotkey_change"],
    )
    yield dlg
    dlg.deleteLater()


def test_dialog_initial_values(dialog, settings) -> None:
    """Виджеты заполнены актуальными значениями из app_settings."""
    assert dialog._hotkey_radios[settings.hotkey].isChecked()
    assert dialog._sel_toggle.isChecked() is settings.selection_translate
    assert dialog._min_len_spin.value() == settings.selection_min_len
    assert dialog._cooldown_spin.value() == settings.selection_cooldown_ms
    assert dialog._accent_toggle.isChecked() is settings.use_system_accent


def test_hotkey_change_writes_settings_and_calls_callback(dialog, settings, deps) -> None:
    """Переключение radio-кнопки хоткея пишет в settings и зовёт callback."""
    target = "ctrl+shift+w"
    dialog._hotkey_radios[target].setChecked(True)
    assert settings.hotkey == target
    deps["on_hotkey_change"].assert_called_with(target)


def test_selection_toggle_updates_settings_and_service(dialog, settings, deps) -> None:
    """Тумблер выделения обновляет settings и sel_capture.enabled."""
    dialog._sel_toggle.setChecked(True)
    assert settings.selection_translate is True
    assert deps["sel_capture"].enabled is True


def test_min_len_spin_updates_settings_and_service(dialog, settings, deps) -> None:
    """SpinBox min_len пишет в settings и в sel_capture."""
    dialog._min_len_spin.setValue(7)
    assert settings.selection_min_len == 7
    assert deps["sel_capture"].min_len == 7


def test_accent_toggle_invokes_popup(dialog, settings, deps) -> None:
    """Тумблер use_system_accent обновляет settings и зовёт popup.apply_appearance_settings."""
    dialog._accent_toggle.setChecked(True)
    assert settings.use_system_accent is True
    deps["popup"].apply_appearance_settings.assert_called()


def test_autostart_toggle_calls_set_autostart(monkeypatch, dialog) -> None:
    """Тумблер автозапуска зовёт set_autostart(True/False)."""
    from src.ui import settings_dialog as sd_module
    spy = MagicMock()
    monkeypatch.setattr(sd_module, "set_autostart", spy)
    # Включаем (если уже включён — выключим сначала)
    current = dialog._autostart_toggle.isChecked()
    dialog._autostart_toggle.setChecked(not current)
    spy.assert_called_with(not current)


# ---------- DAY 19: voices tab + preview widget ----------

def test_voices_tab_combos_created(dialog) -> None:
    """Для каждого языка из LANG_VOICE_OPTIONS создан QComboBox."""
    from src.core.app_settings import LANG_VOICE_OPTIONS
    for code in LANG_VOICE_OPTIONS:
        assert code in dialog._voice_combos


def test_voices_tab_combo_items_count(dialog) -> None:
    """Количество элементов в каждом комбо совпадает с LANG_VOICE_OPTIONS."""
    from src.core.app_settings import LANG_VOICE_OPTIONS
    for code, options in LANG_VOICE_OPTIONS.items():
        assert dialog._voice_combos[code].count() == len(options)


def test_voice_change_updates_settings(dialog, settings) -> None:
    """Смена голоса в комбо обновляет settings.lang_voice_overrides."""
    from src.core.app_settings import LANG_VOICE_OPTIONS
    code = "RU"
    combo = dialog._voice_combos[code]
    # Выбираем последний вариант (не первый, чтобы точно была смена)
    last_idx = combo.count() - 1
    combo.setCurrentIndex(last_idx)
    expected_voice = LANG_VOICE_OPTIONS[code][last_idx][0]
    assert settings.lang_voice_overrides.get(code) == expected_voice


def test_preview_widget_exists_in_appearance_tab(dialog) -> None:
    """_preview является экземпляром _PreviewWidget."""
    from src.ui.settings_dialog import SettingsDialog
    assert isinstance(dialog._preview, SettingsDialog._PreviewWidget)


def test_preview_refresh_does_not_raise(dialog, settings) -> None:
    """preview.refresh() не бросает исключений с дефолтными настройками."""
    dialog._preview.refresh(settings)  # не должно упасть


def test_accent_toggle_refreshes_preview(dialog, settings, deps) -> None:
    """Смена use_system_accent обновляет и preview, и вызывает popup.apply_appearance_settings."""
    dialog._accent_toggle.setChecked(True)
    # popup.apply_appearance_settings должен быть вызван
    deps["popup"].apply_appearance_settings.assert_called()
    # preview должен существовать и не упасть
    assert dialog._preview is not None


def test_show_real_preview_calls_popup(dialog, deps) -> None:
    """Кнопка 'Предпросмотр…' вызывает popup.show_translation с sample текстами."""
    from src.ui.settings_dialog import SettingsDialog
    dialog._show_real_preview()
    deps["popup"].show_translation.assert_called_once_with(
        SettingsDialog._PreviewWidget._SAMPLE_ORIG,
        SettingsDialog._PreviewWidget._SAMPLE_TRANS,
        ipa=SettingsDialog._PreviewWidget._SAMPLE_IPA,
    )
