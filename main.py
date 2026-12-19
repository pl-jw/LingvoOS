"""
LingvoOS — точка входа в приложение.

Цепочка обработки по хоткею Ctrl+Shift+Q:
  1. CaptureService (pynput-поток) захватывает текст из буфера обмена.
  2. capture_bridge.text_captured (сигнал) → on_captured() в главном потоке.
  3. Popup сразу показывает оригинал + анимацию загрузки.
  4. Worker (Фаза 1): translate → pipeline_bridge.result_ready → popup показывает перевод СРАЗУ.
  5. Worker (Фаза 2): IPA (eSpeak) → ipa_bridge.ipa_ready → popup обновляет транскрипцию.
  6. Worker (Фаза 3): TTS src + tgt → audio_bridge.src_ready / tgt_ready → кнопки появляются по готовности.
  6. При нажатии кнопки → tts_bridge.play_src_done / play_tgt_done → enable button.
"""
import sys
import signal
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PyQt6.QtCore import QObject, pyqtSignal, Qt, QTimer
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont, QActionGroup
from loguru import logger

from src.config import settings
from src.utils.logger import setup_logger
from src.utils.net import prefer_ipv4
from src.ui.popup import TranslationPopup
from src.ui.screenshot_overlay import ScreenshotOverlay
from src.core.capture import (
    CaptureService, SelectionCaptureService, DoubleCCService, HotkeyTrigger,
)
from src.core.translator import Translator, TranslationResult
from src.core.phonetics import Phonetics
from src.core.tts import TTS, init_pygame_mixer
from src.core.history import TranslationHistory
from src.core.stats import TranslationStats
from src.core.dictionary import Dictionary
from src.core.dict_progress import DictionaryProgress
from src.core.theme_watcher import ThemeWatcher
from src.core import ocr
from src.core.app_settings import (
    AppSettings, LANGUAGES, TTS_VOICES, LANG_VOICES, THEMES, SRC_VOICES, LOADING_WORDS,
)


# ---------------------------------------------------------------------------
# Сигнальные мосты
# ---------------------------------------------------------------------------

class CaptureBridge(QObject):
    text_captured = pyqtSignal(str)


class PipelineResult:
    def __init__(
        self,
        translation: TranslationResult,
        ipa: str,
        audio_path_src: Optional[Path],
        audio_path_tgt: Optional[Path],
        display_original: str = "",
    ) -> None:
        self.translation = translation
        self.ipa = ipa
        self.audio_path_src = audio_path_src
        self.audio_path_tgt = audio_path_tgt
        self.display_original = display_original or translation.source_text


class PipelineBridge(QObject):
    result_ready = pyqtSignal(object)


class TtsBridge(QObject):
    play_src_done = pyqtSignal()
    play_tgt_done = pyqtSignal()


class AudioReadyBridge(QObject):
    src_ready = pyqtSignal(object, str)   # (Path, button_label)
    tgt_ready = pyqtSignal(object, str)   # (Path, button_label)


class IpaBridge(QObject):
    ipa_ready = pyqtSignal(str)


class ScreenshotBridge(QObject):
    trigger = pyqtSignal()   # хоткей нажат в фоновом потоке → открыть оверлей в главном


# ---------------------------------------------------------------------------
# Иконка трея (рисуем программно)
# ---------------------------------------------------------------------------

def _create_tray_icon() -> QIcon:
    import sys as _sys
    candidates = [
        # PyInstaller 6+: datas → _internal/ (sys._MEIPASS)
        Path(getattr(_sys, "_MEIPASS", "")) / "resources" / "icon.ico",
        settings.resources_dir / "icon.ico",  # dev mode
    ]
    for ico_path in candidates:
        if ico_path.exists():
            icon = QIcon(str(ico_path))
            if not icon.isNull():
                return icon
    # fallback: рисуем программно
    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#89B4FA"))
    painter.setPen(QColor(0, 0, 0, 0))
    painter.drawEllipse(1, 1, 30, 30)
    painter.setPen(QColor("#1E1E2E"))
    font = QFont("Segoe UI", 15, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "L")
    painter.end()
    return QIcon(pixmap)


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# main()
# ---------------------------------------------------------------------------

def main() -> int:
    setup_logger()
    prefer_ipv4()   # до первого сетевого запроса: IPv6 у пользователя не работает
    logger.info("=" * 50)
    logger.info("LingvoOS starting...")
    # Модуль ocr импортируется выше, ДО настройки логгера, поэтому его собственные
    # сообщения в файл не попадают. Дублируем состояние здесь: иначе сбой OCR в
    # собранном exe остаётся полностью немым (так он и прожил незамеченным).
    if ocr.is_available():
        logger.info("OCR доступен, языки: " + ", ".join(ocr.available_languages()))
    else:
        logger.warning(f"OCR недоступен: {ocr.unavailable_reason()}")

    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication(sys.argv)
    app.setApplicationName("LingvoOS")
    app.setQuitOnLastWindowClosed(False)

    # --- Компоненты ---
    app_settings = AppSettings.load()
    popup        = TranslationPopup()
    popup.apply_appearance_settings(app_settings)
    popup.apply_font_settings(app_settings)
    translator   = Translator(api_key=settings.deepl_api_key, gemini_api_key=settings.gemini_api_key)
    translator.engine = app_settings.translation_engine
    phonetics    = Phonetics()
    tts          = TTS(voice=app_settings.tts_voice)
    mixer_ok     = init_pygame_mixer()
    history      = TranslationHistory.load(max_size=100)
    stats        = TranslationStats.load()
    dictionary   = Dictionary.load()
    progress     = DictionaryProgress.load()

    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pipeline")

    _session_count: list[int] = [0]

    capture_bridge  = CaptureBridge()
    pipeline_bridge = PipelineBridge()
    tts_bridge      = TtsBridge()
    audio_bridge    = AudioReadyBridge()
    ipa_bridge      = IpaBridge()

    _current_gen: list[int] = [0]

    # --- Системный трей ---
    tray = QSystemTrayIcon(_create_tray_icon(), app)
    tray.setToolTip("LingvoOS — Ctrl+Shift+Q")

    tray_menu = QMenu()

    title_act = tray_menu.addAction("LingvoOS")
    title_act.setEnabled(False)
    tray_menu.addSeparator()

    # --- Single Instance Mechanism (Одно запущенное приложение) ---
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket

    socket_name = "LingvoOS_SingleInstance_Socket_v1"
    single_socket = QLocalSocket()
    single_socket.connectToServer(socket_name)
    if single_socket.waitForConnected(500):
        # Если экземпляр уже работает — просим его развернуть главное окно и выходим
        single_socket.write(b"SHOW")
        single_socket.waitForBytesWritten(1000)
        single_socket.disconnectFromServer()
        sys.exit(0)

    # Иначе поднимаем локальный сервер
    local_server = QLocalServer()
    QLocalServer.removeServer(socket_name)
    local_server.listen(socket_name)

    # Автозапуск dubbing-сервера для озвучки видео (расширение само его запустить
    # не может). Поднимаем только в главном экземпляре; гасим при выходе.
    from src.core import dubbing_launcher
    _dubbing_proc = dubbing_launcher.start_server()

    # ── Главное окно ──
    _mw: list = []   # ссылка на открытое главное окно (0 или 1 элемент)

    def open_main_window() -> None:
        from src.ui.main_window import MainWindow
        if _mw:
            w = _mw[0]
            if w.isMinimized():
                w.showNormal()
            w.show()
            w.raise_()
            w.activateWindow()
            return
        w = MainWindow(
            history=history,
            stats=stats,
            dictionary=dictionary,
            app_settings=app_settings,
            progress=progress,
            translator=translator,
            phonetics=phonetics,
            tts=tts,
            executor=executor,
        )
        if app_settings.main_win_w > 0:
            w.setGeometry(
                app_settings.main_win_x, app_settings.main_win_y,
                app_settings.main_win_w, app_settings.main_win_h,
            )
            from PyQt6.QtCore import QPoint
            geo = w.geometry()
            title_mid = QPoint(geo.x() + geo.width() // 2, geo.y())
            on_screen = any(
                s.availableGeometry().contains(title_mid)
                for s in QApplication.screens()
            )
            if not on_screen:
                avail = QApplication.primaryScreen().availableGeometry()
                w.move(
                    avail.x() + (avail.width() - geo.width()) // 2,
                    avail.y() + (avail.height() - geo.height()) // 2,
                )
        w.destroyed.connect(lambda: _mw.clear())
        _mw.append(w)
        w.show()
        w.raise_()
        w.activateWindow()

    def handle_single_instance() -> None:
        conn = local_server.nextPendingConnection()
        if conn:
            conn.waitForReadyRead(500)
            cmd = conn.readAll().data().decode("utf-8", errors="ignore")
            if "SHOW" in cmd:
                open_main_window()
            conn.disconnectFromServer()

    local_server.newConnection.connect(handle_single_instance)

    tray_menu.addAction("Главное окно…").triggered.connect(open_main_window)
    tray_menu.addSeparator()

    # ── Подменю «Язык перевода» ──
    lang_menu  = tray_menu.addMenu("Язык перевода")
    lang_group = QActionGroup(lang_menu)
    lang_group.setExclusive(True)
    for code, label in LANGUAGES:
        act = lang_menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(code == app_settings.target_lang)
        act.setData(code)
        lang_group.addAction(act)

    def on_lang_changed(action) -> None:
        app_settings.target_lang = action.data()
        app_settings.save()
        logger.info(f"Язык перевода: {app_settings.target_lang}")

    lang_group.triggered.connect(on_lang_changed)

    # ── Подменю «Голос английского» ──
    voice_menu  = tray_menu.addMenu("Голос английского")
    voice_group = QActionGroup(voice_menu)
    voice_group.setExclusive(True)
    for voice_id, voice_label in TTS_VOICES:
        act = voice_menu.addAction(voice_label)
        act.setCheckable(True)
        act.setChecked(voice_id == app_settings.tts_voice)
        act.setData(voice_id)
        voice_group.addAction(act)

    def on_voice_changed(action) -> None:
        app_settings.tts_voice = action.data()
        tts.voice = action.data()   # меняем голос «на ходу»
        app_settings.save()
        logger.info(f"Голос TTS: {app_settings.tts_voice}")

    voice_group.triggered.connect(on_voice_changed)

    # ── Подменю «Движок перевода» (ручной выбор) ──
    _ENGINES = [
        ("auto",   "Авто (DeepL → Gemini → Google)"),
        ("deepl",  "DeepL"),
        ("gemini", "Gemini"),
        ("google", "Google"),
        ("argos",  "Argos (локально, без лимитов)"),
    ]
    engine_menu = tray_menu.addMenu("Движок перевода")
    engine_group = QActionGroup(engine_menu)
    engine_group.setExclusive(True)
    for code, label in _ENGINES:
        act = engine_menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(code == app_settings.translation_engine)
        act.setData(code)
        engine_group.addAction(act)

    def on_engine_changed(action) -> None:
        app_settings.translation_engine = action.data()
        translator.engine = action.data()
        app_settings.save()
        logger.info(f"Движок перевода: {app_settings.translation_engine}")

    engine_group.triggered.connect(on_engine_changed)

    # ── Тема ──
    theme_menu  = tray_menu.addMenu("Тема")
    theme_group = QActionGroup(theme_menu)
    theme_group.setExclusive(True)
    for theme_id, theme_label in THEMES:
        act = theme_menu.addAction(theme_label)
        act.setCheckable(True)
        act.setChecked(theme_id == app_settings.theme)
        act.setData(theme_id)
        theme_group.addAction(act)

    def on_theme_changed(action) -> None:
        app_settings.theme = action.data()
        app_settings.save()
        popup.apply_appearance_settings(app_settings)
        logger.info(f"Тема: {app_settings.theme}")

    theme_group.triggered.connect(on_theme_changed)

    tray_menu.addSeparator()

    # ── Настройки… ── (хоткей / выделение / закрытие / шрифты / автозапуск)
    _sw: list = []   # одно открытое окно настроек

    def open_settings() -> None:
        from src.ui.settings_dialog import SettingsDialog
        if _sw:
            _sw[0].raise_()
            _sw[0].activateWindow()
            return
        dlg = SettingsDialog(
            app_settings,
            popup=popup,
            sel_capture=sel_capture,
            on_hotkey_change=_start_capture,
        )
        dlg.finished.connect(lambda _: _sw.clear())
        _sw.append(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    tray_menu.addAction("Настройки…").triggered.connect(open_settings)

    # ── Автозапуск при входе в Windows (галочка вкл/выкл; та же опция есть и в Настройках) ──
    from src.core.autostart import is_autostart_enabled, set_autostart
    autostart_act = tray_menu.addAction("Запуск при старте Windows")
    autostart_act.setCheckable(True)
    autostart_act.setChecked(is_autostart_enabled())

    def _toggle_autostart(checked: bool) -> None:
        set_autostart(checked)
        # перечитываем реальное состояние (на случай ошибки записи в реестр)
        autostart_act.setChecked(is_autostart_enabled())

    autostart_act.triggered.connect(_toggle_autostart)
    # держим галочку в трее в актуальном состоянии (могли переключить в Настройках)
    tray_menu.aboutToShow.connect(lambda: autostart_act.setChecked(is_autostart_enabled()))

    # ── Статистика ──
    def show_stats() -> None:
        from PyQt6.QtWidgets import QMessageBox
        top = stats.top_langs()
        if top:
            langs_lines = "\n".join(
                f"  {lang}: {count} пер." for lang, count in top
            )
            langs_text = f"<br><b>Топ языков:</b><br><pre>{langs_lines}</pre>"
        else:
            langs_text = ""
        msg = QMessageBox()
        msg.setWindowTitle("Статистика LingvoOS")
        msg.setTextFormat(Qt.TextFormat.RichText)
        msg.setText(
            f"<b>За сессию:</b> {stats.session_words} слов<br>"
            f"<b>Всего (за всё время):</b> {stats.total_words} слов"
            f"{langs_text}"
        )
        msg.exec()

    tray_menu.addAction("Статистика…").triggered.connect(show_stats)

    tray_menu.addSeparator()

    # ── История ──
    _hw: list = []   # ссылка на открытое окно истории (0 или 1 элемент)

    def open_history_window() -> None:
        from src.ui.history_window import HistoryWindow
        if _hw:
            _hw[0].raise_()
            _hw[0].activateWindow()
            return
        w = HistoryWindow(history, theme=app_settings.theme)
        w.entry_selected.connect(
            lambda orig, trans: popup.show_translation(orig, trans)
        )
        # Восстанавливаем сохранённую геометрию
        if app_settings.history_win_w > 0:
            w.setGeometry(
                app_settings.history_win_x, app_settings.history_win_y,
                app_settings.history_win_w, app_settings.history_win_h,
            )
        def _on_hw_finished() -> None:
            if _hw:
                geo = _hw[0].geometry()
                app_settings.history_win_x = geo.x()
                app_settings.history_win_y = geo.y()
                app_settings.history_win_w = geo.width()
                app_settings.history_win_h = geo.height()
                app_settings.save()
            _hw.clear()
        w.finished.connect(lambda _: _on_hw_finished())
        _hw.append(w)
        w.show()

    def open_history_search() -> None:
        """Открывает окно истории с фокусом на поле поиска."""
        open_history_window()
        if _hw:
            _hw[0].focus_search()

    history_menu = tray_menu.addMenu("История")
    _empty_act = history_menu.addAction("(пусто)")
    _empty_act.setEnabled(False)

    tray_menu.addSeparator()

    def show_about() -> None:
        from PyQt6.QtWidgets import QMessageBox
        msg = QMessageBox()
        msg.setWindowTitle("О LingvoOS")
        msg.setTextFormat(Qt.TextFormat.RichText)
        msg.setText(
            "<b>LingvoOS</b> — переводчик с озвучкой<br><br>"
            "Скопируй текст → <b>Ctrl+Shift+Q</b> → перевод<br><br>"
            "Перевод: DeepL API<br>"
            "Озвучка: Microsoft Edge TTS<br>"
            "Транскрипция: eSpeak-NG<br><br>"
            "© 2026"
        )
        msg.exec()

    tray_menu.addAction("О программе").triggered.connect(show_about)
    tray_menu.addSeparator()
    tray_menu.addAction("Выход").triggered.connect(app.quit)

    def on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            open_history_window()

    tray.activated.connect(on_tray_activated)
    tray.setContextMenu(tray_menu)
    tray.show()

    # Уведомление при первом запуске (через 1.5 с после старта)
    QTimer.singleShot(1500, lambda: tray.showMessage(
        "LingvoOS готов",
        "Скопируй текст → Ctrl+Shift+Q → перевод",
        QSystemTrayIcon.MessageIcon.Information,
        3000,
    ))

    # --- Обновление подменю истории ---
    def _rebuild_history_menu() -> None:
        history_menu.clear()
        entries = history.entries
        if not entries:
            act = history_menu.addAction("(пусто)")
            act.setEnabled(False)
            return
        for entry in entries[:10]:   # в трее — последние 10
            orig_p  = entry.original[:22]   + "…" if len(entry.original)   > 22 else entry.original
            trans_p = entry.translated[:22] + "…" if len(entry.translated) > 22 else entry.translated
            act = history_menu.addAction(f"{orig_p}  →  {trans_p}")
            act.triggered.connect(
                lambda checked, e=entry: popup.show_translation(e.original, e.translated)
            )
        if len(entries) > 0:
            history_menu.addSeparator()
            history_menu.addAction("Поиск в истории…").triggered.connect(open_history_search)
            history_menu.addAction("Открыть все…").triggered.connect(open_history_window)

    # --- Слоты ---

    def on_result(result: PipelineResult) -> None:
        trans = result.translation
        popup.show_translation(
            original=result.display_original,
            translated=trans.translated_text,
            ipa=result.ipa,
        )
        popup.arm_close_timer(app_settings.popup_close_timeout)
        if not trans.is_error:
            history.add(
                trans.source_text, trans.translated_text,
                source_lang=trans.source_lang,
                target_lang=trans.target_lang,
            )
            history.save()
            _rebuild_history_menu()
            if _hw and _hw[0].isVisible():
                _hw[0].populate()
            if _mw and _mw[0].isVisible():
                _mw[0].populate_history()
            stats.add(trans.source_text, trans.target_lang)
            stats.save()
            total = sum(stats.lang_counts.values())
            if total in _MILESTONES:
                QTimer.singleShot(600, lambda t=total: tray.showMessage(
                    "LingvoOS",
                    f"Уже {t} переводов!",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                ))
            _session_count[0] += 1
            tray.setToolTip(f"LingvoOS — переведено: {_session_count[0]}")

    def on_src_audio_ready(audio_path: Path, label: str) -> None:
        if not mixer_ok:
            return
        def play_src() -> None:
            def _task() -> None:
                if tts.play(audio_path):
                    tts_bridge.play_src_done.emit()
            executor.submit(_task)
        popup.set_src_callback(play_src)
        popup.set_src_pause_callback(tts.pause)
        popup.set_src_unpause_callback(tts.unpause)
        popup.show_src_button(label)

    def on_tgt_audio_ready(audio_path: Path, label: str) -> None:
        if not mixer_ok:
            return
        def play_tgt() -> None:
            def _task() -> None:
                if tts.play(audio_path):
                    tts_bridge.play_tgt_done.emit()
            executor.submit(_task)
        popup.set_tgt_callback(play_tgt)
        popup.set_tgt_pause_callback(tts.pause)
        popup.set_tgt_unpause_callback(tts.unpause)
        popup.show_tgt_button(label)

    def on_src_done() -> None:
        popup.enable_src_button()

    def on_tgt_done() -> None:
        popup.enable_tgt_button()

    _MILESTONES = frozenset({10, 25, 50, 100, 250, 500, 1000})

    def on_captured(text: str) -> None:
        _current_gen[0] += 1
        gen = _current_gen[0]
        tts.stop()   # новый запрос — прерываем воспроизведение предыдущего перевода

        loading_word = LOADING_WORDS.get(app_settings.target_lang, "translating")
        popup.start_loading(text, loading_word=loading_word)

        translate_text = text

        def pipeline_task() -> None:
            try:
                # ── Фаза 1: только перевод → показываем popup немедленно ──
                translation = translator.translate(translate_text, target_lang=app_settings.target_lang)

                if gen == _current_gen[0]:
                    pipeline_bridge.result_ready.emit(
                        PipelineResult(translation=translation, ipa="",
                                       audio_path_src=None, audio_path_tgt=None,
                                       display_original=text)
                    )

                if translation.is_error:
                    return

                # ── Фаза 2: IPA (eSpeak — медленный subprocess) ──
                if len(translate_text) <= 200 and gen == _current_gen[0]:
                    ipa = phonetics.transcribe(translate_text)
                    if ipa and gen == _current_gen[0]:
                        ipa_bridge.ipa_ready.emit(ipa)

                # ── Фаза 3: TTS в фоне — кнопки появятся по готовности ──
                detected_src = translation.source_lang.upper()
                if detected_src.startswith("EN"):
                    src_voice = tts.voice
                else:
                    src_voice = SRC_VOICES.get(detected_src, tts.voice)
                logger.debug(f"Detected src lang: {detected_src!r}, voice: {src_voice!r}")

                audio_path_src = tts.synthesize(translate_text, voice=src_voice)
                logger.debug(f"TTS src: {audio_path_src}")
                if audio_path_src and gen == _current_gen[0]:
                    src_label = f"▶ {detected_src.split('-')[0]}"
                    audio_bridge.src_ready.emit(audio_path_src, src_label)

                tgt_lang = app_settings.target_lang
                tgt_voice = (
                    app_settings.lang_voice_overrides.get(tgt_lang)
                    or LANG_VOICES.get(tgt_lang)
                )
                logger.debug(f"TTS tgt voice for {tgt_lang!r}: {tgt_voice!r}")
                if tgt_voice:
                    audio_path_tgt = tts.synthesize(
                        translation.translated_text, voice=tgt_voice
                    )
                    logger.debug(f"TTS tgt: {audio_path_tgt}")
                    if audio_path_tgt and gen == _current_gen[0]:
                        audio_bridge.tgt_ready.emit(audio_path_tgt, f"▶ {tgt_lang}")

            except Exception as exc:
                logger.exception(f"pipeline_task crashed: {exc}")

        executor.submit(pipeline_task)

    # --- Связываем сигналы и слоты ---
    capture_bridge.text_captured.connect(on_captured)
    popup.closed.connect(tts.stop)   # × закрыл попап → останавливаем озвучку
    pipeline_bridge.result_ready.connect(on_result)
    ipa_bridge.ipa_ready.connect(popup.set_ipa)
    audio_bridge.src_ready.connect(on_src_audio_ready)
    audio_bridge.tgt_ready.connect(on_tgt_audio_ready)
    tts_bridge.play_src_done.connect(on_src_done)
    tts_bridge.play_tgt_done.connect(on_tgt_done)

    # --- Захват хоткея ---
    _capture: list[CaptureService] = []

    def _start_capture(hotkey: str) -> None:
        if _capture:
            _capture[0].stop()
            _capture.clear()
        c = CaptureService(hotkey=hotkey)
        c.on_capture(capture_bridge.text_captured.emit)
        c.start()
        _capture.append(c)
        logger.info(f"Listening for hotkey: {hotkey}")

    _start_capture(app_settings.hotkey)

    # --- Захват по выделению ---
    sel_capture = SelectionCaptureService(
        min_len=app_settings.selection_min_len,
        cooldown_ms=app_settings.selection_cooldown_ms,
    )
    sel_capture.on_capture(capture_bridge.text_captured.emit)
    sel_capture.enabled = app_settings.selection_translate
    sel_capture.start()

    # --- Двойной Ctrl+C → копирует + переводит (с OCR-фолбеком) ---
    double_cc = DoubleCCService()
    double_cc.on_capture(capture_bridge.text_captured.emit)
    double_cc.start()

    # --- Скриншот-перевод (Ctrl+Shift+O): выделяешь область мышкой → OCR → перевод ---
    screenshot_bridge = ScreenshotBridge()
    _overlay: list = []   # ссылка на открытый оверлей (0 или 1 элемент)

    def open_screenshot_overlay() -> None:
        if _overlay:
            return
        ov = ScreenshotOverlay()

        def _on_region(bbox: tuple) -> None:
            _overlay.clear()
            popup.start_loading("", loading_word="распознаём текст")

            def _ocr_task() -> None:
                text = ocr.recognize_region(bbox)
                if text:
                    capture_bridge.text_captured.emit(text)
                else:
                    pipeline_bridge.result_ready.emit(
                        PipelineResult(
                            translation=TranslationResult(
                                source_text="", translated_text="[не удалось распознать текст]",
                                source_lang="?", target_lang=app_settings.target_lang, is_error=True,
                            ),
                            ipa="", audio_path_src=None, audio_path_tgt=None,
                        )
                    )

            executor.submit(_ocr_task)

        def _on_cancel() -> None:
            _overlay.clear()

        ov.region_selected.connect(_on_region)
        ov.cancelled.connect(_on_cancel)
        _overlay.append(ov)
        ov.show()
        ov.activateWindow()

    screenshot_bridge.trigger.connect(open_screenshot_overlay)

    screenshot_hotkey = HotkeyTrigger("ctrl+shift+o")
    screenshot_hotkey.on_trigger(screenshot_bridge.trigger.emit)
    screenshot_hotkey.start()

    # --- Мониторинг системной темы (опрос реестра каждые 3 с) ---
    theme_watcher = ThemeWatcher()
    theme_watcher.theme_changed.connect(
        lambda: popup.apply_appearance_settings(app_settings)
    )

    def on_quit() -> None:
        logger.info("Shutting down...")
        if _capture:
            _capture[0].stop()
        sel_capture.stop()
        double_cc.stop()
        screenshot_hotkey.stop()
        tts.stop()
        executor.shutdown(wait=False, cancel_futures=True)
        dubbing_launcher.stop_server(_dubbing_proc)

    app.aboutToQuit.connect(on_quit)

    # При запуске приложения сразу открываем главное окно на экране
    open_main_window()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
