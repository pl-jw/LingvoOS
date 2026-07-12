/**
 * LingvoOS — Dashboard Script
 *
 * Полноэкранная панель управления:
 * - История переводов (поиск, фильтр, избранное, удаление)
 * - Словарь (прогресс, поиск, удаление)
 * - Флеш-карточки (тренировка слов)
 * - Статистика (графики, топ языков)
 */

const LANGUAGES = [
  { code: "RU", label: "Русский" },
  { code: "DE", label: "Немецкий" },
  { code: "FR", label: "Французский" },
  { code: "ES", label: "Испанский" },
  { code: "EN-GB", label: "Английский" },
  { code: "HE", label: "Иврит" },
];

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);

// ─── Tab navigation ─────────────────────────────────────────────

$$(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".nav-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    $$(".tab-panel").forEach((p) => p.classList.remove("active"));
    $(`#tab-${btn.dataset.tab}`).classList.add("active");

    // Load data for the tab
    switch (btn.dataset.tab) {
      case "history": loadHistory(); break;
      case "dictionary": loadDictionary(); break;
      case "flashcards": loadFlashcardsSetup(); break;
      case "stats": loadStats(); break;
    }
  });
});

// ═══════════════════════════════════════════════════════════════════
// HISTORY
// ═══════════════════════════════════════════════════════════════════

let historyData = [];

async function loadHistory() {
  const data = await chrome.runtime.sendMessage({ action: "getHistory" });
  historyData = data.entries || [];
  renderHistory();
}

function renderHistory(filter = "") {
  const list = $("#history-list");
  let entries = historyData;

  if (filter) {
    const q = filter.toLowerCase();
    entries = entries.filter(
      (e) =>
        e.original.toLowerCase().includes(q) ||
        e.translated.toLowerCase().includes(q)
    );
  }

  if (entries.length === 0) {
    list.innerHTML = `<div class="empty-state">${filter ? "Ничего не найдено" : "История пуста"}</div>`;
    return;
  }

  list.innerHTML = entries
    .map(
      (e, i) => `
    <div class="history-item" data-index="${i}">
      <span class="hi-original" title="${esc(e.original)}">${esc(trunc(e.original, 35))}</span>
      <span class="hi-arrow">→</span>
      <span class="hi-translated" title="${esc(e.translated)}">${esc(trunc(e.translated, 45))}</span>
      <span class="hi-lang">${e.sourceLang || "?"} → ${e.targetLang || "?"}</span>
      <div class="hi-actions">
        <button class="hi-btn hi-btn-tts" title="Озвучить">▶</button>
        <button class="hi-btn hi-btn-fav ${e.isFavorite ? "active" : ""}" title="Избранное">${e.isFavorite ? "★" : "☆"}</button>
        <button class="hi-btn hi-btn-dict" title="В словарь">📖</button>
        <button class="hi-btn hi-btn-del" title="Удалить">🗑</button>
      </div>
    </div>
  `
    )
    .join("");

  // Event listeners
  list.querySelectorAll(".hi-btn-fav").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = parseInt(btn.closest(".history-item").dataset.index);
      await chrome.runtime.sendMessage({ action: "toggleFavorite", index: idx });
      loadHistory();
    });
  });

  list.querySelectorAll(".hi-btn-del").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = parseInt(btn.closest(".history-item").dataset.index);
      await chrome.runtime.sendMessage({ action: "removeFromHistory", indices: [idx] });
      loadHistory();
    });
  });

  list.querySelectorAll(".hi-btn-tts").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.closest(".history-item").dataset.index);
      const entry = historyData[idx];
      if (entry) speak(entry.translated, entry.targetLang);
    });
  });

  list.querySelectorAll(".hi-btn-dict").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = parseInt(btn.closest(".history-item").dataset.index);
      const e = historyData[idx];
      if (e) {
        await chrome.runtime.sendMessage({
          action: "addToDict",
          entry: {
            word: e.original,
            translation: e.translated,
            sourceLang: e.sourceLang,
            targetLang: e.targetLang,
          },
        });
        btn.textContent = "✓";
        setTimeout(() => (btn.textContent = "📖"), 1200);
      }
    });
  });
}

$("#history-search").addEventListener("input", (e) => renderHistory(e.target.value));

$("#history-clear").addEventListener("click", async () => {
  if (confirm("Очистить всю историю?")) {
    await chrome.runtime.sendMessage({ action: "clearHistory" });
    loadHistory();
  }
});

// ═══════════════════════════════════════════════════════════════════
// DICTIONARY
// ═══════════════════════════════════════════════════════════════════

let dictData = [];
let dictProgress = {};

async function loadDictionary() {
  const [dictResp, progResp] = await Promise.all([
    chrome.runtime.sendMessage({ action: "getDictionary" }),
    chrome.runtime.sendMessage({ action: "getDictProgress" }),
  ]);
  dictData = dictResp.entries || [];
  dictProgress = progResp || {};

  // Populate language filter
  const langFilter = $("#dict-lang-filter");
  const langs = [...new Set(dictData.map((e) => e.targetLang))];
  langFilter.innerHTML = '<option value="">Все языки</option>';
  langs.forEach((l) => {
    const opt = document.createElement("option");
    opt.value = l;
    opt.textContent = LANGUAGES.find((x) => x.code === l)?.label || l;
    langFilter.appendChild(opt);
  });

  renderDictionary();
}

function renderDictionary(filter = "", langFilter = "") {
  const list = $("#dict-list");
  let entries = dictData;

  if (filter) {
    const q = filter.toLowerCase();
    entries = entries.filter(
      (e) =>
        e.word.toLowerCase().includes(q) ||
        e.translation.toLowerCase().includes(q)
    );
  }

  if (langFilter) {
    entries = entries.filter((e) => e.targetLang === langFilter);
  }

  if (entries.length === 0) {
    list.innerHTML = `<div class="empty-state">${filter || langFilter ? "Ничего не найдено" : "Словарь пуст"}</div>`;
    return;
  }

  list.innerHTML = entries
    .map((e) => {
      const key = `${e.word.toLowerCase()}|${e.targetLang}`;
      const level = dictProgress[key] || 0;
      const dots = Array.from({ length: 5 }, (_, i) => {
        const filled = i < level;
        const cls = filled
          ? level <= 1 ? "filled low" : level <= 3 ? "filled mid" : "filled high"
          : "";
        return `<div class="di-dot ${cls}"></div>`;
      }).join("");

      return `
        <div class="dict-item" data-word="${esc(e.word)}" data-lang="${e.targetLang}">
          <span class="di-word">${esc(e.word)}</span>
          <span class="hi-arrow">→</span>
          <span class="di-translation">${esc(e.translation)}</span>
          <span class="hi-lang">${e.targetLang}</span>
          <div class="di-level" title="Уровень ${level}/5">${dots}</div>
          <div class="hi-actions">
            <button class="hi-btn hi-btn-tts" title="Озвучить">▶</button>
            <button class="hi-btn hi-btn-del" title="Удалить">🗑</button>
          </div>
        </div>
      `;
    })
    .join("");

  // Events
  list.querySelectorAll(".hi-btn-tts").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".dict-item");
      speak(item.dataset.word, "en-US");
    });
  });

  list.querySelectorAll(".hi-btn-del").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = btn.closest(".dict-item");
      await chrome.runtime.sendMessage({
        action: "removeFromDict",
        word: item.dataset.word,
        targetLang: item.dataset.lang,
      });
      loadDictionary();
    });
  });
}

$("#dict-search").addEventListener("input", () => {
  renderDictionary($("#dict-search").value, $("#dict-lang-filter").value);
});

$("#dict-lang-filter").addEventListener("change", () => {
  renderDictionary($("#dict-search").value, $("#dict-lang-filter").value);
});

// ═══════════════════════════════════════════════════════════════════
// FLASHCARDS
// ═══════════════════════════════════════════════════════════════════

let fcCards = [];
let fcIndex = 0;
let fcCorrectCount = 0;
let fcWrongCount = 0;
let fcRevealed = false;

async function loadFlashcardsSetup() {
  const dictResp = await chrome.runtime.sendMessage({ action: "getDictionary" });
  const dict = dictResp.entries || [];

  // Populate filter
  const langFilter = $("#fc-lang-filter");
  const langs = [...new Set(dict.map((e) => e.targetLang))];
  langFilter.innerHTML = '<option value="">Все языки</option>';
  langs.forEach((l) => {
    const opt = document.createElement("option");
    opt.value = l;
    opt.textContent = LANGUAGES.find((x) => x.code === l)?.label || l;
    langFilter.appendChild(opt);
  });

  if (dict.length === 0) {
    $("#fc-empty").style.display = "";
    $("#fc-area").style.display = "none";
    $("#fc-done").style.display = "none";
  } else {
    $("#fc-empty").style.display = "none";
  }
}

function shuffleArray(arr) {
  for (let i = arr.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [arr[i], arr[j]] = [arr[j], arr[i]];
  }
  return arr;
}

async function startFlashcards() {
  const dictResp = await chrome.runtime.sendMessage({ action: "getDictionary" });
  let dict = dictResp.entries || [];

  const lang = $("#fc-lang-filter").value;
  if (lang) dict = dict.filter((e) => e.targetLang === lang);

  if (dict.length === 0) {
    $("#fc-empty").style.display = "";
    $("#fc-area").style.display = "none";
    return;
  }

  fcCards = shuffleArray([...dict]);
  fcIndex = 0;
  fcCorrectCount = 0;
  fcWrongCount = 0;

  $("#fc-empty").style.display = "none";
  $("#fc-done").style.display = "none";
  $("#fc-area").style.display = "flex";

  showCard();
}

function showCard() {
  if (fcIndex >= fcCards.length) {
    finishFlashcards();
    return;
  }

  const card = fcCards[fcIndex];
  fcRevealed = false;

  $("#fc-counter").textContent = `${fcIndex + 1} / ${fcCards.length}`;
  $("#fc-bar").style.width = `${((fcIndex) / fcCards.length) * 100}%`;

  $("#fc-front").textContent = card.word;
  $("#fc-back").textContent = card.translation;
  $("#fc-back").style.display = "none";

  $("#fc-actions").style.display = "flex";
  $("#fc-show").style.display = "";
  $("#fc-correct").style.display = "none";
  $("#fc-wrong").style.display = "none";
}

function revealCard() {
  fcRevealed = true;
  $("#fc-back").style.display = "";
  $("#fc-show").style.display = "none";
  $("#fc-correct").style.display = "";
  $("#fc-wrong").style.display = "";
}

async function answerCard(correct) {
  const card = fcCards[fcIndex];
  if (correct) {
    fcCorrectCount++;
    await chrome.runtime.sendMessage({
      action: "progressCorrect",
      word: card.word,
      targetLang: card.targetLang,
    });
  } else {
    fcWrongCount++;
    await chrome.runtime.sendMessage({
      action: "progressWrong",
      word: card.word,
      targetLang: card.targetLang,
    });
  }

  fcIndex++;
  showCard();
}

function finishFlashcards() {
  $("#fc-area").style.display = "none";
  $("#fc-done").style.display = "";
  $("#fc-bar").style.width = "100%";

  const total = fcCorrectCount + fcWrongCount;
  const pct = total > 0 ? Math.round((fcCorrectCount / total) * 100) : 0;
  $("#fc-done-stats").textContent = `Правильно: ${fcCorrectCount} из ${total} (${pct}%)`;
}

// Events
$("#fc-start").addEventListener("click", startFlashcards);
$("#fc-restart").addEventListener("click", startFlashcards);
$("#fc-show").addEventListener("click", revealCard);
$("#fc-correct").addEventListener("click", () => answerCard(true));
$("#fc-wrong").addEventListener("click", () => answerCard(false));

// Click on card reveals it too
$("#fc-card").addEventListener("click", () => {
  if (!fcRevealed) revealCard();
});

// ═══════════════════════════════════════════════════════════════════
// STATS
// ═══════════════════════════════════════════════════════════════════

const BAR_COLORS = ["color-accent", "color-green", "color-yellow", "color-peach", "color-mauve", "color-red"];

async function loadStats() {
  const [stats, dictResp, progress] = await Promise.all([
    chrome.runtime.sendMessage({ action: "getStats" }),
    chrome.runtime.sendMessage({ action: "getDictionary" }),
    chrome.runtime.sendMessage({ action: "getDictProgress" }),
  ]);

  const dict = dictResp.entries || [];

  // Total
  $("#stat-total").textContent = stats.totalWords || 0;
  $("#stat-dict-count").textContent = dict.length;

  // Mastered (level 5)
  let mastered = 0;
  for (const entry of dict) {
    const key = `${entry.word.toLowerCase()}|${entry.targetLang}`;
    if ((progress[key] || 0) >= 5) mastered++;
  }
  $("#stat-mastered").textContent = mastered;

  // Top languages
  const langCounts = stats.langCounts || {};
  const topLangs = Object.entries(langCounts)
    .sort(([, a], [, b]) => b - a)
    .slice(0, 6);

  const maxLang = topLangs.length > 0 ? topLangs[0][1] : 1;
  const langsContainer = $("#stats-langs");
  langsContainer.innerHTML = topLangs.length > 0
    ? topLangs.map(([lang, count], i) => {
        const pct = Math.max(5, (count / maxLang) * 100);
        const label = LANGUAGES.find((l) => l.code === lang)?.label || lang;
        return `
          <div class="stat-bar-row">
            <span class="stat-bar-label">${label}</span>
            <div class="stat-bar-track">
              <div class="stat-bar-fill ${BAR_COLORS[i % BAR_COLORS.length]}" style="width:${pct}%">
                ${count}
              </div>
            </div>
          </div>`;
      }).join("")
    : '<div class="empty-state">Нет данных</div>';

  // Progress distribution
  const levels = [0, 0, 0, 0, 0, 0]; // 0..5
  for (const entry of dict) {
    const key = `${entry.word.toLowerCase()}|${entry.targetLang}`;
    const lvl = Math.min(5, Math.max(0, progress[key] || 0));
    levels[lvl]++;
  }

  const maxLvl = Math.max(1, ...levels);
  const levelLabels = ["Новые", "Уровень 1", "Уровень 2", "Уровень 3", "Уровень 4", "Изучено"];
  const progressContainer = $("#stats-progress");
  progressContainer.innerHTML = dict.length > 0
    ? levels.map((count, i) => {
        const pct = Math.max(count > 0 ? 5 : 0, (count / maxLvl) * 100);
        return `
          <div class="stat-bar-row">
            <span class="stat-bar-label">${levelLabels[i]}</span>
            <div class="stat-bar-track">
              <div class="stat-bar-fill ${BAR_COLORS[i % BAR_COLORS.length]}" style="width:${pct}%">
                ${count}
              </div>
            </div>
          </div>`;
      }).join("")
    : '<div class="empty-state">Добавьте слова в словарь</div>';
}

// ═══════════════════════════════════════════════════════════════════
// UTILS
// ═══════════════════════════════════════════════════════════════════

function esc(str) {
  const el = document.createElement("span");
  el.textContent = str;
  return el.innerHTML;
}

function trunc(str, len) {
  return str.length > len ? str.slice(0, len - 1) + "…" : str;
}

function speak(text, lang) {
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const langMap = {
    RU: "ru-RU", DE: "de-DE", FR: "fr-FR", ES: "es-ES",
    "EN-GB": "en-GB", HE: "he-IL", EN: "en-US",
  };
  u.lang = langMap[lang] || lang || "en-US";
  u.rate = 0.95;
  speechSynthesis.speak(u);
}

// ─── Init ───────────────────────────────────────────────────────

loadHistory();
