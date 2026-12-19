/**
 * LingvoOS — Edge TTS Client for Browser Extension
 *
 * Синтез речи через Microsoft Edge TTS (нейронные голоса).
 * Использует тот же WebSocket-протокол, что и edge-tts Python SDK.
 *
 * Работает из Service Worker: fetch + WebSocket к серверам Microsoft.
 * Бесплатно, без API-ключей.
 *
 * Протокол:
 * 1. GET /consumer/speech/synthesize/readaloud/edge/v1?...  — получаем WebSocket URL
 * 2. Отправляем SSML → получаем бинарные фреймы (MP3 chunks)
 * 3. Склеиваем в один ArrayBuffer
 */

// ─── Голоса ─────────────────────────────────────────────────────────

const EDGE_VOICES = {
  // Русский
  "ru-RU-DmitryNeural":   { lang: "ru-RU", gender: "Male",   label: "Дмитрий (муж.)" },
  "ru-RU-SvetlanaNeural": { lang: "ru-RU", gender: "Female", label: "Светлана (жен.)" },
  "ru-RU-DariyaNeural":   { lang: "ru-RU", gender: "Female", label: "Дария (жен.)" },

  // Английский (США)
  "en-US-GuyNeural":      { lang: "en-US", gender: "Male",   label: "Guy (муж., США)" },
  "en-US-JennyNeural":    { lang: "en-US", gender: "Female", label: "Jenny (жен., США)" },
  "en-US-AriaNeural":     { lang: "en-US", gender: "Female", label: "Aria (жен., США)" },
  "en-US-ChristopherNeural": { lang: "en-US", gender: "Male", label: "Christopher (муж., США)" },

  // Английский (Великобритания)
  "en-GB-RyanNeural":     { lang: "en-GB", gender: "Male",   label: "Ryan (муж., UK)" },
  "en-GB-SoniaNeural":    { lang: "en-GB", gender: "Female", label: "Sonia (жен., UK)" },
  "en-GB-ThomasNeural":   { lang: "en-GB", gender: "Male",   label: "Thomas (муж., UK)" },

  // Немецкий
  "de-DE-ConradNeural":   { lang: "de-DE", gender: "Male",   label: "Conrad (муж.)" },
  "de-DE-KatjaNeural":    { lang: "de-DE", gender: "Female", label: "Katja (жен.)" },
  "de-DE-KillianNeural":  { lang: "de-DE", gender: "Male",   label: "Killian (муж.)" },

  // Французский
  "fr-FR-HenriNeural":    { lang: "fr-FR", gender: "Male",   label: "Henri (муж.)" },
  "fr-FR-DeniseNeural":   { lang: "fr-FR", gender: "Female", label: "Denise (жен.)" },
  "fr-FR-AlainNeural":    { lang: "fr-FR", gender: "Male",   label: "Alain (муж.)" },

  // Испанский
  "es-ES-AlvaroNeural":   { lang: "es-ES", gender: "Male",   label: "Álvaro (муж.)" },
  "es-ES-ElviraNeural":   { lang: "es-ES", gender: "Female", label: "Elvira (жен.)" },
  "es-ES-JorgeNeural":    { lang: "es-ES", gender: "Male",   label: "Jorge (муж.)" },

  // Итальянский
  "it-IT-DiegoNeural":    { lang: "it-IT", gender: "Male",   label: "Diego (муж.)" },
  "it-IT-ElsaNeural":     { lang: "it-IT", gender: "Female", label: "Elsa (жен.)" },

  // Португальский
  "pt-BR-AntonioNeural":  { lang: "pt-BR", gender: "Male",   label: "Antonio (муж., Бразилия)" },
  "pt-BR-FranciscaNeural":{ lang: "pt-BR", gender: "Female", label: "Francisca (жен., Бразилия)" },
  "pt-PT-DuarteNeural":   { lang: "pt-PT", gender: "Male",   label: "Duarte (муж.)" },

  // Турецкий
  "tr-TR-AhmetNeural":    { lang: "tr-TR", gender: "Male",   label: "Ahmet (муж.)" },
  "tr-TR-EmelNeural":     { lang: "tr-TR", gender: "Female", label: "Emel (жен.)" },

  // Польский
  "pl-PL-MarekNeural":    { lang: "pl-PL", gender: "Male",   label: "Marek (муж.)" },
  "pl-PL-ZofiaNeural":    { lang: "pl-PL", gender: "Female", label: "Zofia (жен.)" },

  // Украинский
  "uk-UA-OstapNeural":    { lang: "uk-UA", gender: "Male",   label: "Остап (муж.)" },
  "uk-UA-PolinaNeural":   { lang: "uk-UA", gender: "Female", label: "Поліна (жен.)" },

  // Иврит
  "he-IL-AvriNeural":     { lang: "he-IL", gender: "Male",   label: "אברי (муж.)" },
  "he-IL-HilaNeural":     { lang: "he-IL", gender: "Female", label: "הילה (жен.)" },

  // Японский
  "ja-JP-KeitaNeural":    { lang: "ja-JP", gender: "Male",   label: "Keita (муж.)" },
  "ja-JP-NanamiNeural":   { lang: "ja-JP", gender: "Female", label: "Nanami (жен.)" },

  // Китайский
  "zh-CN-YunxiNeural":    { lang: "zh-CN", gender: "Male",   label: "Yunxi (муж.)" },
  "zh-CN-XiaoxiaoNeural": { lang: "zh-CN", gender: "Female", label: "Xiaoxiao (жен.)" },

  // Корейский
  "ko-KR-InJoonNeural":   { lang: "ko-KR", gender: "Male",   label: "InJoon (муж.)" },
  "ko-KR-SunHiNeural":    { lang: "ko-KR", gender: "Female", label: "SunHi (жен.)" },

  // Арабский
  "ar-SA-HamedNeural":    { lang: "ar-SA", gender: "Male",   label: "Hamed (муж.)" },
  "ar-SA-ZariyahNeural":  { lang: "ar-SA", gender: "Female", label: "Zariyah (жен.)" },

  // Хинди
  "hi-IN-MadhurNeural":   { lang: "hi-IN", gender: "Male",   label: "Madhur (муж.)" },
  "hi-IN-SwaraNeural":    { lang: "hi-IN", gender: "Female", label: "Swara (жен.)" },

  // Казахский
  "kk-KZ-DauletNeural":   { lang: "kk-KZ", gender: "Male",   label: "Daulet (муж.)" },
  "kk-KZ-AigulNeural":    { lang: "kk-KZ", gender: "Female", label: "Aigul (жен.)" },

  // Нидерландский
  "nl-NL-MaartenNeural":  { lang: "nl-NL", gender: "Male",   label: "Maarten (муж.)" },
  "nl-NL-FennaNeural":    { lang: "nl-NL", gender: "Female", label: "Fenna (жен.)" },

  // Шведский
  "sv-SE-MattiasNeural":  { lang: "sv-SE", gender: "Male",   label: "Mattias (муж.)" },
  "sv-SE-SofieNeural":    { lang: "sv-SE", gender: "Female", label: "Sofie (жен.)" },
};

// Голос по умолчанию для каждого языка (язык перевода → voice name)
const DEFAULT_VOICE_FOR_LANG = {
  RU:      "ru-RU-SvetlanaNeural",   // Дмитрий: Microsoft отвечает «No audio received»
  "EN-GB": "en-GB-RyanNeural",
  "EN-US": "en-US-GuyNeural",
  EN:      "en-US-GuyNeural",
  DE:      "de-DE-ConradNeural",
  FR:      "fr-FR-HenriNeural",
  ES:      "es-ES-AlvaroNeural",
  IT:      "it-IT-DiegoNeural",
  PT:      "pt-BR-AntonioNeural",
  TR:      "tr-TR-AhmetNeural",
  PL:      "pl-PL-MarekNeural",
  UK:      "uk-UA-OstapNeural",
  HE:      "he-IL-AvriNeural",
  JA:      "ja-JP-KeitaNeural",
  ZH:      "zh-CN-YunxiNeural",
  KO:      "ko-KR-InJoonNeural",
  AR:      "ar-SA-HamedNeural",
  HI:      "hi-IN-MadhurNeural",
  KK:      "kk-KZ-DauletNeural",
  NL:      "nl-NL-MaartenNeural",
  SV:      "sv-SE-MattiasNeural",
};

// ─── Утилиты ────────────────────────────────────────────────────────

function generateRequestId() {
  return crypto.randomUUID().replace(/-/g, "");
}

function escapeXml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function buildSSML(text, voice, rate = 0, pitch = 0, volume = 100) {
  // rate: -50..+100 (%), pitch: -50..+50 (Hz), volume: 0..100
  const rateStr = `${rate >= 0 ? "+" : ""}${rate}%`;
  const pitchStr = `${pitch >= 0 ? "+" : ""}${pitch}Hz`;
  const volStr = `${volume}%`;

  return `<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='${EDGE_VOICES[voice]?.lang || "en-US"}'>` +
    `<voice name='${voice}'>` +
    `<prosody rate='${rateStr}' pitch='${pitchStr}' volume='${volStr}'>` +
    escapeXml(text) +
    `</prosody></voice></speak>`;
}

// ─── LRU кэш ────────────────────────────────────────────────────────

const TTS_CACHE_MAX = 60;
const ttsCache = new Map();

function ttsCacheGet(key) {
  if (!ttsCache.has(key)) return null;
  const val = ttsCache.get(key);
  ttsCache.delete(key);
  ttsCache.set(key, val);
  return val;
}

function ttsCacheSet(key, val) {
  if (ttsCache.size >= TTS_CACHE_MAX) {
    const oldest = ttsCache.keys().next().value;
    ttsCache.delete(oldest);
  }
  ttsCache.set(key, val);
}

// ─── Edge TTS WebSocket синтез ──────────────────────────────────────

const EDGE_TTS_TRUSTED_TOKEN = "6A5AA1D4EAFF4E9FB37E23D68491D6F4";
const EDGE_TTS_GEC_VERSION = "1-131.0.2903.112";
const EDGE_TTS_TEXT_MAX = 900;

/**
 * Токен Sec-MS-GEC — обязателен с 2024 г., иначе Edge TTS молча рвёт соединение.
 * SHA-256 от строки: (метка времени, округлённая до 5 минут, в 100-нс тиках
 * Windows) + доверенный токен. Повторяет алгоритм edge-tts (drm.py). Важно
 * считать в double (как Python float), а не в BigInt — иначе хеш не совпадёт.
 */
async function generateSecMsGec() {
  const WIN_EPOCH = 11644473600; // секунды между 1601-01-01 и 1970-01-01
  const S_TO_NS = 1e9;
  let ticks = Date.now() / 1000; // unix-время, секунды
  ticks += WIN_EPOCH;
  ticks -= ticks % 300;          // округляем вниз до 5 минут
  ticks *= S_TO_NS / 100;        // в интервалы по 100 нс (Windows file time)
  const strToHash = `${ticks.toFixed(0)}${EDGE_TTS_TRUSTED_TOKEN}`;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(strToHash));
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .toUpperCase();
}

async function buildEdgeWsUrl(connId) {
  const gec = await generateSecMsGec();
  return (
    "wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1" +
    `?TrustedClientToken=${EDGE_TTS_TRUSTED_TOKEN}` +
    `&Sec-MS-GEC=${gec}` +
    `&Sec-MS-GEC-Version=${EDGE_TTS_GEC_VERSION}` +
    `&ConnectionId=${connId}`
  );
}

/**
 * Синтезирует речь через Edge TTS WebSocket.
 *
 * @param {string} text — текст для озвучки
 * @param {string} voice — имя голоса (напр. "ru-RU-DmitryNeural")
 * @param {object} opts — { rate, pitch, volume }
 * @returns {Promise<ArrayBuffer>} — MP3 аудио
 */
async function edgeTtsSynthesize(text, voice, opts = {}) {
  if (!text || !text.trim()) {
    throw new Error("TTS: пустой текст");
  }

  const rate = opts.rate ?? 0;
  const pitch = opts.pitch ?? 0;
  const volume = opts.volume ?? 100;

  // Ключ кэша
  const cacheKey = `${voice}|${rate}|${pitch}|${volume}|${text}`;
  const cached = ttsCacheGet(cacheKey);
  if (cached) return cached;

  // Разбиваем длинный текст на чанки
  const chunks = splitTextForTTS(text);
  const audioChunks = [];

  for (const chunk of chunks) {
    const audio = await _synthesizeChunk(chunk, voice, rate, pitch, volume);
    audioChunks.push(audio);
  }

  // Склеиваем в один ArrayBuffer
  const totalLen = audioChunks.reduce((s, b) => s + b.byteLength, 0);
  const result = new Uint8Array(totalLen);
  let offset = 0;
  for (const buf of audioChunks) {
    result.set(new Uint8Array(buf), offset);
    offset += buf.byteLength;
  }

  const finalBuffer = result.buffer;
  ttsCacheSet(cacheKey, finalBuffer);
  return finalBuffer;
}

function splitTextForTTS(text) {
  if (text.length <= EDGE_TTS_TEXT_MAX) return [text];

  const sentences = text.split(/(?<=[.!?\n])\s*/);
  const chunks = [];
  let current = "";

  for (const sent of sentences) {
    const trimmed = sent.trim();
    if (!trimmed) continue;

    const piece = current ? current + " " + trimmed : trimmed;
    if (piece.length <= EDGE_TTS_TEXT_MAX) {
      current = piece;
    } else {
      if (current) chunks.push(current);
      if (trimmed.length > EDGE_TTS_TEXT_MAX) {
        // Грубая нарезка по лимиту
        for (let i = 0; i < trimmed.length; i += EDGE_TTS_TEXT_MAX) {
          chunks.push(trimmed.slice(i, i + EDGE_TTS_TEXT_MAX));
        }
        current = "";
      } else {
        current = trimmed;
      }
    }
  }
  if (current) chunks.push(current);
  return chunks.length ? chunks : [text];
}

/**
 * Синтезирует один фрагмент через WebSocket.
 */
async function _synthesizeChunk(text, voice, rate, pitch, volume) {
  const connId = generateRequestId();
  const requestId = generateRequestId();
  const wsUrl = await buildEdgeWsUrl(connId);
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    ws.binaryType = "arraybuffer";

    const audioBuffers = [];
    let resolved = false;
    let configSent = false;

    const timeout = setTimeout(() => {
      if (!resolved) {
        resolved = true;
        ws.close();
        reject(new Error("TTS: таймаут (15с)"));
      }
    }, 15000);

    ws.onopen = () => {
      // 1. Отправляем конфигурацию
      const configMsg =
        `Content-Type:application/json; charset=utf-8\r\n` +
        `Path:speech.config\r\n\r\n` +
        JSON.stringify({
          context: {
            synthesis: {
              audio: {
                metadataoptions: { sentenceBoundaryEnabled: "false", wordBoundaryEnabled: "false" },
                outputFormat: "audio-24khz-48kbitrate-mono-mp3",
              },
            },
          },
        });
      ws.send(configMsg);
      configSent = true;

      // 2. Отправляем SSML
      const ssml = buildSSML(text, voice, rate, pitch, volume);
      const ssmlMsg =
        `X-RequestId:${requestId}\r\n` +
        `Content-Type:application/ssml+xml\r\n` +
        `Path:ssml\r\n\r\n` +
        ssml;
      ws.send(ssmlMsg);
    };

    ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        // Бинарный фрейм: первые 2 байта — длина заголовка, за ним аудио данные
        const view = new DataView(event.data);
        const headerLen = view.getUint16(0);
        const audioData = event.data.slice(2 + headerLen);
        if (audioData.byteLength > 0) {
          audioBuffers.push(audioData);
        }
      } else if (typeof event.data === "string") {
        // Текстовый фрейм
        if (event.data.includes("Path:turn.end")) {
          // Конец синтеза
          if (!resolved) {
            resolved = true;
            clearTimeout(timeout);
            ws.close();

            const totalLen = audioBuffers.reduce((s, b) => s + b.byteLength, 0);
            const result = new Uint8Array(totalLen);
            let off = 0;
            for (const buf of audioBuffers) {
              result.set(new Uint8Array(buf), off);
              off += buf.byteLength;
            }
            resolve(result.buffer);
          }
        }
      }
    };

    ws.onerror = (err) => {
      if (!resolved) {
        resolved = true;
        clearTimeout(timeout);
        reject(new Error("TTS: WebSocket error"));
      }
    };

    ws.onclose = () => {
      if (!resolved) {
        resolved = true;
        clearTimeout(timeout);
        if (audioBuffers.length > 0) {
          const totalLen = audioBuffers.reduce((s, b) => s + b.byteLength, 0);
          const result = new Uint8Array(totalLen);
          let off = 0;
          for (const buf of audioBuffers) {
            result.set(new Uint8Array(buf), off);
            off += buf.byteLength;
          }
          resolve(result.buffer);
        } else {
          reject(new Error("TTS: соединение закрыто без данных"));
        }
      }
    };
  });
}

// ─── Azure AI Speech — платный fallback ──────────────────────────────
//
// Тот же каталог голосов (EDGE_VOICES) и тот же SSML, что у Edge TTS —
// Edge TTS технически ходит в ту же голосовую инфраструктуру Microsoft,
// просто без ключа. Официальный REST-эндпоинт Azure с ключом подписки
// используется, когда Edge TTS недоступен.

/**
 * Синтезирует речь через Azure AI Speech REST API.
 *
 * @param {string} text
 * @param {string} voice — имя голоса из EDGE_VOICES (напр. "ru-RU-DmitryNeural")
 * @param {string} apiKey — ключ подписки Azure Speech
 * @param {string} region — регион ресурса (напр. "westeurope")
 * @param {object} opts — { rate, pitch, volume }
 * @returns {Promise<ArrayBuffer>} — MP3 аудио
 */
async function azureTtsSynthesize(text, voice, apiKey, region, opts = {}) {
  if (!text || !text.trim()) {
    throw new Error("Azure TTS: пустой текст");
  }
  if (!apiKey || !region) {
    throw new Error("Azure TTS: не настроен ключ/регион");
  }

  const rate = opts.rate ?? 0;
  const pitch = opts.pitch ?? 0;
  const volume = opts.volume ?? 100;

  const cacheKey = `${voice}|${rate}|${pitch}|${volume}|${text}`;
  const cached = ttsCacheGet(cacheKey);
  if (cached) return cached;

  const chunks = splitTextForTTS(text);
  const audioChunks = [];

  for (const chunk of chunks) {
    const ssml = buildSSML(chunk, voice, rate, pitch, volume);
    const resp = await fetch(`https://${region}.tts.speech.microsoft.com/cognitiveservices/v1`, {
      method: "POST",
      headers: {
        "Ocp-Apim-Subscription-Key": apiKey,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
      },
      body: ssml,
    });

    if (!resp.ok) {
      throw new Error(`Azure TTS: HTTP ${resp.status}`);
    }
    audioChunks.push(await resp.arrayBuffer());
  }

  const totalLen = audioChunks.reduce((s, b) => s + b.byteLength, 0);
  const result = new Uint8Array(totalLen);
  let offset = 0;
  for (const buf of audioChunks) {
    result.set(new Uint8Array(buf), offset);
    offset += buf.byteLength;
  }

  const finalBuffer = result.buffer;
  ttsCacheSet(cacheKey, finalBuffer);
  return finalBuffer;
}

// ─── ArrayBuffer → base64 ──────────────────────────────────────────

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 8192;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

// ─── Export ─────────────────────────────────────────────────────────

if (typeof globalThis !== "undefined") {
  Object.assign(globalThis, {
    EDGE_VOICES,
    DEFAULT_VOICE_FOR_LANG,
    edgeTtsSynthesize,
    azureTtsSynthesize,
    arrayBufferToBase64,
    splitTextForTTS,
  });
}
