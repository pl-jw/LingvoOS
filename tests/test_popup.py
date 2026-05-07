"""
Тесты TranslationPopup.

ОБУЧЕНИЕ:
- Qt-виджеты требуют работающего QApplication — создаём его один раз для всей сессии.
- scope="session" — фикстура создаётся один раз для всего запуска pytest.
- Тестируем состояния виджетов (isVisible, text, isEnabled), не пиксели.
- QTimer.isActive() — проверяем, запущен ли таймер анимации.
- isHidden() vs isVisible(): isVisible() дочернего виджета False если родитель скрыт;
  isHidden() проверяет только собственный флаг виджета — удобно для тестов.
"""
import pytest
from PyQt6.QtWidgets import QApplication

from src.ui.popup import TranslationPopup


@pytest.fixture(scope="session")
def qapp():
    """Один QApplication на всю сессию тестов."""
    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture
def popup(qapp):
    """Свежий TranslationPopup для каждого теста."""
    p = TranslationPopup()
    yield p
    p.hide()
    p.deleteLater()


# --- Начальное состояние ---

def test_popup_initially_hidden(popup: TranslationPopup) -> None:
    """Только что созданный popup скрыт."""
    assert not popup.isVisible()


def test_play_buttons_initially_hidden(popup: TranslationPopup) -> None:
    """Обе кнопки озвучки скрыты до завершения TTS."""
    assert not popup._btn_play_src.isVisible()
    assert not popup._btn_play_tgt.isVisible()


def test_ipa_label_initially_hidden(popup: TranslationPopup) -> None:
    """IPA-метка скрыта до прихода транскрипции."""
    assert not popup._label_ipa.isVisible()


# --- start_loading ---

def test_start_loading_shows_popup(popup: TranslationPopup) -> None:
    """start_loading() делает popup видимым."""
    popup.start_loading("hello world")
    assert popup.isVisible()


def test_start_loading_sets_original_text(popup: TranslationPopup) -> None:
    """start_loading() записывает оригинальный текст в метку."""
    popup.start_loading("hello world")
    assert popup._label_original.text() == "hello world"


def test_start_loading_truncates_long_text(popup: TranslationPopup) -> None:
    """Тексты длиннее 120 символов обрезаются с «…»."""
    long_text = "a" * 150
    popup.start_loading(long_text)
    assert len(popup._label_original.text()) <= 121
    assert popup._label_original.text().endswith("…")


def test_start_loading_starts_timer(popup: TranslationPopup) -> None:
    """Анимационный таймер запускается при start_loading()."""
    popup.start_loading("test")
    assert popup._loading_timer.isActive()


def test_start_loading_uses_custom_loading_word(popup: TranslationPopup) -> None:
    """loading_word отображается вместо дефолтного «переводим»."""
    popup.start_loading("hello", loading_word="translating")
    assert popup._label_translated.text() == "translating"


def test_start_loading_hides_play_buttons(popup: TranslationPopup) -> None:
    """Обе кнопки озвучки скрыты во время загрузки."""
    popup.start_loading("test")
    assert not popup._btn_play_src.isVisible()
    assert not popup._btn_play_tgt.isVisible()


# --- show_translation ---

def test_show_translation_stops_timer(popup: TranslationPopup) -> None:
    """show_translation() останавливает анимацию загрузки."""
    popup.start_loading("hello")
    popup.show_translation("hello", "Привет")
    assert not popup._loading_timer.isActive()


def test_show_translation_sets_translated_text(popup: TranslationPopup) -> None:
    """show_translation() записывает перевод в метку."""
    popup.show_translation("hello", "Привет")
    assert popup._label_translated.text() == "Привет"


def test_show_translation_shows_ipa_when_provided(popup: TranslationPopup) -> None:
    """IPA-метка становится видимой если ipa не пустая."""
    popup.show_translation("hello", "Привет", ipa="/həlˈoʊ/")
    assert popup._label_ipa.isVisible()
    assert popup._label_ipa.text() == "/həlˈoʊ/"


def test_show_translation_hides_ipa_when_empty(popup: TranslationPopup) -> None:
    """IPA-метка скрыта если ipa пустая строка."""
    popup.show_translation("hello", "Привет", ipa="")
    assert not popup._label_ipa.isVisible()


def test_show_translation_hides_play_buttons(popup: TranslationPopup) -> None:
    """show_translation() скрывает обе кнопки (TTS ещё не готов)."""
    popup.show_translation("hello", "Привет")
    assert not popup._btn_play_src.isVisible()
    assert not popup._btn_play_tgt.isVisible()


# --- show_src_button / show_tgt_button ---

def test_show_src_button_makes_it_visible(popup: TranslationPopup) -> None:
    """show_src_button() показывает кнопку оригинала с нужным текстом."""
    popup.show_src_button("▶ EN")
    assert not popup._btn_play_src.isHidden()
    assert popup._btn_play_src.isEnabled()
    assert popup._btn_play_src.text() == "▶ EN"


def test_show_tgt_button_makes_it_visible(popup: TranslationPopup) -> None:
    """show_tgt_button() показывает кнопку перевода с нужным текстом."""
    popup.show_tgt_button("▶ RU")
    assert not popup._btn_play_tgt.isHidden()
    assert popup._btn_play_tgt.isEnabled()
    assert popup._btn_play_tgt.text() == "▶ RU"


def test_show_play_buttons_makes_both_visible(popup: TranslationPopup) -> None:
    """show_play_buttons() показывает обе кнопки сразу."""
    popup.show_play_buttons("▶ EN", "▶ RU")
    assert not popup._btn_play_src.isHidden()
    assert not popup._btn_play_tgt.isHidden()


# --- enable_src_button / enable_tgt_button ---

def test_enable_src_button_restores_state(popup: TranslationPopup) -> None:
    """enable_src_button() возвращает кнопке текст и активность."""
    popup.show_src_button("▶ EN")
    popup._btn_play_src.setEnabled(False)
    popup._btn_play_src.setText("▶ …")

    popup.enable_src_button()

    assert popup._btn_play_src.isEnabled()
    assert popup._btn_play_src.text() == "▶ EN"


def test_enable_tgt_button_restores_state(popup: TranslationPopup) -> None:
    """enable_tgt_button() возвращает кнопке текст и активность."""
    popup.show_tgt_button("▶ RU")
    popup._btn_play_tgt.setEnabled(False)
    popup._btn_play_tgt.setText("▶ …")

    popup.enable_tgt_button()

    assert popup._btn_play_tgt.isEnabled()
    assert popup._btn_play_tgt.text() == "▶ RU"


# --- Генерационный счётчик (логика в main.py, тестируем паттерн) ---

def test_generation_counter_discards_stale_result() -> None:
    """Если gen != current_gen — результат не должен применяться."""
    current_gen: list[int] = [0]
    applied: list[int] = []

    def pipeline(gen: int) -> None:
        # Симулируем: пока этот worker выполнялся, пришёл новый запрос
        if gen == current_gen[0]:
            applied.append(gen)

    current_gen[0] = 1
    gen1 = current_gen[0]

    # Новый запрос — счётчик вырос
    current_gen[0] = 2
    gen2 = current_gen[0]

    # worker первого запроса завершается — результат устарел
    pipeline(gen1)
    assert applied == []

    # worker второго запроса завершается — результат актуален
    pipeline(gen2)
    assert applied == [2]
