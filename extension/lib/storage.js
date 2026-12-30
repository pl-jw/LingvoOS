/**
 * LingvoOS — Storage Layer
 *
 * Обёртка над chrome.storage для всех моделей данных.
 * Аналоги десктоп-модулей: history.py, dictionary.py, dict_progress.py,
 * stats.py, app_settings.py.
 *
 * chrome.storage.sync  — настройки (синхронизируются между устройствами)
 * chrome.storage.local — данные (история, словарь, прогресс, статистика)
 *                        и API-ключи: sync отправляет содержимое на серверы
 *                        Google и на все устройства профиля — секретам там не место
 */

// ─── Настройки по умолчанию ─────────────────────────────────────────

const DEFAULT_SETTINGS = {
  deeplApiKey: "",
  targetLang: "RU",
  theme: "dark",               // "dark" | "light" | "auto"
  ttsEnabled: true,
  autoPopup: false,             // true = popup сразу при выделении
  selectionMinLen: 2,
  popupCloseTimeout: 0,        // 0 = не закрывать автоматически
  // ── Закадровый перевод ──
  voiceoverVoice: "",          // "" = авто (по языку перевода), или конкретный голос
  voiceoverVolume: 0.85,       // громкость перевода (0–1)
  voiceoverOriginalVolume: 0.15, // громкость оригинала при озвучке (0–1)
  voiceoverSpeed: 0,           // коррекция скорости TTS (−50..+100 %)
  voiceoverOrigScale: 1,       // масштаб шрифта субтитра-оригинала (0.6–4)
  voiceoverTransScale: 1,      // масштаб шрифта субтитра-перевода (0.6–4)
  voiceoverSubtitlesEnabled: true, // показывать субтитры поверх видео
  voiceoverShowOriginal: false, // строка оригинала над переводом (иначе только русский)
  voiceoverSubPos: null,       // место окна субтитров {x, y, fromTop} в долях видео; null — по центру внизу
  voiceoverPanelPos: null,     // место меню, так же; null — в правом нижнем углу видео
  voiceoverPanelCollapsed: false, // меню свёрнуто в кнопку «☰ Меню»
  // Режим «только субтитры»: распознаём речь и показываем субтитры, но НЕ озвучиваем
  // и НЕ приглушаем оригинал — смотришь видео как есть и читаешь перевод.
  voiceoverSubtitlesOnly: false,
  // Живые субтитры (звук видео → Google, только текст) и на обычной записи, не только
  // на прямой трансляции — чтобы проверить их, не дожидаясь трансляции.
  liveSubtitlesAnyVideo: false,
  // Живые субтитры: речь не на иврите (английский ведущих) не показывать
  liveOnlyHebrew: true,
  // Платный fallback TTS — Azure AI Speech (тот же каталог голосов, что и Edge TTS,
  // но по официальному API с ключом). Используется, если Edge TTS недоступен.
  azureSpeechKey: "",
  azureSpeechRegion: "",       // напр. "westeurope"
  // Запасной переводчик — Google Gemini (бесплатный ключ без карты, лучший для
  // иврита, понимает глоссарий). Порядок: DeepL → Gemini → Azure. Ключ: https://aistudio.google.com/apikey
  geminiApiKey: "",
  geminiGlossary: "",          // необязательный глоссарий, напр. «יהוה — Иегова» (по строке на правило)
  // Платный fallback перевода — Azure Translator (2М симв./мес бесплатно).
  // Используется, если у DeepL закончилась квота или ключ не задан.
  azureTranslatorKey: "",
  azureTranslatorRegion: "",   // нужен только для региональных ресурсов
};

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

const THEMES = [
  { id: "dark",  label: "Тёмная" },
  { id: "light", label: "Светлая" },
  { id: "auto",  label: "Авто (как в системе)" },
];

// ─── Settings: обычные — sync, API-ключи — local ────────────────────

const SECRET_KEYS = ["deeplApiKey", "geminiApiKey", "azureSpeechKey", "azureTranslatorKey"];

function splitSecrets(settings) {
  const secrets = {};
  const rest = { ...settings };
  for (const k of SECRET_KEYS) {
    secrets[k] = rest[k] || "";
    delete rest[k];
  }
  return { secrets, rest };
}

async function getSettings() {
  const [syncData, localData] = await Promise.all([
    chrome.storage.sync.get("settings"),
    chrome.storage.local.get("secrets"),
  ]);
  const { secrets: leaked, rest: synced } = splitSecrets(syncData.settings || {});
  const secrets = { ...(localData.secrets || {}) };

  // Миграция со старых версий, где ключи лежали в sync: переносим в local и
  // стираем из sync — иначе они продолжат уходить в аккаунт Google.
  const toMigrate = SECRET_KEYS.filter((k) => leaked[k]);
  if (toMigrate.length > 0) {
    for (const k of toMigrate) secrets[k] = leaked[k];
    await Promise.all([
      chrome.storage.local.set({ secrets }),
      chrome.storage.sync.set({ settings: synced }),
    ]);
  }
  return { ...DEFAULT_SETTINGS, ...synced, ...secrets };
}

async function saveSettings(settings) {
  const { secrets, rest } = splitSecrets(settings);
  await Promise.all([
    chrome.storage.sync.set({ settings: rest }),
    chrome.storage.local.set({ secrets }),
  ]);
}

async function updateSettings(patch) {
  const current = await getSettings();
  const updated = { ...current, ...patch };
  await saveSettings(updated);
  return updated;
}

// ─── History (chrome.storage.local, max 100) ────────────────────────

const HISTORY_MAX = 100;

async function getHistory() {
  const data = await chrome.storage.local.get("history");
  return data.history || [];
}

async function addToHistory(entry) {
  const history = await getHistory();
  // entry: { original, translated, sourceLang, targetLang, isFavorite, timestamp }
  const newEntry = {
    original: entry.original,
    translated: entry.translated,
    sourceLang: entry.sourceLang || "?",
    targetLang: entry.targetLang || "RU",
    isFavorite: entry.isFavorite || false,
    timestamp: entry.timestamp || Date.now(),
  };
  history.unshift(newEntry);
  if (history.length > HISTORY_MAX) history.length = HISTORY_MAX;
  await chrome.storage.local.set({ history });
  return newEntry;
}

async function toggleFavorite(index) {
  const history = await getHistory();
  if (index >= 0 && index < history.length) {
    history[index].isFavorite = !history[index].isFavorite;
    await chrome.storage.local.set({ history });
  }
  return history;
}

async function removeFromHistory(indices) {
  let history = await getHistory();
  const toRemove = new Set(indices);
  history = history.filter((_, i) => !toRemove.has(i));
  await chrome.storage.local.set({ history });
  return history;
}

async function clearHistory() {
  await chrome.storage.local.set({ history: [] });
}

// ─── Dictionary (chrome.storage.local, max 500) ────────────────────

const DICT_MAX = 500;

async function getDictionary() {
  const data = await chrome.storage.local.get("dictionary");
  return data.dictionary || [];
}

async function addToDict(entry) {
  let dictionary = await getDictionary();
  // Дедупликация по (word.lower, targetLang)
  const key = `${entry.word.toLowerCase()}|${entry.targetLang}`;
  dictionary = dictionary.filter(
    (e) => `${e.word.toLowerCase()}|${e.targetLang}` !== key
  );
  dictionary.unshift({
    word: entry.word,
    translation: entry.translation,
    sourceLang: entry.sourceLang || "?",
    targetLang: entry.targetLang || "RU",
    addedAt: entry.addedAt || new Date().toISOString().slice(0, 19),
  });
  if (dictionary.length > DICT_MAX) dictionary.length = DICT_MAX;
  await chrome.storage.local.set({ dictionary });
  return dictionary;
}

async function removeFromDict(word, targetLang) {
  let dictionary = await getDictionary();
  const key = `${word.toLowerCase()}|${targetLang}`;
  dictionary = dictionary.filter(
    (e) => `${e.word.toLowerCase()}|${e.targetLang}` !== key
  );
  await chrome.storage.local.set({ dictionary });
  return dictionary;
}

async function dictContains(word, targetLang) {
  const dictionary = await getDictionary();
  const key = `${word.toLowerCase()}|${targetLang}`;
  return dictionary.some(
    (e) => `${e.word.toLowerCase()}|${e.targetLang}` === key
  );
}

// ─── Dictionary Progress (chrome.storage.local) ────────────────────

async function getDictProgress() {
  const data = await chrome.storage.local.get("dictProgress");
  return data.dictProgress || {};
}

async function progressCorrect(word, targetLang) {
  const progress = await getDictProgress();
  const key = `${word.toLowerCase()}|${targetLang}`;
  progress[key] = Math.min((progress[key] || 0) + 1, 5);
  await chrome.storage.local.set({ dictProgress: progress });
  return progress[key];
}

async function progressWrong(word, targetLang) {
  const progress = await getDictProgress();
  const key = `${word.toLowerCase()}|${targetLang}`;
  progress[key] = Math.max((progress[key] || 0) - 1, 0);
  await chrome.storage.local.set({ dictProgress: progress });
  return progress[key];
}

async function getProgressLevel(word, targetLang) {
  const progress = await getDictProgress();
  const key = `${word.toLowerCase()}|${targetLang}`;
  return progress[key] || 0;
}

// ─── Stats (chrome.storage.local) ──────────────────────────────────

async function getStats() {
  const data = await chrome.storage.local.get("stats");
  return data.stats || { totalWords: 0, langCounts: {}, sessionWords: 0 };
}

async function addStat(text, targetLang) {
  const stats = await getStats();
  stats.totalWords += 1;
  stats.sessionWords = (stats.sessionWords || 0) + 1;
  stats.langCounts[targetLang] = (stats.langCounts[targetLang] || 0) + 1;
  await chrome.storage.local.set({ stats });
  return stats;
}

async function getTopLangs(limit = 5) {
  const stats = await getStats();
  return Object.entries(stats.langCounts || {})
    .sort(([, a], [, b]) => b - a)
    .slice(0, limit);
}

// ─── Export ─────────────────────────────────────────────────────────

// Для Service Worker (importScripts не поддерживает ESM в MV3 service workers)
// Все функции доступны глобально после importScripts('lib/storage.js')
if (typeof globalThis !== "undefined") {
  Object.assign(globalThis, {
    DEFAULT_SETTINGS, LANGUAGES, THEMES,
    getSettings, saveSettings, updateSettings,
    getHistory, addToHistory, toggleFavorite, removeFromHistory, clearHistory,
    getDictionary, addToDict, removeFromDict, dictContains,
    getDictProgress, progressCorrect, progressWrong, getProgressLevel,
    getStats, addStat, getTopLangs,
    HISTORY_MAX, DICT_MAX,
  });
}
