import csv
import io

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QListWidget, QListWidgetItem, QAbstractItemView, QLineEdit,
    QPushButton, QLabel, QFileDialog, QMessageBox,
)
from PyQt6.QtCore import Qt, pyqtSignal

from src.core.history import HistoryEntry


class HistoryWindow(QDialog):
    """Окно истории переводов с поиском, удалением выбранных и экспортом."""

    entry_selected = pyqtSignal(str, str)   # original, translated

    def __init__(self, history, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("История переводов")
        self.setMinimumSize(560, 420)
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

        # Список — множественный выбор через Shift/Ctrl
        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.setWordWrap(False)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list.itemDoubleClicked.connect(self._on_double_click)
        self._list.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self._list, stretch=1)

        # Нижняя строка
        bottom = QHBoxLayout()
        bottom.setSpacing(6)

        self._count_label = QLabel("")
        bottom.addWidget(self._count_label)
        bottom.addStretch()

        self._delete_btn = QPushButton("Удалить выбранные")
        self._delete_btn.setEnabled(False)
        self._delete_btn.clicked.connect(self._on_delete_selected)
        bottom.addWidget(self._delete_btn)

        self._export_btn = QPushButton("Экспорт…")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export)
        bottom.addWidget(self._export_btn)

        self._clear_btn = QPushButton("Очистить всё")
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
        has_entries = bool(entries)
        self._clear_btn.setEnabled(has_entries)
        self._export_btn.setEnabled(has_entries)

        for entry in entries:
            orig_p  = entry.original[:45]   + "…" if len(entry.original)  > 45 else entry.original
            trans_p = entry.translated[:45] + "…" if len(entry.translated) > 45 else entry.translated
            lang_tag = f"[{entry.source_lang}→{entry.target_lang}]  " if entry.source_lang else ""
            item = QListWidgetItem(f"{lang_tag}{orig_p}  →  {trans_p}")
            item.setData(Qt.ItemDataRole.UserRole, entry)   # полный HistoryEntry
            item.setToolTip(f"{entry.original}\n\n{entry.translated}")
            self._list.addItem(item)

        self._filter(self._search.text())

    def _filter(self, text: str) -> None:
        text_lower = text.lower()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(text_lower) and text_lower not in item.text().lower())

    def _on_selection_changed(self) -> None:
        self._delete_btn.setEnabled(bool(self._list.selectedItems()))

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

    def _on_clear(self) -> None:
        self._history.clear()
        self._history.save()
        self.populate()

    # ------------------------------------------------------------------
    # Экспорт
    # ------------------------------------------------------------------

    def _on_export(self) -> None:
        entries = self._history.entries
        if not entries:
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт истории",
            "history",
            "CSV (*.csv);;Текст (*.txt)",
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
                writer.writerow([e.original, e.translated, e.source_lang, e.target_lang])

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
