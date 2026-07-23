/**
 * LingvoOS — Extension Popup Script
 *
 * Мини-панель при клике на иконку расширения:
 * - Ручной перевод
 * - Последние переводы
 * - Настройки
 * - Ссылка на Dashboard
 */

const LANGUAGES = [
  { code: "RU",    label: "Русский" },
  { code: "EN-US", label: "Английский (США)" },
  { code: "EN-GB", label: "Английский (UK)" },
  { code: "DE",    label: "Немецкий" },
  { code: "FR",    label: "Французский" },
  { code: "ES",    label: "Испанский" },
  { code: "IT",    label: "Итальянский" },
  { code: "PT",    label: "Португальский" },
  { code: "TR",    label: "Турецкий" },
  { code: "PL",    label: "Польский" },
  { code: "UK",    label: "Украинский" },
  { code: "HE",    label: "Иврит" },
  { code: "JA",    label: "Японский" },
  { code: "ZH",    label: "Китайский" },
  { code: "KO",    label: "Корейский" },
  { code: "AR",    label: "Арабский" },
  { code: "HI",    label: "Хинди" },
  { code: "KK",    label: "Казахский" },
  { code: "NL",    label: "Нидерландский" },
  { code: "SV",    label: "Шведский" },
];

// ─── DOM ──────────────────────────────────────────────────────────

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const inputText = $("#input-text");
const btnTranslate = $("#btn-translate");
const resultArea = $("#translate-result");
const resultOriginal = $("#result-original");
const resultTranslated = $("#result-translated");
const btnCopyResult = $("#btn-copy-result");
const btnTtsResult = $("#btn-tts-result");
const btnDictResult = $("#btn-dict-result");
const recentHistory = $("#recent-history");
const btnTranslatePage = $("#btn-translate-page");
const btnDashboard = $("#btn-dashboard");
const btnSettings = $("#btn-settings");
const settingsPanel = $("#settings-panel");
const btnSettingsClose = $("#btn-settings-close");
const settingApiKey = $("#setting-api-key");
const settingLang = $("#setting-lang");
const settingTheme = $("#setting-theme");
const settingTts = $("#setting-tts");
const settingTimeout = $("#setting-timeout");
const btnSaveSettings = $("#btn-save-settings");
const settingVoiceoverVoice = $("#setting-voiceover-voice");
const settingVoiceoverVol = $("#setting-voiceover-vol");
const settingVoiceoverVolVal = $("#setting-voiceover-vol-val");
const settingVoiceoverOrigVol = $("#setting-voiceover-orig-vol");
const settingVoiceoverOrigVolVal = $("#setting-voiceover-orig-vol-val");
const settingAzureKey = $("#setting-azure-key");
const settingAzureRegion = $("#setting-azure-region");
const settingAzureTranslatorKey = $("#setting-azure-translator-key");
const settingAzureTranslatorRegion = $("#setting-azure-translator-region");

// ─── Init ─────────────────────────────────────────────────────────

let currentSettings = {};
let lastTranslation = null;

async function init() {
  // Заполняем select языков
  LANGUAGES.forEach((lang) => {
    const opt = document.createElement("option");
    opt.value = lang.code;
    opt.textContent = lang.label;
    settingLang.appendChild(opt);
  });

  // Загружаем настройки
  currentSettings = await chrome.runtime.sendMessage({ action: "getSettings" });
  applyTheme(currentSettings.theme);
  settingApiKey.value = currentSettings.deeplApiKey || "";
  settingLang.value = currentSettings.targetLang || "RU";
  settingTheme.value = currentSettings.theme || "dark";
  settingTts.checked = currentSettings.ttsEnabled !== false;
  settingTimeout.value = currentSettings.popupCloseTimeout || 0;

  // Voiceover settings
  loadVoiceoverVoices();
  settingVoiceoverVol.value = Math.round((currentSettings.voiceoverVolume ?? 0.85) * 100);
  settingVoiceoverVolVal.textContent = `${settingVoiceoverVol.value}%`;
  settingVoiceoverOrigVol.value = Math.round((currentSettings.voiceoverOriginalVolume ?? 0.15) * 100);
  settingVoiceoverOrigVolVal.textContent = `${settingVoiceoverOrigVol.value}%`;

  settingVoiceoverVol.addEventListener("input", () => {
    settingVoiceoverVolVal.textContent = `${settingVoiceoverVol.value}%`;
  });
  settingVoiceoverOrigVol.addEventListener("input", () => {
    settingVoiceoverOrigVolVal.textContent = `${settingVoiceoverOrigVol.value}%`;
  });

  settingAzureKey.value = currentSettings.azureSpeechKey || "";
  settingAzureRegion.value = currentSettings.azureSpeechRegion || "";
  settingAzureTranslatorKey.value = currentSettings.azureTranslatorKey || "";
  settingAzureTranslatorRegion.value = currentSettings.azureTranslatorRegion || "";

  // Загружаем историю
  loadRecentHistory();

  // Состояние кнопки перевода страницы
  checkPageTranslateState();

  // Фокус на поле ввода
  inputText.focus();
}

function applyTheme(theme) {
  let resolved = theme;
  if (theme === "auto") {
    resolved = window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }
  document.documentElement.classList.remove("theme-light");
  if (resolved === "light") {
    document.documentElement.classList.add("theme-light");
  }
}

// ─── Перевод ──────────────────────────────────────────────────────

async function doTranslate() {
  const text = inputText.value.trim();
  if (!text) return;

  btnTranslate.disabled = true;
  btnTranslate.textContent = "…";
  resultArea.style.display = "block";
  resultOriginal.textContent = text;
  resultTranslated.textContent = "переводим…";

  try {
    const result = await chrome.runtime.sendMessage({
      action: "translate",
      text,
      targetLang: currentSettings.targetLang,
    });

    lastTranslation = result;
    resultTranslated.textContent = result.translatedText;

    if (result.isError) {
      resultTranslated.style.color = "var(--red)";
    } else {
      resultTranslated.style.color = "";
      // Обновляем историю
      loadRecentHistory();
    }
  } catch (err) {
    resultTranslated.textContent = `Ошибка: ${err.message}`;
    resultTranslated.style.color = "var(--red)";
  }

  btnTranslate.disabled = false;
  btnTranslate.textContent = "→";
}

btnTranslate.addEventListener("click", doTranslate);
inputText.addEventListener("keydown", (e) => {
  if (e.key === "Enter") doTranslate();
});

// ─── Кнопки результата ──────────────────────────────────────────

btnCopyResult.addEventListener("click", () => {
  if (lastTranslation) {
    navigator.clipboard.writeText(lastTranslation.translatedText);
    btnCopyResult.textContent = "✓";
    setTimeout(() => (btnCopyResult.textContent = "⎘"), 1200);
  }
});

btnTtsResult.addEventListener("click", () => {
  if (lastTranslation && !lastTranslation.isError) {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(lastTranslation.translatedText);
    u.lang = langToTTSCode(lastTranslation.targetLang);
    speechSynthesis.speak(u);
  }
});

btnDictResult.addEventListener("click", async () => {
  if (!lastTranslation || lastTranslation.isError) return;
  await chrome.runtime.sendMessage({
    action: "addToDict",
    entry: {
      word: lastTranslation.sourceText,
      translation: lastTranslation.translatedText,
      sourceLang: lastTranslation.sourceLang,
      targetLang: lastTranslation.targetLang,
    },
  });
  btnDictResult.textContent = "✓";
  setTimeout(() => (btnDictResult.textContent = "📖"), 1200);
});

function langToTTSCode(code) {
  const map = {
    RU: "ru-RU", DE: "de-DE", FR: "fr-FR", ES: "es-ES",
    "EN-GB": "en-GB", HE: "he-IL", EN: "en-US",
  };
  return map[code] || map[code?.split("-")[0]] || "en-US";
}

// ─── История ──────────────────────────────────────────────────────

async function loadRecentHistory() {
  const data = await chrome.runtime.sendMessage({ action: "getHistory" });
  const entries = data.entries || [];

  if (entries.length === 0) {
    recentHistory.innerHTML = '<div class="empty-state">Пока пусто</div>';
    return;
  }

  recentHistory.innerHTML = "";
  entries.slice(0, 7).forEach((entry) => {
    const item = document.createElement("div");
    item.className = "recent-item";

    const origSpan = document.createElement("span");
    origSpan.className = "recent-orig";
    origSpan.textContent = truncate(entry.original, 20);

    const arrow = document.createElement("span");
    arrow.className = "recent-arrow";
    arrow.textContent = "→";

    const transSpan = document.createElement("span");
    transSpan.className = "recent-trans";
    transSpan.textContent = truncate(entry.translated, 28);

    item.appendChild(origSpan);
    item.appendChild(arrow);
    item.appendChild(transSpan);

    if (entry.isFavorite) {
      const fav = document.createElement("span");
      fav.className = "recent-fav";
      fav.textContent = "★";
      item.appendChild(fav);
    }

    item.addEventListener("click", () => {
      inputText.value = entry.original;
      resultArea.style.display = "block";
      resultOriginal.textContent = entry.original;
      resultTranslated.textContent = entry.translated;
      resultTranslated.style.color = "";
      lastTranslation = {
        sourceText: entry.original,
        translatedText: entry.translated,
        sourceLang: entry.sourceLang,
        targetLang: entry.targetLang,
        isError: false,
      };
    });

    recentHistory.appendChild(item);
  });
}

function truncate(str, len) {
  return str.length > len ? str.slice(0, len - 1) + "…" : str;
}

// ─── Перевод страницы ─────────────────────────────────────────────

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function checkPageTranslateState() {
  try {
    const tab = await getActiveTab();
    if (!tab) return;
    const resp = await chrome.tabs.sendMessage(tab.id, { action: "getPageTranslateState" });
    updatePageTranslateBtn(resp?.pageTranslated ?? false);
  } catch {
    // Content script not available on this page (chrome://, etc.)
    btnTranslatePage.disabled = true;
    btnTranslatePage.textContent = "🌐 Перевести страницу";
  }
}

function updatePageTranslateBtn(translated) {
  btnTranslatePage.disabled = false;
  if (translated) {
    btnTranslatePage.textContent = "↩ Показать оригинал";
    btnTranslatePage.classList.add("translated");
  } else {
    btnTranslatePage.textContent = "🌐 Перевести страницу";
    btnTranslatePage.classList.remove("translated");
  }
}

btnTranslatePage.addEventListener("click", async () => {
  const tab = await getActiveTab();
  if (!tab) return;

  const isTranslated = btnTranslatePage.classList.contains("translated");
  btnTranslatePage.disabled = true;
  btnTranslatePage.textContent = isTranslated ? "↩ Восстанавливаем…" : "🌐 Переводим…";

  try {
    if (isTranslated) {
      await chrome.tabs.sendMessage(tab.id, { action: "restorePage" });
      updatePageTranslateBtn(false);
    } else {
      await chrome.tabs.sendMessage(tab.id, {
        action: "translatePage",
        targetLang: currentSettings.targetLang || "RU",
      });
      updatePageTranslateBtn(true);
    }
  } catch {
    btnTranslatePage.disabled = false;
    btnTranslatePage.textContent = "🌐 Перевести страницу";
  }
});

// ─── Dashboard ──────────────────────────────────────────────────

btnDashboard.addEventListener("click", () => {
  chrome.tabs.create({ url: chrome.runtime.getURL("pages/dashboard.html") });
  window.close();
});

// ─── Settings ───────────────────────────────────────────────────

btnSettings.addEventListener("click", () => {
  settingsPanel.style.display =
    settingsPanel.style.display === "none" ? "flex" : "none";
});

btnSettingsClose.addEventListener("click", () => {
  settingsPanel.style.display = "none";
});

btnSaveSettings.addEventListener("click", async () => {
  const patch = {
    deeplApiKey: settingApiKey.value.trim(),
    targetLang: settingLang.value,
    theme: settingTheme.value,
    ttsEnabled: settingTts.checked,
    popupCloseTimeout: parseInt(settingTimeout.value, 10) || 0,
    voiceoverVoice: settingVoiceoverVoice.value || "",
    voiceoverVolume: settingVoiceoverVol.value / 100,
    voiceoverOriginalVolume: settingVoiceoverOrigVol.value / 100,
    azureSpeechKey: settingAzureKey.value.trim(),
    azureSpeechRegion: settingAzureRegion.value.trim(),
    azureTranslatorKey: settingAzureTranslatorKey.value.trim(),
    azureTranslatorRegion: settingAzureTranslatorRegion.value.trim(),
  };
  currentSettings = await chrome.runtime.sendMessage({
    action: "updateSettings",
    patch,
  });
  applyTheme(currentSettings.theme);
  settingsPanel.style.display = "none";

  // Визуальный фидбек
  btnSaveSettings.textContent = "✓ Сохранено";
  setTimeout(() => (btnSaveSettings.textContent = "Сохранить"), 1500);
});

// ─── Voiceover voices ───────────────────────────────────────────

async function loadVoiceoverVoices() {
  try {
    const data = await chrome.runtime.sendMessage({ action: "getEdgeVoices" });
    const voices = data.voices || {};

    settingVoiceoverVoice.innerHTML = '<option value="">Авто (по языку)</option>';
    const groups = {};

    for (const [name, info] of Object.entries(voices)) {
      const lang = info.lang.split("-")[0].toUpperCase();
      if (!groups[lang]) groups[lang] = [];
      groups[lang].push({ name, ...info });
    }

    for (const [lang, voiceArr] of Object.entries(groups)) {
      const group = document.createElement("optgroup");
      group.label = lang;
      for (const v of voiceArr) {
        const opt = document.createElement("option");
        opt.value = v.name;
        opt.textContent = v.label;
        group.appendChild(opt);
      }
      settingVoiceoverVoice.appendChild(group);
    }

    if (currentSettings.voiceoverVoice) {
      settingVoiceoverVoice.value = currentSettings.voiceoverVoice;
    }
  } catch { /* ignore */ }
}

// ─── Start ──────────────────────────────────────────────────────

init();
