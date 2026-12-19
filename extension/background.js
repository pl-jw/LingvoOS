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
importScripts("lib/tts-circuit-breaker.js");
importScripts("lib/chrome-tts-fallback.js");
importScripts("lib/edge-tts-client.js");

// Маркер версии: видно в консоли service worker, что загружен свежий код.
// Если после обновления расширения версия не сменилась — SW не перезапустился.
console.info(`[LingvoOS BG] background ${chrome.runtime.getManifest().version} запущен (перевод: DeepL → Gemini → Azure → бесплатный Google → локальный Argos; работает без ключей)`);

// ─── Circuit breaker для Edge TTS ──────────────────────────────────
// После неудачи синтеза на время cooldown перестаём обращаться к этому
// источнику (иначе каждая фраза ждёт полный WS-таймаут).

const EDGE_TTS_COOLDOWN_MS = 5 * 60 * 1000;
const LOCAL_TTS_COOLDOWN_MS = 60 * 1000;
const edgeTtsCircuitBreaker = new TtsCircuitBreaker({ cooldownMs: EDGE_TTS_COOLDOWN_MS });
const localTtsCircuitBreaker = new TtsCircuitBreaker({ cooldownMs: LOCAL_TTS_COOLDOWN_MS });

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

  // DeepL недоступен — фолбэк 1: Gemini (бесплатный, лучший для иврита)
  if (settings.geminiApiKey) {
    try {
      const translatedText = await geminiTranslate(
        text, targetLang, settings.geminiApiKey, settings.geminiGlossary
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
    } catch { /* Gemini недоступен — пробуем следующий провайдер */ }
  }

  // Фолбэк 2: платный Azure Translator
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

  // Фолбэк 3: бесплатный Google без ключа — работает всегда и везде, ничего
  // настраивать и запускать не нужно.
  try {
    const g = await googleFreeTranslate(text, targetLang, sourceLang);
    const result = {
      sourceText: text,
      translatedText: g.translatedText,
      sourceLang: g.sourceLang,
      targetLang,
      isError: false,
    };
    cacheSet(cacheKey, result);
    return result;
  } catch (err) {
    console.warn("[LingvoOS BG] Бесплатный Google недоступен:", err && err.message);
  }

  // Фолбэк 4: локальный переводчик (Argos) через сервер LingvoOS — без ключей и
  // лимитов. Работает, когда запущено десктоп-приложение (оно поднимает сервер).
  try {
    const resp = await fetch("http://127.0.0.1:8765/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texts: [text], target_lang: targetLang, source_lang: sourceLang || "" }),
    });
    if (resp.ok) {
      const translatedText = (await resp.json())?.translations?.[0];
      if (translatedText) {
        const result = {
          sourceText: text,
          translatedText,
          sourceLang: sourceLang || "?",
          targetLang,
          isError: false,
        };
        cacheSet(cacheKey, result);
        return result;
      }
    }
  } catch { /* сервер не запущен — покажем ошибку ниже */ }

  return {
    sourceText: text,
    translatedText: DEEPL_ERROR_MESSAGES[deepl.reason] || `[ошибка перевода: ${deepl.message || deepl.reason}]`,
    sourceLang: sourceLang || "?",
    targetLang,
    isError: true,
  };
}

// ─── Бесплатный перевод без ключа и без сервера ────────────────────
// Публичный эндпоинт Google Translate: ничего настраивать не нужно, работает
// на любом сайте. Держим его в цепочке ПЕРЕД локальным сервером, чтобы перевод
// был доступен, даже когда десктоп-приложение не запущено.

async function googleFreeTranslate(text, targetLang, sourceLang) {
  if (!text || text.length > 4000) throw new Error("Google free: текст слишком длинный");

  const tl = (targetLang || "RU").split("-")[0].toLowerCase();
  const sl = sourceLang ? sourceLang.split("-")[0].toLowerCase() : "auto";
  const url =
    "https://translate.googleapis.com/translate_a/single?client=gtx" +
    `&sl=${encodeURIComponent(sl)}&tl=${encodeURIComponent(tl)}&dt=t&q=${encodeURIComponent(text)}`;

  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`Google free: HTTP ${resp.status}`);
  const data = await resp.json();
  const translated = (data?.[0] || []).map((part) => part?.[0] || "").join("");
  if (!translated.trim()) throw new Error("Google free: пустой ответ");
  return { translatedText: translated, sourceLang: data?.[2] || sourceLang || "?" };
}

// Пакетный перевод страницы бесплатным Google: шлём по одному тексту, но не
// больше 5 одновременно — так и быстро, и не выглядит как флуд.
async function googleFreeTranslateBatch(texts, targetLang) {
  const out = new Array(texts.length);
  const LIMIT = 5;
  let next = 0;

  async function worker() {
    while (next < texts.length) {
      const i = next++;
      const src = texts[i];
      if (!src || !src.trim()) { out[i] = src; continue; }
      try {
        out[i] = (await googleFreeTranslate(src, targetLang, null)).translatedText;
      } catch {
        out[i] = src;   // не смогли — оставляем оригинал, страница не ломается
      }
    }
  }

  await Promise.all(Array.from({ length: Math.min(LIMIT, texts.length) }, worker));
  return out;
}

// ─── Gemini — бесплатный запасной переводчик (лучший для иврита) ────
// Порядок: DeepL → Gemini → Azure. Бесплатный ключ без карты (Google AI Studio).
// Как LLM понимает глоссарий (напр. «יהוה — Иегова»), заданный в настройках.

function toGeminiLangName(deeplCode) {
  const map = {
    RU: "Russian", EN: "English", "EN-GB": "English", "EN-US": "English",
    DE: "German", FR: "French", ES: "Spanish", IT: "Italian", HE: "Hebrew",
    UK: "Ukrainian", PL: "Polish", ZH: "Chinese", JA: "Japanese", KO: "Korean",
    TR: "Turkish", NL: "Dutch", PT: "Portuguese", "PT-PT": "Portuguese",
    "PT-BR": "Portuguese", CS: "Czech", SV: "Swedish", AR: "Arabic",
  };
  return map[(deeplCode || "").toUpperCase()] || deeplCode || "Russian";
}

async function geminiTranslate(text, targetLang, apiKey, glossaryText) {
  if (!apiKey) throw new Error("Gemini: не настроен ключ");
  const target = toGeminiLangName(targetLang);
  const glossary =
    glossaryText && glossaryText.trim()
      ? `\nAlways translate these terms exactly as specified:\n${glossaryText.trim()}`
      : "";
  const prompt =
    `You are a professional translator. Translate the text below into ${target}. ` +
    `Return ONLY the translation, with no quotes, notes or explanations.${glossary}\n\nText:\n${text}`;

  // Бесплатный тариф считает суточную квоту ОТДЕЛЬНО для каждой модели, и у «больших»
  // flash она крошечная (десятки запросов в сутки). Поэтому идём от lite-моделей и при
  // 429 (квота модели кончилась) переходим к следующей.
  const models = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
  ];

  let lastStatus = 0;
  for (const model of models) {
    const resp = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`,
      {
        method: "POST",
        // Ключ — только в заголовке: адрес запроса попадает в журналы и тексты ошибок
        headers: { "Content-Type": "application/json", "x-goog-api-key": apiKey },
        body: JSON.stringify({
          contents: [{ parts: [{ text: prompt }] }],
          generationConfig: { temperature: 0.2 },
        }),
      }
    );

    if (resp.ok) {
      const data = await resp.json();
      const out = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim();
      if (out) return out;
      throw new Error("Gemini: пустой ответ");
    }
    lastStatus = resp.status;
    if (resp.status !== 429) break;   // не квота — другой моделью не поможешь
  }
  throw new Error(`Gemini: HTTP ${lastStatus}`);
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

// Живые субтитры: POST на сервер LingvoOS. Ошибки не бросаем, а возвращаем словами:
// 404 — сессия истекла (расширение откроет новую), остальное — показать зрителю.
async function liveServer(path, body) {
  let resp;
  try {
    resp = await fetch(`http://127.0.0.1:8765/live/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { error: "сервер LingvoOS не запущен. Откройте программу LingvoOS на компьютере" };
  }
  if (resp.status === 404) return { expired: true };
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) return { error: data.error || "сервер LingvoOS вернул ошибку" };
  return data;
}

async function handleMessage(msg) {
  switch (msg.action) {
    // ── Закадровый перевод видео без субтитров: локальный сервер LingvoOS ──
    case "dubbingServerStart": {
      let resp;
      try {
        resp = await fetch("http://127.0.0.1:8765/voiceover", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: msg.url,
            lang: msg.lang || "auto",
            media_urls: msg.mediaUrls || [],
            position: Number(msg.position) || 0,
          }),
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

    // ── Живые субтитры прямой трансляции: звук видео → сервер LingvoOS → текст ──
    case "liveStart":
      return await liveServer("start", { only_lang: msg.onlyLang || null });
    case "liveAudio":
      return await liveServer("audio", { session: msg.session, rate: msg.rate, pcm: msg.pcm });
    case "liveStop":
      return await liveServer("stop", { session: msg.session });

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

      // Бесплатный Google — без ключей и настройки, работает на любом сайте
      try {
        const translations = await googleFreeTranslateBatch(msg.texts, targetLang);
        if (translations.some((t, i) => t !== msg.texts[i])) return { translations };
      } catch (err) {
        console.warn("[LingvoOS BG] Пакетный Google недоступен:", err && err.message);
      }

      // Локальный переводчик (Argos) через сервер LingvoOS — если приложение запущено
      try {
        const resp = await fetch("http://127.0.0.1:8765/translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ texts: msg.texts, target_lang: targetLang }),
        });
        if (resp.ok) {
          const translations = (await resp.json())?.translations;
          if (translations?.length) return { translations };
        }
      } catch { /* сервер не запущен */ }

      throw new Error("Не удалось перевести страницу: проверьте интернет или запустите приложение LingvoOS");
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
      const voice = msg.voice || "ru-RU-SvetlanaNeural";
      const rate = msg.rate ?? 0;
      const volume = msg.volume ?? 100;

      // 1) Локальный сервер LingvoOS — Python edge-tts. Первым: браузерный
      // Edge TTS Microsoft отклоняет с 403 (из браузера нельзя задать нужные
      // заголовки рукопожатия), и попытка через него только задерживала
      // первую фразу. Python-клиент эти заголовки задаёт и проходит.
      if (localTtsCircuitBreaker.canTry()) {
        try {
          const resp = await fetch("http://127.0.0.1:8765/tts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, voice, rate }),
          });
          if (resp.ok) {
            const buf = await resp.arrayBuffer();
            localTtsCircuitBreaker.recordSuccess();
            return { audio: arrayBufferToBase64(buf), ok: true, engine: "server" };
          }
          // 429 — сервер исправен, просто очередь к синтезатору не подошла.
          // Предохранитель — только на настоящий сбой: иначе минуту все
          // реплики звучали бы голосом Chrome.
          if (resp.status === 429) {
            console.warn("[LingvoOS BG] Локальный TTS занят — эту фразу озвучит запасной голос");
          } else {
            localTtsCircuitBreaker.recordFailure();
            console.warn(`[LingvoOS BG] Локальный TTS ответил ${resp.status}; включён cooldown`);
          }
        } catch (err) {
          localTtsCircuitBreaker.recordFailure();
          console.warn("[LingvoOS BG] Локальный TTS недоступен; включён cooldown:", err && err.message);
        }
      }

      // 1.5) Edge TTS из браузера — если локальный сервер не запущен. При
      // отказе сразу открываем circuit breaker, чтобы следующие фразы не ждали
      // WebSocket и могли заговорить локально.
      if (edgeTtsCircuitBreaker.canTry()) {
        try {
          const audioBuffer = await edgeTtsSynthesize(text, voice, { rate, volume });
          edgeTtsCircuitBreaker.recordSuccess();
          return { audio: arrayBufferToBase64(audioBuffer), ok: true, engine: "edge" };
        } catch (err) {
          edgeTtsCircuitBreaker.recordFailure();
          console.warn("[LingvoOS BG] Edge TTS недоступен; включён cooldown:", err && err.message);
        }
      }

      // 2) Для текущей реплики используем бесплатный системный голос Chrome.
      // Предзагрузка не должна ничего произносить: ей достаточно вернуть
      // controlled error, после которого она остановится до следующей сессии.
      if (msg.playNow && await speakWithChromeTts(chrome, {
        text,
        lang: msg.lang,
        rate,
        volume,
        onEvent: (event) => {
          if (event.type === "error") {
            console.error("[LingvoOS BG] Chrome TTS не запустился:", event.errorMessage || event);
          } else if (event.type === "start") {
            console.info("[LingvoOS BG] Chrome TTS начал воспроизведение");
          }
        },
      })) {
        return {
          ok: false,
          error: "Облачная озвучка недоступна — используется голос Chrome",
          fallback: "chrome-tts",
        };
      }

      // 3) Azure AI Speech (платно) — тот же каталог голосов, если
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

      return {
        ok: false,
        error: "Облачная озвучка недоступна — используется голос браузера",
        fallback: "browser",
      };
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
