"""
Окно истории переводов.

ОБУЧЕНИЕ:
- QStyledItemDelegate позволяет полностью управлять отрисовкой каждого item.
  Переопределяем paint(): рисуем фон через CE_ItemViewItem с option.text="",
  затем накладываем QTextDocument с HTML-подсветкой.
- QTextDocument.setHtml() + drawContents(painter, clip_rect) — стандартный
  способ рендерить rich-text в произвольном прямоугольнике.
- html.escape() обязателен перед вставкой пользовательского текста в HTML —
  иначе символы <, >, & ломают разметку.
- editorEvent() + isinstance(event, QMouseEvent) — реакция на клик по области
  звезды внутри делегата без лишних зависимостей.
- QSplitter — делит пространство между виджетами с возможностью перетаскивания.
  setStretchFactor(idx, factor) задаёт начальное соотношение.
- QTextEdit(readOnly=True) — область с выделяемым текстом. textCursor() +
  select(WordUnderCursor) — определяет слово под курсором при клике.
"""
import csv
import html as html_module

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFrame, QSplitter, QWidget,
    QListWidget, QListWidgetItem, QAbstractItemView, QLineEdit,
    QPushButton, QLabel, QFileDialog, QMessageBox, QMenu,
    QStyledItemDelegate, QStyle, QApplication, QTextEdit,
)
from PyQt6.QtCore import Qt, QRectF, QRect, QEvent, pyqtSignal, QPoint
from PyQt6.QtGui import QTextDocument, QPen, QColor, QMouseEvent, QTextCursor

from src.core.history import HistoryEntry


_STAR_W = 28   # ширина колонки со звездой в делегате


# ---------------------------------------------------------------------------
# Делегат подсветки совпадений поиска + звезда избранного
# ---------------------------------------------------------------------------

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: str) -> str:
    """Защита от формульной инъекции в CSV.

    Excel и LibreOffice выполняют ячейку, начинающуюся с = + - @, как формулу,
    а текст в истории приходит с чужих веб-страниц. Апостроф в начале
    заставляет табличный процессор показать значение как текст."""
    if value and value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


class _HighlightDelegate(QStyledItemDelegate):
    """Рисует текст item с HTML-подсветкой совпадений и звездой избранного."""

    favorite_toggled = pyqtSignal(object)   # передаёт HistoryEntry

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query      = ""
        self._hl_bg      = "#89B4FA"   # синий (Catppuccin blue)
        self._hl_fg      = "#1E1E2E"   # фон темы (тёмный текст на синем)
        self._dim_fg     = "#585B70"   # subtext — приглушённый цвет
        self._star_active = "#F9E2AF"  # gold (Catppuccin yellow)

    def set_colors(self, hl_bg: str, hl_fg: str, dim_fg: str) -> None:
        self._hl_bg  = hl_bg
        self._hl_fg  = hl_fg
        self._dim_fg = dim_fg

    def set_query(self, query: str) -> None:
        self._query = query.lower()

    def paint(self, painter, option, index) -> None:
        self.initStyleOption(option, index)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        entry = index.data(Qt.ItemDataRole.UserRole)
        text = option.text

        # Рисуем фон (убираем текст из option, чтобы drawControl не дублировал)
        option.text = ""
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)

        # Рисуем текст
        if self._query and not is_selected:
            has_match = self._query in text.lower()
            display_html = (
                self._highlighted_html(text)
                if has_match
                else f'<span style="color:{self._dim_fg}">{html_module.escape(text)}</span>'
            )
            doc = QTextDocument()
            doc.setDefaultFont(option.font)
            doc.setHtml(display_html)
            painter.save()
            painter.translate(option.rect.left() + 9, option.rect.top() + 4)
            doc.drawContents(
                painter,
                QRectF(0, 0, option.rect.width() - _STAR_W - 18, option.rect.height()),
            )
            painter.restore()
        else:
            text_rect = QRect(
                option.rect.left() + 9, option.rect.top(),
                option.rect.width() - _STAR_W - 18, option.rect.height(),
            )
            painter.save()
            if is_selected:
                painter.setPen(QPen(option.palette.highlightedText().color()))
            else:
                painter.setPen(QPen(option.palette.text().color()))
            painter.setFont(option.font)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)
            painter.restore()

        # Рисуем звезду
        is_fav = isinstance(entry, HistoryEntry) and entry.is_favorite
        star_char  = "★" if is_fav else "☆"
        star_color = self._star_active if is_fav else self._dim_fg
        star_rect  = QRect(
            option.rect.right() - _STAR_W, option.rect.top(),
            _STAR_W, option.rect.height(),
        )
        painter.save()
        painter.setPen(QPen(QColor(star_color)))
        painter.drawText(star_rect, Qt.AlignmentFlag.AlignCenter, star_char)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if not isinstance(event, QMouseEvent):
            return False
        if event.type() != QEvent.Type.MouseButtonRelease:
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        star_rect = QRect(
            option.rect.right() - _STAR_W, option.rect.top(),
            _STAR_W, option.rect.height(),
        )
        if star_rect.contains(event.position().toPoint()):
            entry = index.data(Qt.ItemDataRole.UserRole)
            if isinstance(entry, HistoryEntry):
                self.favorite_toggled.emit(entry)
                return True
        return False

    def _highlighted_html(self, text: str) -> str:
        """Оборачивает все вхождения self._query в <span> с цветом подсветки."""
        query = self._query
        if not query:
            return html_module.escape(text)
        n = len(query)
        parts: list[str] = []
        text_lower = text.lower()
        pos = 0
        while pos < len(text):
            idx = text_lower.find(query, pos)
            if idx == -1:
                parts.append(html_module.escape(text[pos:]))
                break
            parts.append(html_module.escape(text[pos:idx]))
            parts.append(
                f'<span style="background:{self._hl_bg};color:{self._hl_fg}">'
                f'{html_module.escape(text[idx:idx+n])}</span>'
            )
            pos = idx + n
        return "".join(parts)


# ---------------------------------------------------------------------------
# QTextEdit с определением слова под курсором
# ---------------------------------------------------------------------------

class _WordClickTextEdit(QTextEdit):
    """QTextEdit(readOnly), эмитирует word_clicked при клике на слово."""

    word_clicked = pyqtSignal(str, QPoint)  # (word, global_pos)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            cursor = self.textCursor()
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText().strip()
            if word:
                self.word_clicked.emit(word, event.globalPosition().toPoint())


# ---------------------------------------------------------------------------
# Диалог сравнения двух записей
# ---------------------------------------------------------------------------

class CompareDialog(QDialog):
    """Показывает два перевода рядом для визуального сравнения."""

    def __init__(
        self,
        entry1: HistoryEntry,
        entry2: HistoryEntry,
        theme: str = "dark",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Сравнение переводов")
        self.setMinimumSize(680, 300)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._build_ui(entry1, entry2)
        self._apply_theme(theme)

    def _build_ui(self, e1: HistoryEntry, e2: HistoryEntry) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        cols = QHBoxLayout()
        cols.setSpacing(16)
        cols.addLayout(self._make_panel(e1), stretch=1)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setObjectName("vdivider")
        cols.addWidget(divider)

        cols.addLayout(self._make_panel(e2), stretch=1)
        root.addLayout(cols, stretch=1)

        btns = QHBoxLayout()
        btns.addStretch()
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.close)
        btns.addWidget(close_btn)
        root.addLayout(btns)

    @staticmethod
    def _make_panel(entry: HistoryEntry) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(6)

        if entry.source_lang:
            tag = QLabel(f"[{entry.source_lang} → {entry.target_lang}]")
            tag.setObjectName("lang_tag")
            layout.addWidget(tag)

        orig = QLabel(entry.original)
        orig.setWordWrap(True)
        orig.setObjectName("orig_label")
        layout.addWidget(orig)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("hdivider")
        layout.addWidget(sep)

        trans = QLabel(entry.translated)
        trans.setWordWrap(True)
        trans.setObjectName("trans_label")
        layout.addWidget(trans)

        layout.addStretch()
        return layout

    def _apply_theme(self, theme: str) -> None:
        from src.ui.popup import _THEMES
        c = _THEMES.get(theme, _THEMES["dark"])
        bg = c["bg"].name()
        self.setStyleSheet(f"""
            QDialog   {{ background: {bg}; }}
            QLabel    {{ color: {c['text']}; background: transparent; }}
            QLabel#lang_tag  {{ color: {c['subtext']}; font-size: 11px; }}
            QLabel#trans_label {{ color: {c['accent']}; }}
            QFrame#hdivider {{ background: {c['surface']}; max-height: 1px; border: none; }}
            QFrame#vdivider {{ background: {c['surface']}; max-width:  1px; border: none; }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 4px 14px; min-height: 28px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
        """)


# ---------------------------------------------------------------------------
# Виджет истории (переиспользуется в HistoryWindow и MainWindow)
# ---------------------------------------------------------------------------

class _HistoryWidget(QWidget):
    """Контент окна истории: список + панель деталей + поиск + кнопки."""

    entry_selected = pyqtSignal(str, str)    # (original, translated)
    word_clicked   = pyqtSignal(str, QPoint) # (word, global_pos) — клик на слово перевода

    def __init__(self, history, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self._history = history
        self._theme   = theme
        self._delegate = _HighlightDelegate(self)
        self._show_only_favorites: bool = False
        self._build_ui()
        self._delegate.favorite_toggled.connect(self._toggle_favorite)
        self._apply_theme(theme)
        self.populate()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        # Строка поиска + кнопка фильтра избранных
        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Поиск по тексту... (подсвечивает совпадения)")
        self._search.textChanged.connect(self._filter)
        search_row.addWidget(self._search, stretch=1)

        self._fav_filter_btn = QPushButton("★")
        self._fav_filter_btn.setObjectName("fav_filter_btn")
        self._fav_filter_btn.setCheckable(True)
        self._fav_filter_btn.setFixedWidth(36)
        self._fav_filter_btn.setToolTip("Показать только избранные")
        self._fav_filter_btn.clicked.connect(self._on_fav_filter_clicked)
        search_row.addWidget(self._fav_filter_btn)
        layout.addLayout(search_row)

        # Горизонтальный сплиттер: список | панель деталей
        h_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Левая часть — список
        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.setWordWrap(False)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list.setItemDelegate(self._delegate)
        self._list.itemDoubleClicked.connect(self._on_double_click)
        self._list.itemSelectionChanged.connect(self._on_selection_changed)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._on_context_menu)
        h_splitter.addWidget(self._list)

        # Правая часть — панель деталей
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setSpacing(4)
        detail_layout.setContentsMargins(6, 0, 0, 0)

        orig_label = QLabel("Оригинал:")
        orig_label.setObjectName("detail_label")
        detail_layout.addWidget(orig_label)

        self._orig_detail = QTextEdit()
        self._orig_detail.setReadOnly(True)
        self._orig_detail.setObjectName("orig_detail")
        self._orig_detail.setPlaceholderText("Выберите запись из списка...")
        detail_layout.addWidget(self._orig_detail, stretch=1)

        trans_label = QLabel("Перевод (клик на слово — перевод слова):")
        trans_label.setObjectName("detail_label")
        detail_layout.addWidget(trans_label)

        self._trans_detail = _WordClickTextEdit()
        self._trans_detail.setReadOnly(True)
        self._trans_detail.setObjectName("trans_detail")
        self._trans_detail.setPlaceholderText("Перевод появится здесь...")
        self._trans_detail.word_clicked.connect(self.word_clicked)
        detail_layout.addWidget(self._trans_detail, stretch=1)

        h_splitter.addWidget(detail)
        h_splitter.setStretchFactor(0, 2)
        h_splitter.setStretchFactor(1, 3)

        layout.addWidget(h_splitter, stretch=1)

        # Нижняя строка кнопок
        bottom = QHBoxLayout()
        bottom.setSpacing(6)

        self._count_label = QLabel("")
        bottom.addWidget(self._count_label)
        bottom.addStretch()

        self._fav_btn = QPushButton("★")
        self._fav_btn.setEnabled(False)
        self._fav_btn.setFixedWidth(36)
        self._fav_btn.setToolTip("Добавить / убрать из избранного")
        self._fav_btn.clicked.connect(self._on_fav_btn_clicked)
        bottom.addWidget(self._fav_btn)

        self._delete_btn = QPushButton("Удалить выбранные")
        self._delete_btn.setEnabled(False)
        self._delete_btn.clicked.connect(self._on_delete_selected)
        bottom.addWidget(self._delete_btn)

        self._compare_btn = QPushButton("Сравнить")
        self._compare_btn.setEnabled(False)
        self._compare_btn.setToolTip("Выберите ровно 2 записи для сравнения")
        self._compare_btn.clicked.connect(self._on_compare)
        bottom.addWidget(self._compare_btn)

        self._export_btn = QPushButton("Экспорт…")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export)
        bottom.addWidget(self._export_btn)

        self._clear_btn = QPushButton("Очистить всё")
        self._clear_btn.clicked.connect(self._on_clear)
        bottom.addWidget(self._clear_btn)

        layout.addLayout(bottom)

    # ------------------------------------------------------------------
    # Данные
    # ------------------------------------------------------------------

    def populate(self) -> None:
        """Перестраивает список из текущей истории."""
        self._list.clear()
        entries = self._history.entries
        self._count_label.setText(f"Записей: {len(entries)}")
        has_entries = bool(entries)
        self._clear_btn.setEnabled(has_entries)
        self._export_btn.setEnabled(has_entries)

        for entry in entries:
            orig_p  = entry.original[:45]   + "…" if len(entry.original)  > 45 else entry.original
            trans_p = entry.translated[:45] + "…" if len(entry.translated) > 45 else entry.translated
            lang_tag = f"[{entry.source_lang}→{entry.target_lang}]  " if entry.source_lang else ""
            item = QListWidgetItem(f"{lang_tag}{orig_p}  →  {trans_p}")
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(f"{entry.original}\n\n{entry.translated}")
            self._list.addItem(item)

        self._filter(self._search.text())

    def _filter(self, text: str) -> None:
        query = text.lower().strip()
        self._delegate.set_query(query)
        for i in range(self._list.count()):
            item = self._list.item(i)
            if self._show_only_favorites:
                entry = item.data(Qt.ItemDataRole.UserRole)
                is_fav = isinstance(entry, HistoryEntry) and entry.is_favorite
                item.setHidden(not is_fav)
            else:
                item.setHidden(False)
        self._list.viewport().update()

    def _on_selection_changed(self) -> None:
        n = len(self._list.selectedItems())
        self._delete_btn.setEnabled(n > 0)
        self._compare_btn.setEnabled(n == 2)
        self._fav_btn.setEnabled(n == 1)
        # Обновляем панель деталей
        if n == 1:
            entry = self._list.selectedItems()[0].data(Qt.ItemDataRole.UserRole)
            if isinstance(entry, HistoryEntry):
                self._orig_detail.setPlainText(entry.original)
                self._trans_detail.setPlainText(entry.translated)
        else:
            self._orig_detail.clear()
            self._trans_detail.clear()

    def _on_double_click(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry:
            self.entry_selected.emit(entry.original, entry.translated)

    def _on_delete_selected(self) -> None:
        selected = self._list.selectedItems()
        to_remove = {
            item.data(Qt.ItemDataRole.UserRole)
            for item in selected
            if isinstance(item.data(Qt.ItemDataRole.UserRole), HistoryEntry)
        }
        if not to_remove:
            return
        self._history.remove_entries(to_remove)
        self._history.save()
        self.populate()

    def _on_compare(self) -> None:
        selected = self._list.selectedItems()
        if len(selected) != 2:
            return
        e1 = selected[0].data(Qt.ItemDataRole.UserRole)
        e2 = selected[1].data(Qt.ItemDataRole.UserRole)
        if not (isinstance(e1, HistoryEntry) and isinstance(e2, HistoryEntry)):
            return
        dlg = CompareDialog(e1, e2, theme=self._theme, parent=self)
        dlg.exec()

    def _on_clear(self) -> None:
        self._history.clear()
        self._history.save()
        self.populate()

    # ------------------------------------------------------------------
    # Избранное
    # ------------------------------------------------------------------

    def _toggle_favorite(self, entry: HistoryEntry) -> None:
        self._history.toggle_favorite(entry)
        self._history.save()
        self.populate()

    def _on_fav_btn_clicked(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, HistoryEntry):
            self._toggle_favorite(entry)

    def _on_fav_filter_clicked(self) -> None:
        self._show_only_favorites = self._fav_filter_btn.isChecked()
        self._filter(self._search.text())

    def _on_context_menu(self, pos) -> None:
        item = self._list.itemAt(pos)
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, HistoryEntry):
            return
        menu = QMenu(self)
        label = "☆ Убрать из избранного" if entry.is_favorite else "★ В избранное"
        action = menu.addAction(label)
        action.triggered.connect(lambda: self._toggle_favorite(entry))
        menu.exec(self._list.mapToGlobal(pos))

    # ------------------------------------------------------------------
    # Экспорт
    # ------------------------------------------------------------------

    def _on_export(self) -> None:
        entries = self._history.entries
        if not entries:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт истории", "history", "CSV (*.csv);;Текст (*.txt)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".csv"):
                self._export_csv(path, entries)
            else:
                self._export_txt(path, entries)
            QMessageBox.information(self, "Экспорт", f"Сохранено: {path}")
        except OSError as e:
            QMessageBox.warning(self, "Ошибка экспорта", str(e))

    @staticmethod
    def _export_csv(path: str, entries: list) -> None:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["original", "translated", "source_lang", "target_lang"])
            for e in entries:
                writer.writerow([
                    _csv_safe(e.original), _csv_safe(e.translated),
                    e.source_lang, e.target_lang,
                ])

    @staticmethod
    def _export_txt(path: str, entries: list) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for i, e in enumerate(entries, 1):
                f.write(f"--- {i} ---\n")
                if e.source_lang:
                    f.write(f"[{e.source_lang} -> {e.target_lang}]\n")
                f.write(f"{e.original}\n\n{e.translated}\n\n")

    # ------------------------------------------------------------------
    # Тема
    # ------------------------------------------------------------------

    def _apply_theme(self, theme: str) -> None:
        self._theme = theme
        from src.ui.popup import _THEMES
        c = _THEMES.get(theme, _THEMES["dark"])
        bg = c["bg"].name()
        self._delegate.set_colors(
            hl_bg=c["accent"],
            hl_fg=bg,
            dim_fg=c["subtext"],
        )
        self.setStyleSheet(f"""
            QWidget {{
                background: {bg};
            }}
            QLineEdit {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 4px;
                padding: 4px 8px; min-height: 28px;
            }}
            QListWidget {{
                background: {bg}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 4px;
                outline: none;
            }}
            QListWidget::item {{
                padding: 5px 8px;
            }}
            QListWidget::item:alternate {{
                background: {c['surface']};
            }}
            QListWidget::item:hover {{
                background: {c['hover']};
            }}
            QListWidget::item:selected {{
                background: {c['accent']}; color: {bg};
            }}
            QTextEdit {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 4px;
                padding: 4px;
            }}
            QTextEdit#trans_detail {{
                color: {c['accent']};
            }}
            QLabel#detail_label {{
                color: {c['subtext']}; background: transparent;
                font-size: 11px;
            }}
            QLabel {{
                color: {c['subtext']}; background: transparent;
            }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 4px 14px; min-height: 28px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
            QPushButton:disabled {{ color: {c['subtext']}; }}
            QPushButton#fav_filter_btn:checked {{
                color: #F9E2AF;
                border-color: #F9E2AF;
            }}
            QScrollBar:vertical {{
                background: transparent; width: 6px; margin: 0;
            }}
            QScrollBar::handle:vertical {{
                background: {c['surface']}; border-radius: 3px; min-height: 20px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            QSplitter::handle {{
                background: {c['hover']};
            }}
        """)


# ---------------------------------------------------------------------------
# Диалог-обёртка (для открытия из трея одиночным кликом)
# ---------------------------------------------------------------------------

class HistoryWindow(QDialog):
    """Тонкая обёртка QDialog вокруг _HistoryWidget.

    Остаётся QDialog (не QWidget) — main.py использует сигнал finished
    для сохранения геометрии окна.
    """

    entry_selected = pyqtSignal(str, str)   # forwarded from _HistoryWidget

    def __init__(self, history, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("История переводов")
        self.setMinimumSize(580, 420)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        self._widget = _HistoryWidget(history, theme, parent=self)
        self._widget.entry_selected.connect(self.entry_selected)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._widget)

        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.close)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(12, 4, 12, 8)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def populate(self) -> None:
        self._widget.populate()

    def focus_search(self) -> None:
        """Фокусирует и выделяет поле поиска."""
        self._widget._search.setFocus()
        self._widget._search.selectAll()

    # Алиасы для обратной совместимости с тестами (статические методы были в HistoryWindow)
    _export_csv = staticmethod(_HistoryWidget._export_csv)
    _export_txt = staticmethod(_HistoryWidget._export_txt)

    def __getattr__(self, name: str):
        """Делегирует доступ к атрибутам _widget — обратная совместимость."""
        try:
            widget = object.__getattribute__(self, "_widget")
        except AttributeError:
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")
        return getattr(widget, name)
