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
from PyQt6.QtCore import Qt, QEvent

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


# --- Кнопка «Копировать» ---

def test_copy_button_initially_hidden(popup: TranslationPopup) -> None:
    """Кнопка копирования скрыта до появления перевода."""
    assert not popup._btn_copy.isVisible()


def test_copy_button_shown_after_translation(popup: TranslationPopup) -> None:
    """show_translation() показывает кнопку копирования."""
    popup.show_translation("hello", "Привет")
    assert not popup._btn_copy.isHidden()


def test_copy_button_hidden_during_loading(popup: TranslationPopup) -> None:
    """start_loading() скрывает кнопку копирования."""
    popup.show_translation("hello", "Привет")
    popup.start_loading("new text")
    assert popup._btn_copy.isHidden()


def test_copy_button_hidden_for_empty_translation(popup: TranslationPopup) -> None:
    """Пустой перевод — кнопка скрыта."""
    popup.show_translation("hello", "")
    assert popup._btn_copy.isHidden()


def test_copy_button_stores_translated_text(popup: TranslationPopup) -> None:
    """Кнопка хранит текущий перевод для копирования."""
    popup.show_translation("hello", "Привет")
    assert popup._translated_text == "Привет"


def test_copy_button_changes_text_on_click(qapp, popup: TranslationPopup) -> None:
    """При клике текст кнопки меняется на «✓ Скопировано»."""
    popup.show_translation("hello", "Привет")
    popup._on_copy_clicked()
    assert popup._btn_copy.text() == "✓ Скопировано"
    assert not popup._btn_copy.isEnabled()


def test_copy_button_copies_to_clipboard(qapp, popup: TranslationPopup) -> None:
    """При клике текст перевода попадает в буфер обмена."""
    popup.show_translation("hello", "Привет")
    popup._on_copy_clicked()
    assert qapp.clipboard().text() == "Привет"


def test_copy_button_updates_on_new_translation(popup: TranslationPopup) -> None:
    """После нового перевода кнопка сохраняет актуальный текст."""
    popup.show_translation("hello", "Привет")
    popup.show_translation("world", "Мир")
    assert popup._translated_text == "Мир"


def test_set_ipa_shows_label(popup: TranslationPopup) -> None:
    """set_ipa() делает IPA-метку видимой и устанавливает текст."""
    popup.show_translation("hello", "Привет")
    popup.set_ipa("/həlˈoʊ/")
    assert not popup._label_ipa.isHidden()
    assert popup._label_ipa.text() == "/həlˈoʊ/"


def test_set_ipa_ignores_empty(popup: TranslationPopup) -> None:
    """set_ipa() с пустой строкой не меняет видимость метки."""
    popup.show_translation("hello", "Привет")
    assert popup._label_ipa.isHidden()
    popup.set_ipa("")
    assert popup._label_ipa.isHidden()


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


# --- Pin button ---

def test_pin_button_initially_unpinned(popup: TranslationPopup) -> None:
    """По умолчанию кнопка показывает незакреплённое состояние."""
    assert popup._btn_pin.text() == "○"
    assert popup.is_pinned is False


def test_pin_button_toggles_to_pinned(popup: TranslationPopup) -> None:
    """После первого клика попап закреплён."""
    popup._on_pin_clicked()
    assert popup._btn_pin.text() == "●"
    assert popup.is_pinned is True


def test_pin_button_toggles_back(popup: TranslationPopup) -> None:
    """Второй клик снимает закрепление."""
    popup._on_pin_clicked()
    popup._on_pin_clicked()
    assert popup._btn_pin.text() == "○"
    assert popup.is_pinned is False


def test_start_loading_resets_user_resized_when_unpinned(popup: TranslationPopup) -> None:
    """start_loading() сбрасывает _user_resized если попап не закреплён."""
    popup._user_resized = True
    popup.start_loading("hello")
    assert popup._user_resized is False


def test_start_loading_preserves_user_resized_when_pinned(popup: TranslationPopup) -> None:
    """start_loading() не трогает _user_resized если попап закреплён."""
    popup._on_pin_clicked()  # pin it
    popup._user_resized = True
    popup.start_loading("hello")
    assert popup._user_resized is True


# --- Fade-in animation ---

# --- Auto-close timer ---

def test_arm_close_timer_starts(popup: TranslationPopup) -> None:
    """arm_close_timer(5) запускает таймер."""
    popup.arm_close_timer(5)
    assert popup._close_timer.isActive()


def test_arm_close_timer_zero_noop(popup: TranslationPopup) -> None:
    """arm_close_timer(0) не запускает таймер."""
    popup.arm_close_timer(0)
    assert not popup._close_timer.isActive()


def test_arm_close_timer_noop_when_pinned(popup: TranslationPopup) -> None:
    """arm_close_timer не запускается когда popup закреплён."""
    popup._btn_pin.click()   # pinned = True
    popup.arm_close_timer(5)
    assert not popup._close_timer.isActive()


def test_start_loading_stops_close_timer(popup: TranslationPopup) -> None:
    """start_loading() останавливает ожидающий таймер закрытия."""
    popup.arm_close_timer(10)
    assert popup._close_timer.isActive()
    popup.start_loading("new text")
    assert not popup._close_timer.isActive()


def test_mouse_move_resets_close_timer(popup: TranslationPopup) -> None:
    """Движение мыши над popup сбрасывает (перезапускает) таймер закрытия."""
    from unittest.mock import MagicMock
    from PyQt6.QtCore import QPoint
    popup.arm_close_timer(5)
    mock_event = MagicMock()
    mock_event.buttons.return_value = Qt.MouseButton.NoButton
    mock_event.position.return_value.toPoint.return_value = QPoint(50, 50)
    popup.mouseMoveEvent(mock_event)
    assert popup._close_timer.isActive()


# --- Fade-in animation ---

def test_fade_anim_starts_on_show(popup: TranslationPopup) -> None:
    """_fade_anim запускается при первом показе popup."""
    from PyQt6.QtCore import QAbstractAnimation
    assert not popup.isVisible()
    popup.start_loading("test")
    assert popup._fade_anim.state() == QAbstractAnimation.State.Running


def test_fade_anim_skipped_when_already_visible(popup: TranslationPopup) -> None:
    """Если popup уже видим (pinned), анимация пропускается — opacity сразу 1.0."""
    popup._on_pin_clicked()   # pinned=True
    popup.start_loading("first")
    popup._fade_anim.stop()
    popup.setWindowOpacity(1.0)
    # Второй вызов — popup уже visible
    popup.start_loading("second")
    assert popup.windowOpacity() == 1.0


# --- TTS state machine ---

def test_src_click_idle_goes_playing(popup: TranslationPopup) -> None:
    """Клик по src-кнопке в состоянии idle → state=playing, текст ⏸."""
    called = []
    popup.show_src_button("▶ EN")
    popup.set_src_callback(lambda: called.append(1))
    popup._on_src_clicked()
    assert popup._src_state == "playing"
    assert popup._btn_play_src.text() == "⏸ EN"
    assert called == [1]


def test_src_click_playing_goes_paused(popup: TranslationPopup) -> None:
    """Клик по src-кнопке в состоянии playing → state=paused, текст ▶."""
    paused = []
    popup.show_src_button("▶ EN")
    popup._src_state = "playing"
    popup.set_src_pause_callback(lambda: paused.append(1))
    popup._on_src_clicked()
    assert popup._src_state == "paused"
    assert popup._btn_play_src.text() == "▶ EN"
    assert paused == [1]


def test_src_click_paused_goes_playing(popup: TranslationPopup) -> None:
    """Клик по src-кнопке в состоянии paused → state=playing, текст ⏸."""
    resumed = []
    popup.show_src_button("▶ EN")
    popup._src_state = "paused"
    popup.set_src_unpause_callback(lambda: resumed.append(1))
    popup._on_src_clicked()
    assert popup._src_state == "playing"
    assert popup._btn_play_src.text() == "⏸ EN"
    assert resumed == [1]


def test_enable_src_resets_to_idle(popup: TranslationPopup) -> None:
    """enable_src_button() сбрасывает state в idle и восстанавливает текст."""
    popup.show_src_button("▶ EN")
    popup._src_state = "playing"
    popup.enable_src_button()
    assert popup._src_state == "idle"
    assert popup._btn_play_src.text() == "▶ EN"


# --- DAY 18: auto theme + system accent ---

def test_apply_theme_auto_resolves_to_system(monkeypatch, popup: TranslationPopup) -> None:
    """theme='auto' резолвится через system_theme.read_system_theme_mode."""
    from src.core import system_theme
    monkeypatch.setattr(system_theme, "read_system_theme_mode", lambda: "light")
    popup.apply_theme("auto")
    assert popup._current_theme == "auto"
    # Светлая тема — фон НЕ #1E1E2E (тёмный)
    assert popup._bg.name().lower() != "#1e1e2e"


def test_apply_appearance_settings_uses_system_accent(monkeypatch, popup: TranslationPopup) -> None:
    """use_system_accent=True → _accent_override берётся из read_accent_color."""
    from src.core import system_theme
    monkeypatch.setattr(system_theme, "read_accent_color", lambda: "#FF5733")

    class FakeSettings:
        theme = "dark"
        use_system_accent = True

    popup.apply_appearance_settings(FakeSettings())
    assert popup._accent_override == "#FF5733"


def test_apply_appearance_settings_no_override_when_flag_off(popup: TranslationPopup) -> None:
    """use_system_accent=False → _accent_override остаётся None."""
    class FakeSettings:
        theme = "dark"
        use_system_accent = False
    popup.apply_appearance_settings(FakeSettings())
    assert popup._accent_override is None


def test_force_topmost_called_on_show_and_translation(monkeypatch, popup: TranslationPopup) -> None:
    """_force_topmost() вызывается при загрузке, показе перевода и событии показа."""
    called_count = 0

    def mock_force_topmost():
        nonlocal called_count
        called_count += 1

    monkeypatch.setattr(popup, "_force_topmost", mock_force_topmost)

    # 1. Загрузка
    popup.start_loading("test")
    assert called_count >= 1

    # Сбросим счетчик
    called_count = 0

    # 2. Показ перевода
    popup.show_translation("test", "тест")
    assert called_count >= 1


def test_minimize_button_calls_show_minimized(monkeypatch, popup: TranslationPopup) -> None:
    """Клик по кнопке сворачивания вызывает showMinimized."""
    minimized_called = False
    def mock_show_minimized():
        nonlocal minimized_called
        minimized_called = True

    monkeypatch.setattr(popup, "showMinimized", mock_show_minimized)
    popup._btn_min.click()
    assert minimized_called


def test_maximize_button_toggles_maximize(popup: TranslationPopup) -> None:
    """Клик по кнопке разворачивания переключает максимизированное состояние."""
    assert not popup.isMaximized()
    
    popup._btn_max.click()
    assert popup.isMaximized()
    assert popup._btn_max.text() == "⧉"
    assert popup._btn_max.toolTip() == "Восстановить"

    popup._btn_max.click()
    assert not popup.isMaximized()
    assert popup._btn_max.text() == "□"
    assert popup._btn_max.toolTip() == "Развернуть"


def test_double_click_toggles_maximize(popup: TranslationPopup) -> None:
    """Двойной клик по попапу переключает максимизированное состояние."""
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtCore import QPointF
    
    assert not popup.isMaximized()

    # Симулируем двойной клик левой кнопкой мыши по центру
    event = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(100, 50),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier
    )
    popup.mouseDoubleClickEvent(event)
    assert popup.isMaximized()

    popup.mouseDoubleClickEvent(event)
    assert not popup.isMaximized()


def test_drag_maximized_restores_window(popup: TranslationPopup) -> None:
    """Перетаскивание максимизированного окна восстанавливает его."""
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtCore import QPointF

    popup.showMaximized()
    assert popup.isMaximized()

    # Нажатие кнопки мыши
    press_event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(100, 50),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier
    )
    popup.mousePressEvent(press_event)

    # Перемещение
    move_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(110, 60),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier
    )
    popup.mouseMoveEvent(move_event)
    
    assert not popup.isMaximized()


def test_start_loading_restores_minimized_or_maximized(popup: TranslationPopup) -> None:
    """start_loading() восстанавливает свернутое или максимизированное (если не pinned) окно."""
    # 1. Свернутое окно
    popup.showMinimized()
    popup.start_loading("test")
    assert not popup.isMinimized()

    # 2. Максимизированное не-pinned окно
    popup.showMaximized()
    assert popup.isMaximized()
    popup.start_loading("test")
    assert not popup.isMaximized()

    # 3. Максимизированное pinned окно должно оставаться максимизированным
    popup._on_pin_clicked()  # pin it
    popup.showMaximized()
    assert popup.isMaximized()
    popup.start_loading("test")
    assert popup.isMaximized()

