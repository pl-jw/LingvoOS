# DAY 21 Flashcard Study Mode — Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a flashcard study dialog to the Словарь tab of MainWindow that tracks per-word progress (level 0–5) across sessions.

**Architecture:** New `DictionaryProgress` class stores word levels in a separate JSON file. New `FlashcardDialog(QDialog)` cycles through up to 20 words (lowest level first), updates progress after each answer, and shows a summary. `_DictWidget` gets a `«Учить»` button that opens the dialog non-modally.

**Tech Stack:** Python 3.11, PyQt6, loguru, existing `Dictionary`/`DictionaryEntry` from `src/core/dictionary.py`, `_THEMES`/`_resolve_theme_name` from `src/ui/popup.py`.

---

## File Map

| Action | File | Responsibility |
|--------|------|----------------|
| Create | `src/core/dict_progress.py` | `DictionaryProgress` — level storage + JSON persistence |
| Create | `src/ui/flashcard_dialog.py` | `FlashcardDialog` — 3-state UI + card queue |
| Modify | `src/ui/main_window.py` | `_DictWidget` (new params + button) + `MainWindow` (new param) |
| Modify | `main.py` | Load `DictionaryProgress`, pass to `MainWindow` |
| Create | `tests/test_dict_progress.py` | 12 unit tests for `DictionaryProgress` |
| Create | `tests/test_flashcard_dialog.py` | 6 tests for dialog + button |

---

## Task 1: DictionaryProgress — core class + 12 tests

**Files:**
- Create: `src/core/dict_progress.py`
- Create: `tests/test_dict_progress.py`

- [ ] **Step 1.1 — Create test file with 12 tests**

  Create `tests/test_dict_progress.py`:

  ```python
  """Тесты DictionaryProgress."""
  import json
  import pytest
  from src.core.dict_progress import DictionaryProgress


  @pytest.fixture(autouse=True)
  def patch_path(monkeypatch, tmp_path):
      monkeypatch.setattr(
          "src.core.dict_progress._progress_path",
          lambda: tmp_path / "dict_progress.json",
      )


  def test_default_level_zero():
      dp = DictionaryProgress()
      assert dp.get_level("run", "RU") == 0


  def test_correct_increments():
      dp = DictionaryProgress()
      dp.correct("run", "RU")
      assert dp.get_level("run", "RU") == 1


  def test_correct_clamps_at_5():
      dp = DictionaryProgress()
      for _ in range(10):
          dp.correct("run", "RU")
      assert dp.get_level("run", "RU") == 5


  def test_wrong_decrements():
      dp = DictionaryProgress()
      for _ in range(3):
          dp.correct("run", "RU")
      dp.wrong("run", "RU")
      assert dp.get_level("run", "RU") == 2


  def test_wrong_clamps_at_0():
      dp = DictionaryProgress()
      dp.wrong("run", "RU")
      assert dp.get_level("run", "RU") == 0


  def test_different_langs_independent():
      dp = DictionaryProgress()
      dp.correct("run", "RU")
      dp.correct("run", "RU")
      dp.correct("run", "DE")
      assert dp.get_level("run", "RU") == 2
      assert dp.get_level("run", "DE") == 1


  def test_case_insensitive_key():
      dp = DictionaryProgress()
      dp.correct("Run", "RU")
      assert dp.get_level("run", "RU") == 1


  def test_load_clamps_out_of_range(tmp_path):
      (tmp_path / "dict_progress.json").write_text(
          json.dumps([{"word": "run", "target_lang": "RU", "level": 7}]),
          encoding="utf-8",
      )
      dp = DictionaryProgress.load()
      assert dp.get_level("run", "RU") == 5


  def test_save_creates_file(tmp_path):
      dp = DictionaryProgress()
      dp.correct("run", "RU")
      dp.save()
      assert (tmp_path / "dict_progress.json").exists()


  def test_save_load_roundtrip():
      dp = DictionaryProgress()
      dp.correct("run", "RU")
      dp.correct("run", "RU")
      dp.correct("table", "RU")
      dp.save()
      dp2 = DictionaryProgress.load()
      assert dp2.get_level("run", "RU") == 2
      assert dp2.get_level("table", "RU") == 1


  def test_load_missing_file():
      dp = DictionaryProgress.load()
      assert dp.get_level("run", "RU") == 0


  def test_load_invalid_json(tmp_path):
      (tmp_path / "dict_progress.json").write_text("not valid json", encoding="utf-8")
      dp = DictionaryProgress.load()
      assert dp.get_level("run", "RU") == 0
  ```

- [ ] **Step 1.2 — Run tests — expect ImportError (module doesn't exist yet)**

  ```
  pytest tests/test_dict_progress.py -v
  ```
  Expected: `ImportError: No module named 'src.core.dict_progress'`

- [ ] **Step 1.3 — Create `src/core/dict_progress.py`**

  ```python
  """
  Прогресс изучения слов из словаря.

  ОБУЧЕНИЕ:
  - Уровень 0–5 хранится отдельно от DictionaryEntry — frozen dataclass не меняется.
  - Ключ: (word.lower(), target_lang) — регистронезависимо.
  - max(0, min(5, v)) при загрузке защищает от невалидных данных.
  """
  import json
  import os
  from pathlib import Path

  from loguru import logger


  def _progress_path() -> Path:
      appdata = os.environ.get("APPDATA", "")
      if appdata:
          return Path(appdata) / "LingvoOS" / "dict_progress.json"
      return Path(__file__).resolve().parent.parent.parent / "dict_progress.json"


  class DictionaryProgress:
      """Хранит уровень знания каждого слова (0–5). Персистируется в JSON."""

      def __init__(self) -> None:
          self._levels: dict[tuple[str, str], int] = {}

      def get_level(self, word: str, target_lang: str) -> int:
          return self._levels.get((word.lower(), target_lang), 0)

      def correct(self, word: str, target_lang: str) -> None:
          key = (word.lower(), target_lang)
          self._levels[key] = min(self._levels.get(key, 0) + 1, 5)

      def wrong(self, word: str, target_lang: str) -> None:
          key = (word.lower(), target_lang)
          self._levels[key] = max(self._levels.get(key, 0) - 1, 0)

      def save(self) -> None:
          path = _progress_path()
          path.parent.mkdir(parents=True, exist_ok=True)
          data = [
              {"word": w, "target_lang": lang, "level": lvl}
              for (w, lang), lvl in self._levels.items()
          ]
          path.write_text(
              json.dumps(data, ensure_ascii=False, indent=2),
              encoding="utf-8",
          )
          logger.debug(f"DictionaryProgress saved: {len(data)} entries")

      @classmethod
      def load(cls) -> "DictionaryProgress":
          """Загружает прогресс из JSON. При любой ошибке — пустой прогресс."""
          dp = cls()
          path = _progress_path()
          try:
              data = json.loads(path.read_text(encoding="utf-8"))
              for item in data:
                  if not isinstance(item, dict):
                      continue
                  word = item.get("word")
                  lang = item.get("target_lang")
                  level = item.get("level")
                  if not isinstance(word, str) or not isinstance(lang, str):
                      continue
                  if not isinstance(level, int):
                      continue
                  dp._levels[(word.lower(), lang)] = max(0, min(5, level))
              logger.debug(f"DictionaryProgress loaded: {len(dp._levels)} entries")
          except FileNotFoundError:
              logger.debug("DictionaryProgress: file not found, starting empty")
          except Exception as e:
              logger.warning(f"DictionaryProgress: load error: {e}")
          return dp
  ```

- [ ] **Step 1.4 — Run tests — expect all 12 PASS**

  ```
  pytest tests/test_dict_progress.py -v
  ```
  Expected: `12 passed`

- [ ] **Step 1.5 — Commit**

  ```
  git add src/core/dict_progress.py tests/test_dict_progress.py
  git commit -m "feat: add DictionaryProgress — word level tracking with JSON persistence"
  ```

---

## Task 2: FlashcardDialog + 3 dialog-state tests

**Files:**
- Create: `src/ui/flashcard_dialog.py`
- Create: `tests/test_flashcard_dialog.py` (partial — 3 dialog tests first)

- [ ] **Step 2.1 — Create test file with first 3 tests (dialog-only)**

  Create `tests/test_flashcard_dialog.py`:

  ```python
  """Тесты FlashcardDialog и кнопки «Учить» в _DictWidget."""
  import pytest
  from PyQt6.QtWidgets import QApplication

  from src.core.dictionary import Dictionary, make_entry
  from src.core.dict_progress import DictionaryProgress
  from src.ui.flashcard_dialog import FlashcardDialog


  @pytest.fixture(scope="session")
  def qapp():
      return QApplication.instance() or QApplication([])


  def _dict_with(*pairs) -> Dictionary:
      """Хелпер: создаёт Dictionary с заданными парами (word, translation)."""
      d = Dictionary()
      for word, trans in pairs:
          d.add(make_entry(word, trans, source_lang="EN", target_lang="RU"))
      return d


  def test_dialog_creates_without_crash(qapp):
      d = _dict_with(("run", "бежать"), ("table", "стол"))
      p = DictionaryProgress()
      dlg = FlashcardDialog(d, p)
      assert dlg is not None


  def test_queue_ordering_by_level(qapp):
      d = _dict_with(("alpha", "альфа"), ("beta", "бета"), ("gamma", "гамма"))
      p = DictionaryProgress()
      # alpha → level 2
      p.correct("alpha", "RU")
      p.correct("alpha", "RU")
      # beta → level 0 (not touched)
      # gamma → level 1
      p.correct("gamma", "RU")
      dlg = FlashcardDialog(d, p)
      assert dlg._cards[0].word == "beta"   # level-0 word must be first


  def test_save_called_after_each_answer(qapp, monkeypatch):
      d = _dict_with(("run", "бежать"), ("table", "стол"))
      p = DictionaryProgress()
      save_calls: list = []
      monkeypatch.setattr(p, "save", lambda: save_calls.append(1))
      dlg = FlashcardDialog(d, p)       # starts in question state
      dlg._show_answer()
      dlg._on_knew()
      assert len(save_calls) == 1


  def test_summary_shows_correct_count(qapp):
      d = _dict_with(("run", "бежать"), ("table", "стол"))
      p = DictionaryProgress()
      dlg = FlashcardDialog(d, p)
      m = len(dlg._cards)
      for _ in range(m):
          dlg._show_answer()
          dlg._on_knew()
      assert f"{m} из {m}" in dlg._summary_label.text()
  ```

- [ ] **Step 2.2 — Run tests — expect ImportError**

  ```
  pytest tests/test_flashcard_dialog.py::test_dialog_creates_without_crash -v
  ```
  Expected: `ImportError: No module named 'src.ui.flashcard_dialog'`

- [ ] **Step 2.3 — Create `src/ui/flashcard_dialog.py`**

  ```python
  """
  Диалог режима изучения слов (карточки).

  ОБУЧЕНИЕ:
  - QDialog как контейнер с тремя состояниями: вопрос → ответ → итоги.
  - Виджеты показываются/скрываются через setVisible() — проще QStackedWidget
    для небольшого набора элементов.
  - __init__ вызывает _show_question() в конце, поэтому диалог всегда стартует
    в состоянии «вопрос» — тесты могут сразу вызывать _show_answer().
  - show() вместо exec() — неблокирующий показ. Ссылка хранится на _DictWidget,
    иначе Python GC уничтожит диалог при первом тике event loop.
  """
  from __future__ import annotations

  from PyQt6.QtWidgets import (
      QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
  )
  from PyQt6.QtCore import Qt

  from src.core.dictionary import Dictionary
  from src.core.dict_progress import DictionaryProgress

  _MAX_SESSION = 20
  _GREEN = {"dark": "#A6E3A1", "light": "#40A02B"}


  class FlashcardDialog(QDialog):
      """Режим карточек: показывает слова по одному, отслеживает прогресс."""

      def __init__(
          self,
          dictionary: Dictionary,
          progress: DictionaryProgress,
          theme: str = "dark",
          parent=None,
      ) -> None:
          super().__init__(parent)
          self._dictionary = dictionary
          self._progress   = progress
          self._theme      = theme
          self._correct    = 0

          entries = dictionary.entries
          entries.sort(key=lambda e: progress.get_level(e.word, e.target_lang))
          self._cards = entries[:_MAX_SESSION]
          self._idx   = 0

          self.setWindowTitle("Изучение слов")
          self.setMinimumSize(420, 300)
          self._build_ui()
          self._apply_theme()
          self._show_question()   # всегда стартуем в состоянии «вопрос»

      # ------------------------------------------------------------------
      # Построение UI
      # ------------------------------------------------------------------

      def _build_ui(self) -> None:
          root = QVBoxLayout(self)
          root.setSpacing(12)
          root.setContentsMargins(24, 20, 24, 20)

          # Прогресс + звёзды
          top = QHBoxLayout()
          self._progress_label = QLabel()
          self._stars_label    = QLabel()
          top.addWidget(self._progress_label)
          top.addStretch()
          top.addWidget(self._stars_label)
          root.addLayout(top)

          # Слово
          self._word_label = QLabel()
          self._word_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
          font = self._word_label.font()
          font.setPixelSize(28)
          font.setBold(True)
          self._word_label.setFont(font)
          root.addWidget(self._word_label)

          # Язык
          self._lang_label = QLabel()
          self._lang_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
          root.addWidget(self._lang_label)

          # Перевод (скрыт до нажатия «Показать»)
          self._trans_label = QLabel()
          self._trans_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
          tf = self._trans_label.font()
          tf.setPixelSize(20)
          self._trans_label.setFont(tf)
          root.addWidget(self._trans_label)

          root.addStretch()

          # Кнопка «Показать перевод»
          self._show_btn = QPushButton("Показать перевод")
          self._show_btn.clicked.connect(self._show_answer)
          root.addWidget(self._show_btn)

          # Кнопки «Знал» / «Не знал»
          btn_row = QHBoxLayout()
          self._knew_btn    = QPushButton("✓ Знал")
          self._unknown_btn = QPushButton("✗ Не знал")
          self._knew_btn.clicked.connect(self._on_knew)
          self._unknown_btn.clicked.connect(self._on_unknown)
          btn_row.addWidget(self._knew_btn)
          btn_row.addWidget(self._unknown_btn)
          root.addLayout(btn_row)

          # Итоги
          self._summary_label = QLabel()
          self._summary_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
          sf = self._summary_label.font()
          sf.setPixelSize(20)
          self._summary_label.setFont(sf)
          root.addWidget(self._summary_label)

          self._close_btn = QPushButton("Закрыть")
          self._close_btn.clicked.connect(self.accept)
          root.addWidget(self._close_btn)

      def _apply_theme(self) -> None:
          from src.ui.popup import _THEMES, _resolve_theme_name
          resolved = _resolve_theme_name(self._theme)
          c = dict(_THEMES[resolved])
          bg    = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
          red   = c["red"]
          green = _GREEN.get(resolved, "#A6E3A1")
          self.setStyleSheet(f"""
              QDialog {{ background: {bg}; }}
              QLabel  {{ color: {c['text']}; background: transparent; }}
              QPushButton {{
                  background: {c['surface']}; color: {c['text']};
                  border-radius: 6px; padding: 8px 16px;
              }}
              QPushButton:hover {{ background: {c['hover']}; }}
          """)
          self._knew_btn.setStyleSheet(
              f"background: {green}; color: #1E1E2E;"
              f" border-radius: 6px; padding: 8px 16px;"
          )
          self._unknown_btn.setStyleSheet(
              f"background: {red}; color: #1E1E2E;"
              f" border-radius: 6px; padding: 8px 16px;"
          )

      # ------------------------------------------------------------------
      # Состояния (state machine)
      # ------------------------------------------------------------------

      def _show_question(self) -> None:
          if self._idx >= len(self._cards):
              self._show_summary()
              return
          entry = self._cards[self._idx]
          level = self._progress.get_level(entry.word, entry.target_lang)
          m     = len(self._cards)
          self._progress_label.setText(f"{self._idx + 1} / {m}")
          self._stars_label.setText("★" * level + "☆" * (5 - level))
          self._word_label.setText(entry.word)
          self._lang_label.setText(entry.source_lang or "?")
          # показываем элементы вопроса, скрываем остальные
          for w in (self._word_label, self._lang_label,
                    self._progress_label, self._stars_label, self._show_btn):
              w.setVisible(True)
          for w in (self._trans_label, self._knew_btn, self._unknown_btn,
                    self._summary_label, self._close_btn):
              w.setVisible(False)

      def _show_answer(self) -> None:
          entry = self._cards[self._idx]
          self._trans_label.setText(entry.translation)
          self._trans_label.setVisible(True)
          self._show_btn.setVisible(False)
          self._knew_btn.setVisible(True)
          self._unknown_btn.setVisible(True)

      def _on_knew(self) -> None:
          entry = self._cards[self._idx]
          self._progress.correct(entry.word, entry.target_lang)
          self._progress.save()
          self._correct += 1
          self._idx += 1
          self._show_question()

      def _on_unknown(self) -> None:
          entry = self._cards[self._idx]
          self._progress.wrong(entry.word, entry.target_lang)
          self._progress.save()
          self._idx += 1
          self._show_question()

      def _show_summary(self) -> None:
          m = len(self._cards)
          self._summary_label.setText(f"Готово! {self._correct} из {m} правильно")
          for w in (self._word_label, self._lang_label,
                    self._progress_label, self._stars_label,
                    self._show_btn, self._trans_label,
                    self._knew_btn, self._unknown_btn):
              w.setVisible(False)
          self._summary_label.setVisible(True)
          self._close_btn.setVisible(True)
  ```

- [ ] **Step 2.4 — Run 4 dialog tests — expect all PASS**

  ```
  pytest tests/test_flashcard_dialog.py -v
  ```
  Expected: `4 passed`

- [ ] **Step 2.5 — Commit**

  ```
  git add src/ui/flashcard_dialog.py tests/test_flashcard_dialog.py
  git commit -m "feat: add FlashcardDialog — card-based study mode"
  ```

---

## Task 3: Modify `_DictWidget` + `MainWindow` + 2 button tests

**Files:**
- Modify: `src/ui/main_window.py` (lines 183–271 for `_DictWidget`; lines 421–451 for `MainWindow.__init__`; line 478 for `_build_ui`)
- Modify: `tests/test_flashcard_dialog.py` (add 2 button tests)

- [ ] **Step 3.1 — Add 2 button tests to `tests/test_flashcard_dialog.py`**

  Append to the end of `tests/test_flashcard_dialog.py`:

  ```python
  from src.ui.main_window import _DictWidget


  def test_study_btn_disabled_empty_dict(qapp):
      d = Dictionary()
      p = DictionaryProgress()
      w = _DictWidget(d, p)
      assert not w._study_btn.isEnabled()


  def test_study_btn_enabled_with_entries(qapp):
      d = _dict_with(("run", "бежать"))
      p = DictionaryProgress()
      w = _DictWidget(d, p)
      assert w._study_btn.isEnabled()
  ```

- [ ] **Step 3.2 — Run new button tests — expect AttributeError (`_DictWidget` has no `_study_btn`)**

  ```
  pytest tests/test_flashcard_dialog.py::test_study_btn_disabled_empty_dict -v
  ```
  Expected: `AttributeError: '_DictWidget' object has no attribute '_study_btn'`

- [ ] **Step 3.3 — Modify `_DictWidget.__init__` in `src/ui/main_window.py`**

  Replace:
  ```python
  class _DictWidget(QWidget):
      """Вкладка «Словарь»: список сохранённых слов + поиск + удаление."""

      def __init__(self, dictionary: Dictionary, parent=None) -> None:
          super().__init__(parent)
          self._dictionary = dictionary
          self._build_ui()
          self.populate()
  ```
  With:
  ```python
  class _DictWidget(QWidget):
      """Вкладка «Словарь»: список сохранённых слов + поиск + удаление."""

      def __init__(
          self,
          dictionary: Dictionary,
          progress=None,
          theme: str = "dark",
          parent=None,
      ) -> None:
          super().__init__(parent)
          self._dictionary = dictionary
          self._theme      = theme
          self._flashcard_dlg = None   # предотвращает GC при show()
          from src.core.dict_progress import DictionaryProgress as _DP
          self._progress = progress if progress is not None else _DP()
          self._build_ui()
          self.populate()
  ```

- [ ] **Step 3.4 — Add `_study_btn` to `_build_ui` in `_DictWidget`**

  In `_build_ui`, locate the bottom row block and replace:
  ```python
          bottom = QHBoxLayout()
          self._count_label = QLabel("")
          bottom.addWidget(self._count_label)
          bottom.addStretch()
          self._delete_btn = QPushButton("Удалить выбранное")
          self._delete_btn.setEnabled(False)
          self._delete_btn.clicked.connect(self._on_delete)
          bottom.addWidget(self._delete_btn)
          layout.addLayout(bottom)
  ```
  With:
  ```python
          bottom = QHBoxLayout()
          self._count_label = QLabel("")
          bottom.addWidget(self._count_label)
          bottom.addStretch()
          self._delete_btn = QPushButton("Удалить выбранное")
          self._delete_btn.setEnabled(False)
          self._delete_btn.clicked.connect(self._on_delete)
          bottom.addWidget(self._delete_btn)
          self._study_btn = QPushButton("Учить")
          self._study_btn.setEnabled(False)
          self._study_btn.clicked.connect(self._on_study)
          bottom.addWidget(self._study_btn)
          layout.addLayout(bottom)
  ```

- [ ] **Step 3.5 — Update `populate()` and add `_on_study()` to `_DictWidget`**

  In `populate()`, add one line at the very end (after `self._filter(...)`):
  ```python
      def populate(self) -> None:
          self._list.clear()
          entries = self._dictionary.entries
          self._count_label.setText(f"Слов: {len(entries)}")
          for entry in entries:
              lang_tag = f"[{entry.target_lang}]" if entry.target_lang else ""
              text = f"{entry.word}  →  {entry.translation}  {lang_tag}"
              item = QListWidgetItem(text)
              item.setData(Qt.ItemDataRole.UserRole, entry)
              self._list.addItem(item)
          self._filter(self._search.text())
          self._study_btn.setEnabled(bool(self._dictionary.entries))  # NEW
  ```

  Add `_on_study` method after `_on_delete`:
  ```python
      def _on_study(self) -> None:
          from src.ui.flashcard_dialog import FlashcardDialog
          self._flashcard_dlg = FlashcardDialog(
              self._dictionary, self._progress, theme=self._theme, parent=self
          )
          self._flashcard_dlg.show()
  ```

- [ ] **Step 3.6 — Update `MainWindow.__init__` to accept `progress`**

  Replace the `MainWindow.__init__` signature:
  ```python
      def __init__(
          self,
          history: TranslationHistory,
          stats: TranslationStats,
          dictionary: Dictionary,
          app_settings,
          translator=None,
          phonetics=None,
          tts=None,
          executor=None,
          parent=None,
      ) -> None:
          super().__init__(parent)
          self._history     = history
          self._stats       = stats
          self._dictionary  = dictionary
          self._app_settings = app_settings
          self._translator  = translator
          self._phonetics   = phonetics
          self._tts         = tts
          self._executor    = executor
  ```
  With:
  ```python
      def __init__(
          self,
          history: TranslationHistory,
          stats: TranslationStats,
          dictionary: Dictionary,
          app_settings,
          progress=None,          # NEW
          translator=None,
          phonetics=None,
          tts=None,
          executor=None,
          parent=None,
      ) -> None:
          super().__init__(parent)
          self._history      = history
          self._stats        = stats
          self._dictionary   = dictionary
          self._app_settings = app_settings
          self._translator   = translator
          self._phonetics    = phonetics
          self._tts          = tts
          self._executor     = executor
          from src.core.dict_progress import DictionaryProgress as _DP
          self._progress = progress if progress is not None else _DP()
  ```

- [ ] **Step 3.7 — Update `_build_ui` in `MainWindow` to pass `progress` and `theme`**

  Replace:
  ```python
          self._dict_widget = _DictWidget(self._dictionary, parent=self)
  ```
  With:
  ```python
          self._dict_widget = _DictWidget(
              self._dictionary,
              progress=self._progress,
              theme=self._app_settings.theme,
              parent=self,
          )
  ```

- [ ] **Step 3.8 — Run all 6 tests in test_flashcard_dialog.py — expect all PASS**

  ```
  pytest tests/test_flashcard_dialog.py -v
  ```
  Expected: `6 passed`

- [ ] **Step 3.9 — Run full test suite — expect no regressions**

  ```
  pytest --tb=short -q
  ```
  Expected: all existing tests still pass + 6 new ones.

- [ ] **Step 3.10 — Commit**

  ```
  git add src/ui/main_window.py tests/test_flashcard_dialog.py
  git commit -m "feat: add Учить button to _DictWidget, wire FlashcardDialog"
  ```

---

## Task 4: Wire `main.py` + final test run

**Files:**
- Modify: `main.py` (import + load + pass to MainWindow)

- [ ] **Step 4.1 — Add import to `main.py`**

  Find the existing dictionary import:
  ```python
  from src.core.dictionary import Dictionary
  ```
  Add after it:
  ```python
  from src.core.dict_progress import DictionaryProgress
  ```

- [ ] **Step 4.2 — Add `DictionaryProgress.load()` inside `main()`**

  Find in `main()`:
  ```python
      history    = TranslationHistory.load(max_size=100)
      stats      = TranslationStats.load()
      dictionary = Dictionary.load()
  ```
  Add one line after `dictionary = Dictionary.load()`:
  ```python
      progress   = DictionaryProgress.load()
  ```

- [ ] **Step 4.3 — Pass `progress` to `MainWindow` in `open_main_window()`**

  Find inside `open_main_window()`:
  ```python
          w = MainWindow(
              history=history,
              stats=stats,
              dictionary=dictionary,
              app_settings=app_settings,
              translator=translator,
              phonetics=phonetics,
              tts=tts,
              executor=executor,
          )
  ```
  Replace with:
  ```python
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
  ```

- [ ] **Step 4.4 — Run full test suite**

  ```
  pytest --tb=short -q
  ```
  Expected: all tests pass (282 old + 18 new = 300 total).

- [ ] **Step 4.5 — Final commit**

  ```
  git add main.py
  git commit -m "feat: DAY 21 — wire DictionaryProgress in main.py"
  ```

---

## Done

All 4 tasks complete. Run `pytest -q` for final confirmation, then update `docs/LingvoOS_Daily_Skill.md` with the DAY 21 entry.
