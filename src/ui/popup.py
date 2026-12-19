"""
Popup-окно с переводом, IPA-транскрипцией и кнопками озвучки.

ОБУЧЕНИЕ:
- WA_TranslucentBackground — делает фон окна прозрачным; скруглённые углы видны.
- paintEvent — рисуем фон вручную через QPainter; цвет берём из self._bg,
  чтобы он обновлялся при смене темы.
- Темы реализованы через _THEMES (dict) + _apply_styles(): каждый setStyleSheet()
  вызывается заново при apply_theme(). QColor для paintEvent, строки-hex для CSS.
- self._separators хранит ссылки на QFrame-разделители, чтобы обновить их стили.
- adjustSize() — пересчитывает размер окна под содержимое.
"""
from typing import Callable, Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFrame, QApplication, QScrollArea,
)
from PyQt6.QtCore import Qt, QTimer, QPoint, pyqtSignal, QPropertyAnimation, QEvent
from PyQt6.QtGui import QColor, QFont, QPainter, QBrush, QCursor
from loguru import logger


_DOTS = ["", "·", "··", "···"]

# Catppuccin Mocha (dark) и Catppuccin Latte (light)
_THEMES: dict[str, dict] = {
    "dark": {
        "bg":      QColor("#1E1E2E"),
        "surface": "#313244",
        "text":    "#CDD6F4",
        "subtext": "#585B70",
        "accent":  "#89B4FA",
        "red":     "#F38BA8",
        "hover":   "#45475A",
        "pressed": "#585B70",
    },
    "light": {
        "bg":      QColor("#EFF1F5"),
        "surface": "#CCD0DA",
        "text":    "#4C4F69",
        "subtext": "#6C6F85",
        "accent":  "#1E66F5",
        "red":     "#D20F39",
        "hover":   "#BCC0CC",
        "pressed": "#ACB0BE",
    },
}


def _resolve_theme_name(name: str) -> str:
    """Резолвит 'auto' → текущий режим Windows. Остальные имена — как есть."""
    if name == "auto":
        from src.core.system_theme import read_system_theme_mode
        return read_system_theme_mode()
    return name


class TranslationPopup(QWidget):
    """Маленькое окно с переводом, IPA и кнопками озвучки оригинала и перевода.

    Сигналы:
        closed — пользователь нажал × (до hide). Используется для остановки TTS.

    Жизненный цикл в рамках одного запроса:
        start_loading(original)         ← сразу при нажатии хоткея
        show_translation(o, t, ipa)     ← когда pipeline завершился
        show_src_button("▶ EN")         ← TTS оригинала готов
        show_tgt_button("▶ RU")         ← TTS перевода готов
        enable_src_button()             ← воспроизведение оригинала закончилось
        enable_tgt_button()             ← воспроизведение перевода закончилось

    Структура UI:
        ┌────────────────────────[×]─┐
        │ [Оригинальный текст]       │
        │────────────────────────────│
        │ [Перевод / анимация]       │
        │────────────────────────────│
        │ /IPA/     [▶ EN]  [▶ RU]  │
        └────────────────────────────┘
    """

    closed = pyqtSignal()   # эмитируется при нажатии ×

    def __init__(self) -> None:
        super().__init__()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(380, 150)

        self._play_src_callback:   Optional[Callable[[], None]] = None
        self._play_tgt_callback:   Optional[Callable[[], None]] = None
        self._pause_src_callback:  Optional[Callable[[], None]] = None
        self._unpause_src_callback: Optional[Callable[[], None]] = None
        self._pause_tgt_callback:  Optional[Callable[[], None]] = None
        self._unpause_tgt_callback: Optional[Callable[[], None]] = None
        self._src_label: str = "▶ EN"
        self._tgt_label: str = "▶ RU"
        self._src_state: str = "idle"   # "idle" | "playing" | "paused"
        self._tgt_state: str = "idle"
        self._translated_text: str = ""

        self._bg: QColor = _THEMES["dark"]["bg"]
        self._current_theme: str = "dark"
        self._accent_override: Optional[str] = None
        self._separators: list[QFrame] = []

        # Настраиваемые шрифты (переопределяются через apply_font_settings)
        self._orig_font_family:    str = ""
        self._orig_font_size:      int = 13
        self._orig_color_override: str = ""
        self._orig_font_style:     str = "normal"
        self._trans_font_family:   str = ""
        self._trans_font_size:     int = 15
        self._trans_color_override: str = ""
        self._trans_font_style:    str = "bold"

        self._pinned       = False   # True = не перемещаться при новых переводах
        self._user_resized = False   # True если пользователь вручную изменил размер

        # Состояние drag / resize
        self._resize_dir:          str            = ""
        self._resize_start_global: Optional[QPoint] = None
        self._resize_start_geo                    = None
        self._drag_start_global:   Optional[QPoint] = None
        self._drag_start_pos:      Optional[QPoint] = None
        self.setMouseTracking(True)

        self._loading_timer = QTimer(self)
        self._loading_timer.setInterval(350)
        self._loading_timer.timeout.connect(self._tick_loading)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(150)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)

        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.timeout.connect(self._on_close_clicked)

        self._loading_step = 0
        self._loading_word = "переводим"  # переопределяется в start_loading()

        self._build_ui()
        self._apply_styles(_THEMES["dark"])
        logger.info("TranslationPopup created")

    # ------------------------------------------------------------------
    # Отрисовка фона
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(self._bg))
        painter.setPen(Qt.PenStyle.NoPen)
        if self.isMaximized():
            painter.drawRect(self.rect())
        else:
            painter.drawRoundedRect(self.rect(), 12, 12)

    # ------------------------------------------------------------------
    # Изменение размера и перетаскивание — чисто Qt, без nativeEvent
    # ------------------------------------------------------------------

    _RESIZE_BORDER = 8
    _CURSOR_MAP = {
        'nw': Qt.CursorShape.SizeFDiagCursor,
        'ne': Qt.CursorShape.SizeBDiagCursor,
        'sw': Qt.CursorShape.SizeBDiagCursor,
        'se': Qt.CursorShape.SizeFDiagCursor,
        'n':  Qt.CursorShape.SizeVerCursor,
        's':  Qt.CursorShape.SizeVerCursor,
        'e':  Qt.CursorShape.SizeHorCursor,
        'w':  Qt.CursorShape.SizeHorCursor,
        '':   Qt.CursorShape.ArrowCursor,
    }

    def _get_resize_dir(self, pos: QPoint) -> str:
        m = self._RESIZE_BORDER
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        on_l = x <= m;    on_r = x >= w - m  # noqa: E702
        on_t = y <= m;    on_b = y >= h - m  # noqa: E702
        if on_t and on_l: return 'nw'  # noqa: E701
        if on_t and on_r: return 'ne'  # noqa: E701
        if on_b and on_l: return 'sw'  # noqa: E701
        if on_b and on_r: return 'se'  # noqa: E701
        if on_l: return 'w'            # noqa: E701
        if on_r: return 'e'            # noqa: E701
        if on_t: return 'n'            # noqa: E701
        if on_b: return 's'            # noqa: E701
        return ''

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position().toPoint()
        self._resize_dir = self._get_resize_dir(pos)
        if self._resize_dir:
            self._resize_start_global = event.globalPosition().toPoint()
            self._resize_start_geo = self.geometry()
        else:
            self._drag_start_global = event.globalPosition().toPoint()
            self._drag_start_pos = self.pos()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if not event.buttons():
            if self._close_timer.isActive():
                self._close_timer.start()
            self.setCursor(
                self._CURSOR_MAP.get(self._get_resize_dir(pos),
                                     Qt.CursorShape.ArrowCursor)
            )
            return
        if event.buttons() & Qt.MouseButton.LeftButton:
            gp = event.globalPosition().toPoint()
            if self._resize_dir and self._resize_start_global is not None:
                self._do_resize(gp)
            elif self._drag_start_global is not None:
                if self.isMaximized():
                    self._on_max_clicked()
                    # Recalculate drag start so the window doesn't jump
                    self._drag_start_global = gp
                    self._drag_start_pos = self.pos()
                delta = gp - self._drag_start_global
                self.move(self._drag_start_pos + delta)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._resize_dir = ""
        self._resize_start_global = None
        self._resize_start_geo = None
        self._drag_start_global = None
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._get_resize_dir(event.position().toPoint()):
                self._on_max_clicked()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMaximized():
                self._btn_max.setText("⧉")
                self._btn_max.setToolTip("Восстановить")
            else:
                self._btn_max.setText("□")
                self._btn_max.setToolTip("Развернуть")
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_scroll_max_height()

    def _do_resize(self, gp: QPoint) -> None:
        dx = gp.x() - self._resize_start_global.x()
        dy = gp.y() - self._resize_start_global.y()
        geo = self._resize_start_geo
        nx, ny = geo.x(), geo.y()
        nw, nh = geo.width(), geo.height()
        min_w, min_h = self.minimumWidth(), self.minimumHeight()

        if 'e' in self._resize_dir:
            nw = max(min_w, geo.width() + dx)
        if 's' in self._resize_dir:
            nh = max(min_h, geo.height() + dy)
        if 'w' in self._resize_dir:
            nw = max(min_w, geo.width() - dx)
            nx = geo.right() + 1 - nw
        if 'n' in self._resize_dir:
            nh = max(min_h, geo.height() - dy)
            ny = geo.bottom() + 1 - nh

        self._user_resized = True
        self.setGeometry(nx, ny, nw, nh)
        self._update_scroll_max_height()

    def _update_scroll_max_height(self) -> None:
        """Делит вертикаль между оригиналом и переводом: оба прокручиваются и
        растут при изменении размера окна. Оригинал берёт по содержимому, но не
        больше ~45% высоты; остальное отдаётся переводу."""
        bottom_h  = max(self._label_ipa.sizeHint().height(), 28)
        fixed     = 78   # поля + разделители + строка кнопок + отступы
        available = max(90, self.height() - bottom_h - fixed)

        vp_w = self._orig_scroll.viewport().width() or self.width()
        if vp_w > 0 and self._label_original.hasHeightForWidth():
            orig_need = self._label_original.heightForWidth(vp_w)
        else:
            orig_need = self._label_original.sizeHint().height()
        orig_max = max(24, min(orig_need + 8, int(available * 0.45)))

        self._orig_scroll.setMaximumHeight(orig_max)
        self._scroll_area.setMaximumHeight(max(48, available - orig_max))

    # ------------------------------------------------------------------
    # Построение UI (без стилей — стили задаются в _apply_styles)
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(8)
        self._build_top_row(root)
        root.addWidget(self._make_separator())
        self._build_translation_area(root)
        root.addWidget(self._make_separator())
        self._build_bottom_row(root)

    def _build_top_row(self, root: QVBoxLayout) -> None:
        """Верхняя строка: оригинальный текст + кнопка pin + кнопка сворачивания + кнопка разворачивания + кнопка закрытия."""
        top_row = QHBoxLayout()
        top_row.setSpacing(4)

        self._label_original = QLabel("—")
        self._label_original.setWordWrap(True)
        self._label_original.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self._orig_scroll = QScrollArea()
        self._orig_scroll.setWidget(self._label_original)
        self._orig_scroll.setWidgetResizable(True)
        self._orig_scroll.setMaximumHeight(120)
        self._orig_scroll.setMinimumHeight(24)
        self._orig_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._orig_scroll.setFrameShape(QFrame.Shape.NoFrame)
        top_row.addWidget(self._orig_scroll, stretch=1)

        self._btn_pin = QPushButton("○")
        self._btn_pin.setFixedSize(22, 22)
        self._btn_pin.setToolTip("Закрепить — popup не будет перемещаться при новых переводах")
        self._btn_pin.clicked.connect(self._on_pin_clicked)
        top_row.addWidget(self._btn_pin, alignment=Qt.AlignmentFlag.AlignTop)

        self._btn_min = QPushButton("–")
        self._btn_min.setFixedSize(22, 22)
        self._btn_min.setToolTip("Свернуть")
        self._btn_min.clicked.connect(self._on_min_clicked)
        top_row.addWidget(self._btn_min, alignment=Qt.AlignmentFlag.AlignTop)

        self._btn_max = QPushButton("□")
        self._btn_max.setFixedSize(22, 22)
        self._btn_max.setToolTip("Развернуть")
        self._btn_max.clicked.connect(self._on_max_clicked)
        top_row.addWidget(self._btn_max, alignment=Qt.AlignmentFlag.AlignTop)

        self._btn_close = QPushButton("×")
        self._btn_close.setFixedSize(22, 22)
        self._btn_close.clicked.connect(self._on_close_clicked)
        top_row.addWidget(self._btn_close, alignment=Qt.AlignmentFlag.AlignTop)

        root.addLayout(top_row)

    def _build_translation_area(self, root: QVBoxLayout) -> None:
        """Средняя зона: перевод в QScrollArea."""
        self._label_translated = QLabel("—")
        self._label_translated.setWordWrap(True)
        self._label_translated.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidget(self._label_translated)
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setMaximumHeight(250)
        self._scroll_area.setMinimumHeight(32)
        self._scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(self._scroll_area)

    def _build_bottom_row(self, root: QVBoxLayout) -> None:
        """Нижняя строка: IPA + кнопки озвучки + копировать."""
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)

        self._label_ipa = QLabel("")
        self._label_ipa.setVisible(False)
        bottom_row.addWidget(self._label_ipa, stretch=1)

        self._btn_play_src = QPushButton("▶ EN")
        self._btn_play_src.setFixedHeight(28)
        self._btn_play_src.setVisible(False)
        self._btn_play_src.clicked.connect(self._on_src_clicked)
        bottom_row.addWidget(self._btn_play_src)

        self._btn_play_tgt = QPushButton("▶ RU")
        self._btn_play_tgt.setFixedHeight(28)
        self._btn_play_tgt.setVisible(False)
        self._btn_play_tgt.clicked.connect(self._on_tgt_clicked)
        bottom_row.addWidget(self._btn_play_tgt)

        self._btn_copy = QPushButton("⎘ Копировать")
        self._btn_copy.setFixedHeight(28)
        self._btn_copy.setVisible(False)
        self._btn_copy.clicked.connect(self._on_copy_clicked)
        bottom_row.addWidget(self._btn_copy)

        root.addLayout(bottom_row)

    def _on_copy_clicked(self) -> None:
        if not self._translated_text:
            return
        QApplication.clipboard().setText(self._translated_text)
        self._btn_copy.setText("✓ Скопировано")
        self._btn_copy.setEnabled(False)
        self._copy_reset_timer.start()

    def _reset_copy_button(self) -> None:
        self._btn_copy.setText("⎘ Копировать")
        self._btn_copy.setEnabled(True)

    def _on_pin_clicked(self) -> None:
        self._pinned = not self._pinned
        self._btn_pin.setText("●" if self._pinned else "○")
        colors = dict(_THEMES.get(_resolve_theme_name(self._current_theme), _THEMES["dark"]))
        if self._accent_override:
            colors["accent"] = self._accent_override
        self._update_pin_style(colors)

    def _on_min_clicked(self) -> None:
        self.showMinimized()

    def _on_max_clicked(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def arm_close_timer(self, timeout_sec: int) -> None:
        """Запускает таймер автозакрытия. 0 или pinned — ничего не делает."""
        self._close_timer.stop()
        if timeout_sec <= 0 or self._pinned:
            return
        self._close_timer.setInterval(timeout_sec * 1000)
        self._close_timer.start()

    def _on_close_clicked(self) -> None:
        self.closed.emit()
        self.hide()

    @property
    def is_pinned(self) -> bool:
        return self._pinned

    def _update_pin_style(self, c: dict) -> None:
        color = c["accent"] if self._pinned else c["subtext"]
        self._btn_pin.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {color};
                border: none; font-size: 13px; padding: 0;
            }}
            QPushButton:hover {{ color: {c['accent']}; }}
        """)

    def _make_separator(self) -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        self._separators.append(line)
        return line

    # ------------------------------------------------------------------
    # Темы
    # ------------------------------------------------------------------

    def apply_theme(self, theme: str) -> None:
        """Переключает цветовую схему. theme='auto' резолвится в dark/light по Windows.
        Если установлен _accent_override — заменяет ключ 'accent' в палитре.
        """
        self._current_theme = theme
        resolved = _resolve_theme_name(theme)
        colors = dict(_THEMES.get(resolved, _THEMES["dark"]))
        if self._accent_override:
            colors["accent"] = self._accent_override
        self._bg = colors["bg"]
        self._apply_styles(colors)
        self.update()

    def apply_appearance_settings(self, app_settings) -> None:
        """Применяет тему + опциональный системный accent color.
        Единая точка входа для main.py и SettingsDialog.
        """
        if getattr(app_settings, "use_system_accent", False):
            from src.core.system_theme import read_accent_color
            self._accent_override = read_accent_color()
        else:
            self._accent_override = None
        self.apply_theme(app_settings.theme)

    def apply_font_settings(self, settings) -> None:
        """Применяет кастомные настройки шрифтов. Вызывать из main.py."""
        self._orig_font_family    = settings.orig_font_family
        self._orig_font_size      = settings.orig_font_size
        self._orig_color_override  = settings.orig_color
        self._orig_font_style      = settings.orig_font_style
        self._trans_font_family    = settings.trans_font_family
        self._trans_font_size      = settings.trans_font_size
        self._trans_color_override = settings.trans_color
        self._trans_font_style     = settings.trans_font_style
        colors = dict(_THEMES.get(_resolve_theme_name(self._current_theme), _THEMES["dark"]))
        if self._accent_override:
            colors["accent"] = self._accent_override
        self._apply_styles(colors)

    def _apply_styles(self, c: dict) -> None:
        """Применяет цвета темы и кастомные настройки шрифтов."""
        # Исходный текст — шрифт через setFont, цвет через stylesheet
        orig_font = QFont(self._orig_font_family) if self._orig_font_family else QFont()
        orig_font.setPixelSize(self._orig_font_size)
        orig_font.setBold(self._orig_font_style == "bold")
        orig_font.setItalic(self._orig_font_style == "italic")
        self._label_original.setFont(orig_font)
        orig_color = self._orig_color_override or c["text"]
        self._label_original.setStyleSheet(
            f"color: {orig_color}; background: transparent;"
        )
        self._btn_close.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {c['subtext']};
                border: none; font-size: 16px; padding: 0;
            }}
            QPushButton:hover {{ color: {c['red']}; }}
        """)
        self._btn_min.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {c['subtext']};
                border: none; font-size: 16px; padding: 0;
            }}
            QPushButton:hover {{ color: {c['accent']}; }}
        """)
        self._btn_max.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {c['subtext']};
                border: none; font-size: 16px; padding: 0;
            }}
            QPushButton:hover {{ color: {c['accent']}; }}
        """)
        self._update_pin_style(c)
        # Перевод — тоже через setFont (внутри QScrollArea stylesheet font-size ненадёжен)
        trans_font = QFont(self._trans_font_family) if self._trans_font_family else QFont()
        trans_font.setPixelSize(self._trans_font_size)
        trans_font.setBold(self._trans_font_style == "bold")
        trans_font.setItalic(self._trans_font_style == "italic")
        self._label_translated.setFont(trans_font)
        trans_color = self._trans_color_override or c["text"]
        self._label_translated.setStyleSheet(
            f"color: {trans_color}; background: transparent;"
        )
        self._label_ipa.setStyleSheet(
            f"color: {c['accent']}; font-size: 11px;"
            " font-style: italic; background: transparent;"
        )
        btn_style = f"""
            QPushButton {{
                background-color: {c['surface']};
                color: {c['text']};
                border: none; border-radius: 6px;
                padding: 0 10px; font-size: 12px;
            }}
            QPushButton:hover    {{ background-color: {c['hover']}; }}
            QPushButton:pressed  {{ background-color: {c['pressed']}; }}
            QPushButton:disabled {{ color: {c['subtext']}; }}
        """
        self._btn_play_src.setStyleSheet(btn_style)
        self._btn_play_tgt.setStyleSheet(btn_style)
        self._btn_copy.setStyleSheet(btn_style)
        sep_style = (
            f"background: {c['surface']}; max-height: 1px; border: none;"
        )
        for sep in self._separators:
            sep.setStyleSheet(sep_style)
        self._style_scroll(self._scroll_area, c)
        self._style_scroll(self._orig_scroll, c)

    def _style_scroll(self, area: QScrollArea, c: dict) -> None:
        """Прозрачный фон + тонкий скроллбар — общий вид для оригинала и перевода."""
        area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        area.viewport().setStyleSheet("background: transparent;")
        area.verticalScrollBar().setStyleSheet(f"""
            QScrollBar:vertical {{
                background: transparent; width: 6px; margin: 0;
            }}
            QScrollBar::handle:vertical {{
                background: {c['surface']}; border-radius: 3px; min-height: 20px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
        """)

    # ------------------------------------------------------------------
    # Анимация загрузки
    # ------------------------------------------------------------------

    def _tick_loading(self) -> None:
        self._loading_step = (self._loading_step + 1) % len(_DOTS)
        self._label_translated.setText(self._loading_word + _DOTS[self._loading_step])

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------

    def start_loading(self, original: str, loading_word: str = "переводим") -> None:
        """Показывает popup сразу с анимацией загрузки. Вызывать при нажатии хоткея."""
        if self.isMinimized() or (not self._pinned and self.isMaximized()):
            self.showNormal()
        if not self._pinned:
            self._user_resized = False   # новый запрос — сбрасываем ручной resize
        self._loading_word = loading_word
        self._label_original.setText(original)
        self._orig_scroll.verticalScrollBar().setValue(0)
        self._label_translated.setText(loading_word)
        self._label_ipa.setVisible(False)
        self._btn_play_src.setVisible(False)
        self._btn_play_tgt.setVisible(False)
        self._btn_copy.setVisible(False)
        self._translated_text = ""

        self._src_state = "idle"
        self._tgt_state = "idle"
        self._loading_step = 0
        self._loading_timer.start()
        self._close_timer.stop()

        if not self._pinned:
            self._position_near_cursor()
            self.adjustSize()

        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self._fade_anim.start()
        else:
            self.setWindowOpacity(1.0)
        self.raise_()
        self._force_topmost()

    def show_translation(
        self,
        original: str,
        translated: str,
        ipa: str = "",
    ) -> None:
        """Показывает готовый перевод, останавливает анимацию."""
        self._loading_timer.stop()

        self._label_original.setText(original)
        self._orig_scroll.verticalScrollBar().setValue(0)
        self._label_translated.setText(translated)

        if ipa:
            self._label_ipa.setText(ipa)
            self._label_ipa.setVisible(True)
        else:
            self._label_ipa.setVisible(False)

        self._btn_play_src.setVisible(False)
        self._btn_play_tgt.setVisible(False)
        self._translated_text = translated
        self._btn_copy.setText("⎘ Копировать")
        self._btn_copy.setVisible(bool(translated))
        self._scroll_area.verticalScrollBar().setValue(0)

        if not self._user_resized:
            self.adjustSize()
        self.show()
        self.raise_()
        self._force_topmost()

    def set_src_callback(self, callback: Callable[[], None]) -> None:
        self._play_src_callback = callback

    def set_tgt_callback(self, callback: Callable[[], None]) -> None:
        self._play_tgt_callback = callback

    def set_src_pause_callback(self, fn: Callable[[], None]) -> None:
        self._pause_src_callback = fn

    def set_src_unpause_callback(self, fn: Callable[[], None]) -> None:
        self._unpause_src_callback = fn

    def set_tgt_pause_callback(self, fn: Callable[[], None]) -> None:
        self._pause_tgt_callback = fn

    def set_tgt_unpause_callback(self, fn: Callable[[], None]) -> None:
        self._unpause_tgt_callback = fn

    def show_src_button(self, label: str = "▶ EN") -> None:
        self._src_label = label
        self._src_state = "idle"
        self._btn_play_src.setText(label)
        self._btn_play_src.setEnabled(True)
        self._btn_play_src.setVisible(True)

    def show_tgt_button(self, label: str = "▶ RU") -> None:
        self._tgt_label = label
        self._tgt_state = "idle"
        self._btn_play_tgt.setText(label)
        self._btn_play_tgt.setEnabled(True)
        self._btn_play_tgt.setVisible(True)

    def set_ipa(self, ipa: str) -> None:
        """Обновляет IPA-транскрипцию после того, как уже показан перевод."""
        if ipa:
            self._label_ipa.setText(ipa)
            self._label_ipa.setVisible(True)

    def show_play_buttons(self, src_label: str = "▶ EN", tgt_label: str = "▶ RU") -> None:
        self.show_src_button(src_label)
        self.show_tgt_button(tgt_label)

    def enable_src_button(self) -> None:
        self._src_state = "idle"
        self._btn_play_src.setEnabled(True)
        self._btn_play_src.setText(self._src_label)

    def enable_tgt_button(self) -> None:
        self._tgt_state = "idle"
        self._btn_play_tgt.setEnabled(True)
        self._btn_play_tgt.setText(self._tgt_label)

    @staticmethod
    def _lang_tag(label: str) -> str:
        return label.lstrip("▶⏸ ").strip()

    def _on_src_clicked(self) -> None:
        tag = self._lang_tag(self._src_label)
        if self._src_state == "idle" and self._play_src_callback:
            self._src_state = "playing"
            self._btn_play_src.setText(f"⏸ {tag}")
            self._play_src_callback()
        elif self._src_state == "playing" and self._pause_src_callback:
            self._src_state = "paused"
            self._btn_play_src.setText(f"▶ {tag}")
            self._pause_src_callback()
        elif self._src_state == "paused" and self._unpause_src_callback:
            self._src_state = "playing"
            self._btn_play_src.setText(f"⏸ {tag}")
            self._unpause_src_callback()

    def _on_tgt_clicked(self) -> None:
        tag = self._lang_tag(self._tgt_label)
        if self._tgt_state == "idle" and self._play_tgt_callback:
            self._tgt_state = "playing"
            self._btn_play_tgt.setText(f"⏸ {tag}")
            self._play_tgt_callback()
        elif self._tgt_state == "playing" and self._pause_tgt_callback:
            self._tgt_state = "paused"
            self._btn_play_tgt.setText(f"▶ {tag}")
            self._pause_tgt_callback()
        elif self._tgt_state == "paused" and self._unpause_tgt_callback:
            self._tgt_state = "playing"
            self._btn_play_tgt.setText(f"⏸ {tag}")
            self._unpause_tgt_callback()

    # ------------------------------------------------------------------
    # Позиционирование
    # ------------------------------------------------------------------

    def _position_near_cursor(self) -> None:
        cursor = QCursor.pos()
        screen = QApplication.screenAt(cursor) or QApplication.primaryScreen()
        geo = screen.availableGeometry()

        self.adjustSize()
        w, h = self.width(), self.height()

        x = cursor.x() + 16
        y = cursor.y() - h - 8

        x = max(geo.left(), min(x, geo.right() - w))
        y = max(geo.top(), min(y, geo.bottom() - h))

        self.move(x, y)

    def _force_topmost(self) -> None:
        import sys
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                # HWND_TOPMOST = -1
                # SWP_NOSIZE = 0x0001, SWP_NOMOVE = 0x0002, SWP_NOACTIVATE = 0x0010, SWP_SHOWWINDOW = 0x0040
                ctypes.windll.user32.SetWindowPos(
                    hwnd,
                    -1,
                    0, 0, 0, 0,
                    0x0001 | 0x0002 | 0x0010 | 0x0040
                )
            except Exception as e:
                logger.debug(f"Failed to force topmost: {e}")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._force_topmost()
