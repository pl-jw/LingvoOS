from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QListWidget, QListWidgetItem, QLineEdit,
    QPushButton, QLabel,
)
from PyQt6.QtCore import Qt, pyqtSignal


class HistoryWindow(QDialog):
    """Окно истории переводов с поиском и открытием в popup."""

    entry_selected = pyqtSignal(str, str)   # original, translated

    def __init__(self, history, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("История переводов")
        self.setMinimumSize(540, 420)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        self._history = history
        self._build_ui()
        self._apply_theme(theme)
        self.populate()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        # Поиск
        self._search = QLineEdit()
        self._search.setPlaceholderText("Поиск по тексту...")
        self._search.textChanged.connect(self._filter)
        layout.addWidget(self._search)

        # Список
        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.setWordWrap(False)
        self._list.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self._list, stretch=1)

        # Нижняя строка
        bottom = QHBoxLayout()
        self._count_label = QLabel("")
        bottom.addWidget(self._count_label)
        bottom.addStretch()
        self._clear_btn = QPushButton("Очистить историю")
        self._clear_btn.clicked.connect(self._on_clear)
        bottom.addWidget(self._clear_btn)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.close)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

    # ------------------------------------------------------------------
    # Данные
    # ------------------------------------------------------------------

    def populate(self) -> None:
        """Перестраивает список из текущей истории."""
        self._list.clear()
        entries = self._history.entries
        self._count_label.setText(f"Записей: {len(entries)}")
        self._clear_btn.setEnabled(bool(entries))

        for entry in entries:
            orig_p  = entry.original[:45]   + "…" if len(entry.original)  > 45 else entry.original
            trans_p = entry.translated[:45] + "…" if len(entry.translated) > 45 else entry.translated
            lang_tag = f"[{entry.source_lang}→{entry.target_lang}]  " if entry.source_lang else ""
            item = QListWidgetItem(f"{lang_tag}{orig_p}  →  {trans_p}")
            item.setData(Qt.ItemDataRole.UserRole, (entry.original, entry.translated))
            item.setToolTip(f"{entry.original}\n\n{entry.translated}")
            self._list.addItem(item)

        # Применяем текущий фильтр поиска
        self._filter(self._search.text())

    def _filter(self, text: str) -> None:
        text_lower = text.lower()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(text_lower) and text_lower not in item.text().lower())

    def _on_double_click(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data:
            self.entry_selected.emit(data[0], data[1])

    def _on_clear(self) -> None:
        self._history.clear()
        self._history.save()
        self.populate()

    # ------------------------------------------------------------------
    # Тема
    # ------------------------------------------------------------------

    def _apply_theme(self, theme: str) -> None:
        from src.ui.popup import _THEMES
        c = _THEMES.get(theme, _THEMES["dark"])
        bg = c["bg"].name()
        self.setStyleSheet(f"""
            QDialog {{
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
                background: {c['blue']}; color: {bg};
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
