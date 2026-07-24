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
importScripts("lib/edge-tts-client.js");

// ─── Circuit breaker для Edge TTS ──────────────────────────────────
// После нескольких подряд неудач за время жизни service worker'а
// перестаём пытаться (иначе каждая фраза ждёт полный WS-таймаут).

const EDGE_TTS_FAIL_THRESHOLD = 2;
let edgeTtsFailCount = 0;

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

// Пробует перевести через DeepL. Возвращает { ok: true, translatedText, sourceLang }
// либо { ok: false, reason } — без бросания исключений, чтобы вызывающий код
// мог решить, пробовать ли fallback-провайдера.
async function tryDeepL(text, targetLang, sourceLang, apiKey) {
  if (!apiKey) return { ok: false, reason: "no-key" };

  const isFree = apiKey.endsWith(":fx");
  const baseUrl = isFree
    ? "https://api-free.deepl.com/v2/translate"
    : "https://api.deepl.com/v2/translate";

  const body = new URLSearchParams({ text, target_lang: targetLang });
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

    if (response.status === 403) return { ok: false, reason: "invalid-key" };
    if (response.status === 456) return { ok: false, reason: "quota-exceeded" };
    if (!response.ok) return { ok: false, reason: `http-${response.status}` };

    const data = await response.json();
    const translation = data.translations[0];
    return {
      ok: true,
      translatedText: translation.text,
      sourceLang: translation.detected_source_language || sourceLang || "?",
    };
  } catch (err) {
    const isNetwork = err.message && (err.message.includes("fetch") || err.message.includes("network"));
    return { ok: false, reason: isNetwork ? "network" : "unknown", message: err.message };
  }
}

const DEEPL_ERROR_MESSAGES = {
  "no-key": "[нет API ключа DeepL — добавьте ключ в настройках расширения]",
  "invalid-key": "[ошибка: ключ DeepL недействителен]",
  "quota-exceeded": "[ошибка: лимит DeepL исчерпан на этот месяц]",
  network: "[нет интернета — проверьте подключение]",
};

async function translateText(text, targetLang, sourceLang = null) {
  const cacheKey = `${text}|${targetLang}|${sourceLang || "auto"}`;
  const cached = cacheGet(cacheKey);
  if (cached) return cached;

  const settings = await getSettings();
  const deepl = await tryDeepL(text, targetLang, sourceLang, settings.deeplApiKey);

  if (deepl.ok) {
    const result = {
      sourceText: text,
      translatedText: deepl.translatedText,
      sourceLang: deepl.sourceLang,
      targetLang,
      isError: false,
    };
    cacheSet(cacheKey, result);
    return result;
  }

  // DeepL недоступен — пробуем платный fallback Azure Translator
  if (settings.azureTranslatorKey) {
    try {
      const [translatedText] = await azureTranslateBatch(
        [text], targetLang, settings.azureTranslatorKey, settings.azureTranslatorRegion
      );
      const result = {
        sourceText: text,
        translatedText,
        sourceLang: sourceLang || "?",
        targetLang,
        isError: false,
      };
      cacheSet(cacheKey, result);
      return result;
    } catch { /* оба провайдера недоступны — сообщаем об исходной ошибке DeepL ниже */ }
  }

  return {
    sourceText: text,
    translatedText: DEEPL_ERROR_MESSAGES[deepl.reason] || `[ошибка перевода: ${deepl.message || deepl.reason}]`,
    sourceLang: sourceLang || "?",
    targetLang,
    isError: true,
  };
}

// ─── Azure Translator — платный fallback перевода ──────────────────
// Используется, когда у DeepL закончилась квота, ключ невалиден
// или ключ вовсе не задан. 2М символов бесплатно в месяц.

function toAzureLangCode(deeplCode) {
  const map = { RU: "ru", DE: "de", FR: "fr", ES: "es", EN: "en", "EN-GB": "en", "EN-US": "en", HE: "he" };
  return map[deeplCode] || deeplCode.split("-")[0].toLowerCase();
}

async function azureTranslateBatch(texts, targetLang, apiKey, region) {
  if (!apiKey) throw new Error("Azure Translator: не настроен ключ");
  if (!texts.length) return [];

  const headers = {
    "Ocp-Apim-Subscription-Key": apiKey,
    "Content-Type": "application/json",
  };
  if (region) headers["Ocp-Apim-Subscription-Region"] = region;

  const resp = await fetch(
    `https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&to=${toAzureLangCode(targetLang)}`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(texts.map((t) => ({ Text: t }))),
    }
  );

  if (!resp.ok) {
    throw new Error(`Azure Translator: HTTP ${resp.status}`);
  }

  const data = await resp.json();
  return data.map((item) => item.translations?.[0]?.text || "");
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
    // ── Закадровый перевод видео без субтитров: локальный сервер LingvoOS ──
    case "dubbingServerStart": {
      let resp;
      try {
        resp = await fetch("http://127.0.0.1:8765/voiceover", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: msg.url, lang: msg.lang || "auto" }),
        });
      } catch {
        throw new Error(
          "Сервер LingvoOS не запущен. Запустите на компьютере: python -m tools.dubbing serve"
        );
      }
      if (!resp.ok) throw new Error("Сервер LingvoOS вернул ошибку");
      return await resp.json();
    }

    case "dubbingServerPoll": {
      const resp = await fetch(`http://127.0.0.1:8765/voiceover/${msg.jobId}`);
      if (!resp.ok) throw new Error("Сервер LingvoOS не отвечает");
      return await resp.json();
    }

    // ── Батч-перевод страницы (массив строк за один запрос) ──
    case "translateBatch": {
      const settings = await getSettings();
      const targetLang = msg.targetLang || settings.targetLang;
      const apiKey = settings.deeplApiKey;

      if (apiKey) {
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
          if (resp.ok) {
            const data = await resp.json();
            return { translations: data.translations.map((t) => t.text) };
          }
        } catch { /* пробуем Azure Translator ниже */ }
      }

      // DeepL недоступен/квота исчерпана — пробуем платный fallback
      if (settings.azureTranslatorKey) {
        try {
          const translations = await azureTranslateBatch(
            msg.texts, targetLang, settings.azureTranslatorKey, settings.azureTranslatorRegion
          );
          return { translations };
        } catch { /* оба провайдера недоступны */ }
      }

      if (!apiKey && !settings.azureTranslatorKey) {
        throw new Error("Не настроен API ключ для перевода (DeepL или Azure) в настройках расширения");
      }
      throw new Error("Не удалось перевести текст. Проверьте валидность API ключей.");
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

    case "fetchIPA": {
      const word = (msg.text || "").trim();
      if (!word) return { ipa: "" };
      try {
        const resp = await fetch(`https://api.dictionaryapi.dev/api/v2/entries/en/${encodeURIComponent(word)}`);
        if (resp.ok) {
          const data = await resp.json();
          if (data && data[0] && data[0].phonetics) {
            for (const p of data[0].phonetics) {
              if (p.text) return { ipa: p.text };
            }
          }
        }
      } catch { /* skip */ }
      return { ipa: "" };
    }

    // ── Закадровый перевод (TTS + субтитры) ──
    case "synthesizeSpeech": {
      const text = msg.text;
      const voice = msg.voice || "ru-RU-DmitryNeural";
      const rate = msg.rate ?? 0;
      const volume = msg.volume ?? 100;

      // 1) Edge TTS (бесплатно) — пропускаем, если недавно уже отказал
      // несколько раз подряд (иначе каждая фраза ждёт 15с таймаут).
      if (edgeTtsFailCount < EDGE_TTS_FAIL_THRESHOLD) {
        try {
          const audioBuffer = await edgeTtsSynthesize(text, voice, { rate, volume });
          edgeTtsFailCount = 0;
          return { audio: arrayBufferToBase64(audioBuffer), ok: true, engine: "edge" };
        } catch {
          edgeTtsFailCount++;
        }
      }

      // 2) Azure AI Speech (платно) — тот же каталог голосов, если
      // пользователь настроил ключ в настройках.
      const ttsSettings = await getSettings();
      if (ttsSettings.azureSpeechKey && ttsSettings.azureSpeechRegion) {
        try {
          const audioBuffer = await azureTtsSynthesize(
            text, voice, ttsSettings.azureSpeechKey, ttsSettings.azureSpeechRegion, { rate, volume }
          );
          return { audio: arrayBufferToBase64(audioBuffer), ok: true, engine: "azure" };
        } catch (err) {
          return { ok: false, error: err.message };
        }
      }

      return { ok: false, error: "TTS недоступен (Edge TTS не отвечает, Azure не настроен)" };
    }

    case "translateForVoiceover": {
      // msg.cues: [{start, end, text}, ...]
      // Переводим все тексты батчем, возвращаем [{start, end, text, translated}, ...]
      const settings = await getSettings();
      const targetLang = msg.targetLang || settings.targetLang;
      const cues = msg.cues || [];
      if (!cues.length) return { cues: [] };

      const texts = cues.map((c) => c.text);
      const apiKey = settings.deeplApiKey;

      const isFree = apiKey && apiKey.endsWith(":fx");
      const baseUrl = isFree
        ? "https://api-free.deepl.com/v2/translate"
        : "https://api.deepl.com/v2/translate";

      if (!apiKey && !settings.azureTranslatorKey) {
        throw new Error("Не настроен API ключ для перевода (DeepL или Azure) в настройках расширения");
      }

      // Батчи ≤50 строк, ≤4000 символов
      const translatedTexts = [...texts]; // fallback = оригинал
      let idx = 0;
      while (idx < texts.length) {
        const batch = [];
        const batchIdxs = [];
        let batchLen = 0;
        while (idx < texts.length && batch.length < 50 && batchLen + texts[idx].length < 4000) {
          batch.push(texts[idx]);
          batchIdxs.push(idx);
          batchLen += texts[idx].length;
          idx++;
        }
        if (!batch.length) { idx++; continue; }

        let batchTranslated = null;

        // 1) DeepL
        if (apiKey) {
          try {
            const body = new URLSearchParams({ target_lang: targetLang });
            for (const t of batch) body.append("text", t);
            const resp = await fetch(baseUrl, {
              method: "POST",
              headers: {
                Authorization: `DeepL-Auth-Key ${apiKey}`,
                "Content-Type": "application/x-www-form-urlencoded",
              },
              body: body.toString(),
            });
            if (resp.ok) {
              const data = await resp.json();
              batchTranslated = data.translations.map((t) => t.text);
            }
          } catch { /* пробуем Azure Translator ниже */ }
        }

        // 2) Azure Translator — DeepL недоступен/квота исчерпана/ключ не задан
        if (!batchTranslated && settings.azureTranslatorKey) {
          try {
            batchTranslated = await azureTranslateBatch(
              batch, targetLang, settings.azureTranslatorKey, settings.azureTranslatorRegion
            );
          } catch { /* оставляем оригинал для этого батча */ }
        }

        if (batchTranslated) {
          batchIdxs.forEach((i, j) => {
            if (batchTranslated[j]) translatedTexts[i] = batchTranslated[j];
          });
        } else {
          throw new Error("Не удалось перевести субтитры. Проверьте валидность API ключей.");
        }
      }

      return {
        cues: cues.map((c, i) => ({
          start: c.start,
          end: c.end,
          text: c.text,
          translated: translatedTexts[i],
        })),
      };
    }

    case "getEdgeVoices":
      return { voices: EDGE_VOICES, defaults: DEFAULT_VOICE_FOR_LANG };

    default:
      return { error: `Unknown action: ${msg.action}` };
  }
}
