/**
 * LingvoOS — Background Service Worker
 *
 * Ответственность:
 * 1. DeepL API — перевод текста (обходит CORS через fetch из SW)
 * 2. IPA API — транскрипция через Datamuse
 * 3. Контекстное меню — «Перевести в LingvoOS»
 * 4. Обмен сообщениями с content script и popup
 * 5. CRUD для хранилища через storage.js
 */

importScripts("lib/storage.js");

// ─── LRU-кэш перевода в памяти ────────────────────────────────────

const CACHE_MAX = 200;
const translationCache = new Map();

function cacheGet(key) {
  if (!translationCache.has(key)) return null;
  const val = translationCache.get(key);
  // Move to end (most recently used)
  translationCache.delete(key);
  translationCache.set(key, val);
  return val;
}

function cacheSet(key, val) {
  if (translationCache.size >= CACHE_MAX) {
    // Удаляем самый старый (первый ключ)
    const oldest = translationCache.keys().next().value;
    translationCache.delete(oldest);
  }
  translationCache.set(key, val);
}

// ─── DeepL API ─────────────────────────────────────────────────────

async function translateText(text, targetLang, sourceLang = null) {
  const cacheKey = `${text}|${targetLang}|${sourceLang || "auto"}`;
  const cached = cacheGet(cacheKey);
  if (cached) return cached;

  const settings = await getSettings();
  const apiKey = settings.deeplApiKey;

  if (!apiKey) {
    return {
      sourceText: text,
      translatedText: "[нет API ключа DeepL — добавьте ключ в настройках расширения]",
      sourceLang: sourceLang || "?",
      targetLang,
      isError: true,
    };
  }

  // Определяем endpoint (бесплатный vs pro)
  const isFree = apiKey.endsWith(":fx");
  const baseUrl = isFree
    ? "https://api-free.deepl.com/v2/translate"
    : "https://api.deepl.com/v2/translate";

  const body = new URLSearchParams({
    text,
    target_lang: targetLang,
  });
  if (sourceLang) body.append("source_lang", sourceLang);

  try {
    const response = await fetch(baseUrl, {
      method: "POST",
      headers: {
        Authorization: `DeepL-Auth-Key ${apiKey}`,
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: body.toString(),
    });

    if (response.status === 403) {
      return {
        sourceText: text,
        translatedText: "[ошибка: ключ DeepL недействителен]",
        sourceLang: sourceLang || "?",
        targetLang,
        isError: true,
      };
    }

    if (response.status === 456) {
      return {
        sourceText: text,
        translatedText: "[ошибка: лимит DeepL исчерпан на этот месяц]",
        sourceLang: sourceLang || "?",
        targetLang,
        isError: true,
      };
    }

    if (!response.ok) {
      const errText = await response.text();
      return {
        sourceText: text,
        translatedText: `[ошибка DeepL: ${response.status}]`,
        sourceLang: sourceLang || "?",
        targetLang,
        isError: true,
      };
    }

    const data = await response.json();
    const translation = data.translations[0];

    const result = {
      sourceText: text,
      translatedText: translation.text,
      sourceLang: translation.detected_source_language || sourceLang || "?",
      targetLang,
      isError: false,
    };

    cacheSet(cacheKey, result);
    return result;

  } catch (err) {
    if (err.message && (err.message.includes("fetch") || err.message.includes("network"))) {
      return {
        sourceText: text,
        translatedText: "[нет интернета — проверьте подключение]",
        sourceLang: sourceLang || "?",
        targetLang,
        isError: true,
      };
    }
    return {
      sourceText: text,
      translatedText: `[непредвиденная ошибка: ${err.message}]`,
      sourceLang: sourceLang || "?",
      targetLang,
      isError: true,
    };
  }
}

// ─── IPA через Datamuse API ────────────────────────────────────────

const ipaCache = new Map();

async function getIPA(text) {
  if (!text || text.trim().length === 0) return "";
  if (text.length > 200) return "";

  // Работаем пословно для коротких фраз
  const words = text.trim().toLowerCase().split(/\s+/);
  if (words.length > 10) return "";

  const ipaParts = [];
  for (const word of words) {
    // Убираем пунктуацию
    const clean = word.replace(/[^a-zA-Z'-]/g, "");
    if (!clean) continue;

    if (ipaCache.has(clean)) {
      const cached = ipaCache.get(clean);
      if (cached) ipaParts.push(cached);
      continue;
    }

    try {
      const resp = await fetch(
        `https://api.datamuse.com/words?sp=${encodeURIComponent(clean)}&md=r&max=1`
      );
      const data = await resp.json();
      if (data.length > 0 && data[0].tags) {
        // Datamuse возвращает произношение в теге "pron:..."
        const pronTag = data[0].tags.find((t) => t.startsWith("pron:"));
        if (pronTag) {
          const pron = pronTag.slice(5); // убираем "pron:"
          ipaCache.set(clean, pron);
          ipaParts.push(pron);
          continue;
        }
      }
      ipaCache.set(clean, null);
    } catch {
      ipaCache.set(clean, null);
    }
  }

  if (ipaParts.length === 0) return "";
  return `/${ipaParts.join(" ")}/`;
}

// ─── Контекстное меню ──────────────────────────────────────────────

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "lingvoos-translate",
    title: "Перевести в LingvoOS",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "lingvoos-translate" && info.selectionText) {
    // Отправляем сообщение content script'у для показа popup
    try {
      await chrome.tabs.sendMessage(tab.id, {
        action: "translateSelection",
        text: info.selectionText,
      });
    } catch {
      // Content script не загружен — игнорируем
    }
  }
});

// ─── Обработка сообщений ───────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  handleMessage(msg, sender)
    .then(sendResponse)
    .catch((err) => sendResponse({ error: err.message }));
  return true; // async response
});

async function handleMessage(msg) {
  switch (msg.action) {
    // ── Батч-перевод страницы (массив строк за один запрос) ──
    case "translateBatch": {
      const settings = await getSettings();
      const targetLang = msg.targetLang || settings.targetLang;
      const apiKey = settings.deeplApiKey;

      if (!apiKey) return { translations: msg.texts };

      const isFree = apiKey.endsWith(":fx");
      const baseUrl = isFree
        ? "https://api-free.deepl.com/v2/translate"
        : "https://api.deepl.com/v2/translate";

      const body = new URLSearchParams({ target_lang: targetLang });
      for (const t of msg.texts) body.append("text", t);

      try {
        const resp = await fetch(baseUrl, {
          method: "POST",
          headers: {
            Authorization: `DeepL-Auth-Key ${apiKey}`,
            "Content-Type": "application/x-www-form-urlencoded",
          },
          body: body.toString(),
        });
        if (!resp.ok) return { translations: msg.texts };
        const data = await resp.json();
        return { translations: data.translations.map((t) => t.text) };
      } catch {
        return { translations: msg.texts };
      }
    }

    // ── Перевод ──
    case "translate": {
      const settings = await getSettings();
      const targetLang = msg.targetLang || settings.targetLang;
      const result = await translateText(msg.text, targetLang);

      // IPA — параллельно не ждём, шлём отдельно
      let ipa = "";
      try {
        ipa = await getIPA(msg.text);
      } catch { /* ignore */ }

      // Сохраняем в историю и статистику
      if (!result.isError) {
        await addToHistory({
          original: result.sourceText,
          translated: result.translatedText,
          sourceLang: result.sourceLang,
          targetLang: result.targetLang,
        });
        await addStat(result.sourceText, result.targetLang);
      }

      return { ...result, ipa };
    }

    // ── Настройки ──
    case "getSettings":
      return await getSettings();

    case "saveSettings":
      return await saveSettings(msg.settings);

    case "updateSettings":
      return await updateSettings(msg.patch);

    // ── История ──
    case "getHistory":
      return { entries: await getHistory() };

    case "toggleFavorite":
      return { entries: await toggleFavorite(msg.index) };

    case "removeFromHistory":
      return { entries: await removeFromHistory(msg.indices) };

    case "clearHistory":
      await clearHistory();
      return { ok: true };

    // ── Словарь ──
    case "getDictionary":
      return { entries: await getDictionary() };

    case "addToDict":
      return { entries: await addToDict(msg.entry) };

    case "removeFromDict":
      return { entries: await removeFromDict(msg.word, msg.targetLang) };

    case "dictContains":
      return { contains: await dictContains(msg.word, msg.targetLang) };

    // ── Прогресс ──
    case "progressCorrect":
      return { level: await progressCorrect(msg.word, msg.targetLang) };

    case "progressWrong":
      return { level: await progressWrong(msg.word, msg.targetLang) };

    case "getProgressLevel":
      return { level: await getProgressLevel(msg.word, msg.targetLang) };

    case "getDictProgress":
      return await getDictProgress();

    // ── Статистика ──
    case "getStats":
      return await getStats();

    case "getTopLangs":
      return { topLangs: await getTopLangs(msg.limit) };

    default:
      return { error: `Unknown action: ${msg.action}` };
  }
}
