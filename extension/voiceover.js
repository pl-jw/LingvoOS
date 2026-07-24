/**
 * LingvoOS — Voiceover Module
 *
 * Закадровый перевод видео. Обнаруживает субтитры (TextTrack API, DOM),
 * переводит через DeepL, озвучивает нейронным голосом Edge TTS.
 *
 * Инжектируется content.js по требованию (только когда на странице есть видео).
 */

(function () {
  "use strict";

  if (window.__lingvoosVoiceover) return;
  window.__lingvoosVoiceover = true;

  // ─── Состояние ──────────────────────────────────────────────────

  let active = false;        // озвучка запущена
  let videoEl = null;        // целевой <video>
  let audioCtx = null;       // AudioContext для воспроизведения
  let currentSource = null;  // текущий аудио-источник
  let originalVolume = 1;    // исходная громкость видео (до нашего вмешательства)

  let translatedCues = [];   // [{start, end, text, translated, audioBase64?}, ...]
  let currentCueIdx = -1;
  let prefetchQueue = new Set();
  let syncInterval = null;

  let settings = {
    targetLang: "RU",
    voiceoverVoice: "",
    voiceoverVolume: 0.85,
    voiceoverOriginalVolume: 0.15,
    voiceoverSpeed: 0,
  };

  // ─── Извлечение субтитров ──────────────────────────────────────

  /**
   * Стратегия 1: HTML5 TextTrack API (стандартные <track> элементы)
   */
  function extractFromTextTracks(video) {
    const tracks = video.textTracks;
    if (!tracks || tracks.length === 0) return null;

    // Ищем английские или любые субтитры
    let track = null;
    for (let i = 0; i < tracks.length; i++) {
      const t = tracks[i];
      if (t.kind === "subtitles" || t.kind === "captions") {
        if (!track) track = t;
        // Предпочитаем английские
        if (t.language && t.language.startsWith("en")) {
          track = t;
          break;
        }
      }
    }

    if (!track) return null;

    // Включаем трек, если он скрыт
    if (track.mode === "disabled") track.mode = "hidden";

    const cues = track.cues;
    if (!cues || cues.length === 0) return null;

    const result = [];
    for (let i = 0; i < cues.length; i++) {
      result.push({
        start: cues[i].startTime,
        end: cues[i].endTime,
        text: cues[i].text.replace(/<[^>]+>/g, "").trim(),
      });
    }
    return result.filter((c) => c.text.length > 0);
  }

  /**
   * Стратегия 2: DOM-наблюдатель для кастомных транскрипций
   * (Microsoft Stream, YouTube и т.д.)
   */
  function extractFromDOM() {
    const cues = [];

    // Microsoft Stream — панель транскрипции
    // Формат: элементы с data-time или aria-label содержащим таймкоды
    const streamItems = document.querySelectorAll(
      '[class*="transcript"] [class*="line"], ' +
      '[class*="transcript"] [class*="segment"], ' +
      '[class*="transcript"] [class*="cue"], ' +
      '[class*="Transcript"] button, ' +
      '[class*="Transcript"] [role="button"], ' +
      '[data-testid*="transcript"] > div'
    );

    if (streamItems.length > 0) {
      streamItems.forEach((el) => {
        const timeEl = el.querySelector("span, time, [class*='time'], [class*='Time']");
        const textEl = el.querySelector(
          "[class*='text'], [class*='Text'], [class*='content'], [class*='Content']"
        ) || el;

        let startTime = 0;
        if (timeEl) {
          startTime = parseTimestamp(timeEl.textContent.trim());
        } else if (el.dataset.time) {
          startTime = parseFloat(el.dataset.time);
        }

        const text = textEl.textContent.trim();
        if (text && text.length > 1) {
          cues.push({ start: startTime, end: startTime + 5, text });
        }
      });
    }

    // YouTube — субтитры в ytp-caption-segment
    if (cues.length === 0) {
      const ytSegments = document.querySelectorAll(
        ".ytp-caption-segment, .caption-window span"
      );
      if (ytSegments.length > 0) {
        // YouTube не даёт таймкоды через DOM; берём текущее видео время
        const video = document.querySelector("video");
        const ct = video ? video.currentTime : 0;
        ytSegments.forEach((el, i) => {
          const text = el.textContent.trim();
          if (text) {
            cues.push({ start: ct + i * 3, end: ct + (i + 1) * 3, text });
          }
        });
      }
    }

    // Рефиксируем end-time: каждый cue заканчивается при старте следующего
    for (let i = 0; i < cues.length - 1; i++) {
      if (cues[i + 1].start > cues[i].start) {
        cues[i].end = cues[i + 1].start;
      }
    }

    return cues.length > 0 ? cues : null;
  }

  /**
   * Стратегия 3: Парсинг WebVTT/SRT из <track src="...">
   */
  async function extractFromTrackSrc(video) {
    const tracks = video.querySelectorAll("track[src]");
    for (const t of tracks) {
      if (t.kind !== "subtitles" && t.kind !== "captions" && t.kind) continue;
      try {
        const resp = await fetch(t.src);
        const text = await resp.text();
        const parsed = parseVTT(text);
        if (parsed.length > 0) return parsed;
      } catch { /* skip */ }
    }
    return null;
  }

  /**
   * Стратегия 4: YouTube Caption API
   */
  function extractBalancedJSON(text, startIdx) {
    let balance = 0;
    for (let i = startIdx; i < text.length; i++) {
      if (text[i] === "{") balance++;
      else if (text[i] === "}") balance--;
      if (balance === 0) return text.substring(startIdx, i + 1);
    }
    return null;
  }

  let speechRecognizer = null;

  function startAutoSpeechRecognition(video) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      console.warn("[LingvoOS] Web Speech Recognition не поддерживается браузером");
      return false;
    }

    try {
      if (speechRecognizer) {
        try { speechRecognizer.stop(); } catch {}
      }

      speechRecognizer = new SpeechRecognition();
      speechRecognizer.continuous = true;
      speechRecognizer.interimResults = false;
      speechRecognizer.lang = settings.sourceLang || "en-US";

      speechRecognizer.onresult = async (event) => {
        if (!active || !videoEl) return;
        const lastResultIdx = event.results.length - 1;
        const result = event.results[lastResultIdx];
        if (!result || !result.isFinal) return;

        const text = result[0].transcript.trim();
        if (!text || text.length < 2) return;

        const ct = videoEl.currentTime;
        console.log(`[LingvoOS ASR] Распознано: "${text}" при t=${ct.toFixed(1)}s`);

        dispatchEvent("voiceover-status", {
          status: "active",
          message: `🎙️ «${text.length > 30 ? text.substring(0, 30) + "..." : text}»`
        });

        try {
          const res = await chrome.runtime.sendMessage({
            action: "translateText",
            text: text,
            targetLang: settings.targetLang,
          });
          if (res && res.translatedText && !res.isError) {
            const cue = {
              start: ct,
              end: ct + 4,
              text: text,
              translated: res.translatedText,
            };
            dispatchEvent("voiceover-cue", {
              translated: cue.translated,
              original: cue.text,
              index: 1,
              total: 1,
            });
            speakCue(cue);
          }
        } catch (e) {
          console.warn("[LingvoOS ASR] Ошибка перевода:", e);
        }
      };

      speechRecognizer.onerror = (err) => {
        console.warn("[LingvoOS ASR] Ошибка распознавателя речи:", err.error);
      };

      speechRecognizer.onend = () => {
        if (active && speechRecognizer) {
          try { speechRecognizer.start(); } catch {}
        }
      };

      speechRecognizer.start();
      console.log("[LingvoOS ASR] Авто-распознавание речи успешно запущено для видео без субтитров");
      return true;
    } catch (e) {
      console.warn("[LingvoOS ASR] Не удалось запустить ASR:", e);
      return false;
    }
  }

  /**
   * Стратегия 4: YouTube Caption API
   */
  function extractBalancedJSON(text, startIdx) {
    let balance = 0;
    for (let i = startIdx; i < text.length; i++) {
      if (text[i] === "{") balance++;
      else if (text[i] === "}") balance--;
      if (balance === 0) return text.substring(startIdx, i + 1);
    }
    return null;
  }

  function isYouTube() {
    return location.hostname === "www.youtube.com" ||
           location.hostname === "m.youtube.com" ||
           location.hostname === "youtube.com";
  }

  async function extractFromYouTubeCaptionAPI() {
    try {
      let playerResponse = null;

      const scripts = document.querySelectorAll("script");
      for (const script of scripts) {
        const text = script.textContent;
        if (!text || !text.includes("captionTracks")) continue;

        const marker = "ytInitialPlayerResponse";
        const idx = text.indexOf(marker);
        if (idx < 0) continue;

        const braceStart = text.indexOf("{", idx + marker.length);
        if (braceStart < 0) continue;

        const jsonStr = extractBalancedJSON(text, braceStart);
        if (jsonStr) {
          try {
            playerResponse = JSON.parse(jsonStr);
            break;
          } catch { /* skip */ }
        }
      }

      if (!playerResponse) {
        try {
          const result = await new Promise((resolve) => {
            const key = `__lingvoos_yt_${Date.now()}`;
            const extractor = document.createElement("script");
            extractor.textContent = `
              try {
                const data = window.ytInitialPlayerResponse ||
                  (document.querySelector('ytd-watch-flexy') &&
                   document.querySelector('ytd-watch-flexy').__data?.playerResponse) ||
                  null;
                if (data && data.captions) {
                  document.dispatchEvent(new CustomEvent('${key}', {
                    detail: JSON.stringify(data.captions)
                  }));
                } else {
                  document.dispatchEvent(new CustomEvent('${key}', { detail: null }));
                }
              } catch(e) {
                document.dispatchEvent(new CustomEvent('${key}', { detail: null }));
              }
            `;

            const handler = (e) => {
              document.removeEventListener(key, handler);
              try {
                resolve(e.detail ? JSON.parse(e.detail) : null);
              } catch {
                resolve(null);
              }
            };
            document.addEventListener(key, handler);
            document.documentElement.appendChild(extractor);
            extractor.remove();

            setTimeout(() => resolve(null), 500);
          });

          if (result) {
            playerResponse = { captions: result };
          }
        } catch { /* ignore */ }
      }

      if (!playerResponse) {
        console.log("[LingvoOS] YouTube: playerResponse не найден");
        return null;
      }

      const captionTracks =
        playerResponse?.captions?.playerCaptionsTracklistRenderer?.captionTracks;

      if (!captionTracks || captionTracks.length === 0) {
        console.log("[LingvoOS] YouTube: нет стандартных субтитров у этого видео");
        return null;
      }

      // Выбираем лучший доступный трек (включая автосгенерированные ASR субтитры YouTube)
      let selectedTrack = null;
      for (const track of captionTracks) {
        const lang = track.languageCode || "";
        if (lang.startsWith("en")) {
          selectedTrack = track;
          break;
        }
      }
      if (!selectedTrack) {
        selectedTrack = captionTracks.find(t => t.kind === "asr") || captionTracks[0];
      }

      let captionUrl = selectedTrack.baseUrl;
      if (!captionUrl) {
        console.log("[LingvoOS] YouTube: нет URL субтитров");
        return null;
      }

      const separator = captionUrl.includes("?") ? "&" : "?";
      captionUrl += `${separator}fmt=json3`;

      console.log(`[LingvoOS] YouTube: загрузка субтитров (${selectedTrack.languageCode})...`);

      const resp = await fetch(captionUrl);
      if (!resp.ok) {
        console.warn(`[LingvoOS] YouTube: ошибка загрузки субтитров: HTTP ${resp.status}`);
        return null;
      }

      const json = await resp.json();
      const events = json.events;
      if (!events || events.length === 0) {
        console.log("[LingvoOS] YouTube: пустые субтитры");
        return null;
      }

      const cues = [];
      for (const event of events) {
        if (!event.segs) continue;

        const text = event.segs
          .map((s) => s.utf8 || "")
          .join("")
          .replace(/\n/g, " ")
          .trim();

        if (!text || text === "\n") continue;

        const start = (event.tStartMs || 0) / 1000;
        const duration = (event.dDurationMs || 3000) / 1000;
        const end = start + duration;

        cues.push({ start, end, text });
      }

      if (cues.length === 0) return null;

      console.log(`[LingvoOS] YouTube: извлечено ${cues.length} субтитров`);
      return cues;
    } catch (err) {
      console.warn("[LingvoOS] YouTube caption API error:", err.message);
      return null;
    }
  }

  function parseTimestamp(str) {
    const parts = str.replace(/[^\d:]/g, "").split(":").map(Number);
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    return parts[0] || 0;
  }

  function parseVTT(text) {
    const cues = [];
    const blocks = text.split(/\n\s*\n/);
    for (const block of blocks) {
      const lines = block.trim().split("\n");
      for (let i = 0; i < lines.length; i++) {
        const match = lines[i].match(
          /(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})/
        );
        if (match) {
          const start =
            (parseInt(match[1]) || 0) * 3600 +
            parseInt(match[2]) * 60 +
            parseInt(match[3]) +
            parseInt(match[4]) / 1000;
          const end =
            (parseInt(match[5]) || 0) * 3600 +
            parseInt(match[6]) * 60 +
            parseInt(match[7]) +
            parseInt(match[8]) / 1000;
          const cueText = lines
            .slice(i + 1)
            .join(" ")
            .replace(/<[^>]+>/g, "")
            .trim();
          if (cueText) {
            cues.push({ start, end, text: cueText });
          }
          break;
        }
      }
    }
    return cues;
  }

  // ─── Распознавание на локальном сервере LingvoOS (видео без субтитров) ──

  /**
   * Отправляет URL страницы локальному серверу (python -m tools.dubbing serve),
   * который скачивает звук, распознаёт речь Whisper-ом и переводит на русский.
   * Возвращает массив реплик {start, end, text, translated} или null.
   */
  async function requestServerTranscription() {
    let jobId;
    try {
      const startRes = await chrome.runtime.sendMessage({
        action: "dubbingServerStart",
        url: location.href,
      });
      if (!startRes || startRes.error || !startRes.job_id) {
        if (startRes && startRes.error) {
          dispatchEvent("voiceover-status", { status: "translating", message: startRes.error });
          await new Promise((r) => setTimeout(r, 3000)); // дать прочитать подсказку
        }
        return null;
      }
      jobId = startRes.job_id;
    } catch {
      return null;
    }

    // Опрашиваем сервер до 30 минут: длинное видео распознаётся не мгновенно
    for (let i = 0; i < 900; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      if (!active) return null; // озвучку выключили — бросаем ожидание
      let st;
      try {
        st = await chrome.runtime.sendMessage({ action: "dubbingServerPoll", jobId });
      } catch {
        return null;
      }
      if (!st || st.error) return null;
      if (st.status === "done") return st.cues && st.cues.length ? st.cues : null;
      if (st.status === "error") {
        dispatchEvent("voiceover-status", {
          status: "error",
          message: `LingvoOS: ${st.message || "ошибка сервера"}`,
        });
        return null;
      }
      dispatchEvent("voiceover-status", {
        status: "translating",
        message: `LingvoOS: ${st.message || "обработка…"}`,
      });
    }
    return null;
  }

  // ─── Основной конвейер ─────────────────────────────────────────

  async function start(video) {
    if (active) stop();

    videoEl = video;
    active = true;
    currentCueIdx = -1;
    translatedCues = [];
    prefetchQueue.clear();

    try {
      settings = await chrome.runtime.sendMessage({ action: "getSettings" });
    } catch { /* defaults */ }

    audioCtx = new AudioContext();

    originalVolume = videoEl.volume;
    videoEl.volume = settings.voiceoverOriginalVolume;

    let rawCues = extractFromTextTracks(videoEl);
    if (!rawCues) {
      rawCues = await extractFromTrackSrc(videoEl);
    }
    if (!rawCues && isYouTube()) {
      dispatchEvent("voiceover-status", { status: "translating", message: "Загрузка субтитров YouTube…" });
      rawCues = await extractFromYouTubeCaptionAPI();
    }
    if (!rawCues) {
      rawCues = extractFromDOM();
    }

    let serverCues = null;
    if (!rawCues || rawCues.length === 0) {
      // Субтитров на странице нет — пробуем распознать речь на локальном сервере LingvoOS
      serverCues = await requestServerTranscription();
      if (!active) return; // озвучку выключили, пока ждали сервер
      if (!serverCues) {
        const startedASR = startAutoSpeechRecognition(videoEl);
        if (startedASR) {
          dispatchEvent("voiceover-status", { status: "active", message: "🎙️ Распознавание речи..." });
        } else {
          startDOMWatcher();
          dispatchEvent("voiceover-status", { status: "watching", message: "Ожидание субтитров…" });
        }
        return;
      }
    }

    if (serverCues) {
      // Сервер вернул реплики уже с русским переводом
      translatedCues = serverCues;
    } else {
      // Переводим субтитры
      dispatchEvent("voiceover-status", { status: "translating", message: "Перевод субтитров…" });

      try {
        const result = await chrome.runtime.sendMessage({
          action: "translateForVoiceover",
          cues: rawCues,
          targetLang: settings.targetLang,
        });
        if (result && result.error) throw new Error(result.error);
        translatedCues = result.cues || [];
      } catch (err) {
        dispatchEvent("voiceover-status", { status: "error", message: `Ошибка перевода: ${err.message}` });
        stop();
        return;
      }
    }

    if (translatedCues.length === 0) {
      dispatchEvent("voiceover-status", { status: "error", message: "Нет субтитров для перевода" });
      stop();
      return;
    }

    dispatchEvent("voiceover-status", {
      status: "active",
      message: `Озвучка: ${translatedCues.length} фраз`,
      cueCount: translatedCues.length,
    });

    // Предзагрузка первых фраз
    prefetchAhead(0, 5);

    // Запускаем синхронизацию с видео
    syncInterval = setInterval(syncWithVideo, 100);

    // Обработка перемотки
    videoEl.addEventListener("seeked", onVideoSeeked);
    videoEl.addEventListener("pause", onVideoPause);
    videoEl.addEventListener("play", onVideoPlay);
  }

  function stop() {
    active = false;

    if (syncInterval) {
      clearInterval(syncInterval);
      syncInterval = null;
    }

    // Восстанавливаем громкость
    if (videoEl) {
      videoEl.volume = originalVolume;
      videoEl.removeEventListener("seeked", onVideoSeeked);
      videoEl.removeEventListener("pause", onVideoPause);
      videoEl.removeEventListener("play", onVideoPlay);
    }

    // Останавливаем аудио
    if (currentSource) {
      try { currentSource.stop(); } catch {}
      currentSource = null;
    }
    if (window.speechSynthesis) speechSynthesis.cancel();

    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
    }

    if (speechRecognizer) {
      try { speechRecognizer.stop(); } catch {}
      speechRecognizer = null;
    }

    stopDOMWatcher();

    translatedCues = [];
    currentCueIdx = -1;
    prefetchQueue.clear();

    dispatchEvent("voiceover-status", { status: "stopped" });
  }

  let autoPauseEnabled = false;

  function setAutoPause(enabled) {
    autoPauseEnabled = enabled;
    dispatchEvent("voiceover-autopause", { enabled: autoPauseEnabled });
  }

  function seekToCue(idx) {
    if (!videoEl || idx < 0 || idx >= translatedCues.length) return;
    currentCueIdx = idx;
    const cue = translatedCues[idx];
    videoEl.currentTime = cue.start;
    if (videoEl.paused) {
      videoEl.play().catch(() => {});
    }
  }

  function nextCue() {
    if (currentCueIdx >= 0 && currentCueIdx < translatedCues.length - 1) {
      seekToCue(currentCueIdx + 1);
    } else {
      const idx = findCueIndex(videoEl ? videoEl.currentTime : 0);
      if (idx >= 0 && idx < translatedCues.length - 1) {
        seekToCue(idx + 1);
      }
    }
  }

  function prevCue() {
    if (currentCueIdx > 0) {
      seekToCue(currentCueIdx - 1);
    } else {
      const idx = findCueIndex(videoEl ? videoEl.currentTime : 0);
      if (idx > 0) seekToCue(idx - 1);
    }
  }

  function repeatCue() {
    if (currentCueIdx >= 0) {
      seekToCue(currentCueIdx);
    } else {
      const idx = findCueIndex(videoEl ? videoEl.currentTime : 0);
      if (idx >= 0) seekToCue(idx);
    }
  }

  // Горячие клавиши в стиле Language Reactor (A - назад, S - повтор, D - вперед, P - автопауза)
  window.addEventListener("keydown", (e) => {
    if (!active || !videoEl) return;
    // Игнорируем ввод в текстовых полях
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || document.activeElement?.isContentEditable) return;

    const key = e.key.toLowerCase();
    if (key === "a" || key === "ф") {
      prevCue();
    } else if (key === "s" || key === "ы") {
      repeatCue();
    } else if (key === "d" || key === "в") {
      nextCue();
    } else if (key === "p" || key === "з") {
      setAutoPause(!autoPauseEnabled);
    }
  });

  // ─── Синхронизация с видео ─────────────────────────────────────

  function syncWithVideo() {
    if (!active || !videoEl) return;

    const ct = videoEl.currentTime;

    // Находим текущий cue
    const idx = findCueIndex(ct);

    if (idx !== currentCueIdx && idx >= 0) {
      currentCueIdx = idx;
      const cue = translatedCues[idx];

      // Показываем двойные субтитры (Оригинал + Перевод)
      dispatchEvent("voiceover-cue", {
        translated: cue.translated,
        original: cue.text,
        index: idx,
        total: translatedCues.length,
      });

      // Озвучиваем
      speakCue(cue);

      // Предзагрузка следующих
      prefetchAhead(idx + 1, 5);
    } else if (idx >= 0) {
      // Авто-пауза в конце субтитра
      const cue = translatedCues[idx];
      if (autoPauseEnabled && ct >= cue.end - 0.15 && !videoEl.paused) {
        videoEl.pause();
      }
    } else if (idx < 0) {
      // Между cue — убираем субтитр
      if (currentCueIdx >= 0) {
        currentCueIdx = -1;
        dispatchEvent("voiceover-cue", { translated: "", original: "", index: -1 });
      }
    }
  }

  function findCueIndex(time) {
    for (let i = 0; i < translatedCues.length; i++) {
      if (time >= translatedCues[i].start && time < translatedCues[i].end) {
        return i;
      }
    }
    return -1;
  }

  function onVideoSeeked() {
    currentCueIdx = -1; // сброс — syncWithVideo подберёт новый cue
    if (currentSource) {
      try { currentSource.stop(); } catch {}
      currentSource = null;
    }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  function onVideoPause() {
    if (currentSource) {
      try { currentSource.stop(); } catch {}
      currentSource = null;
    }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  function onVideoPlay() {
    // sync подхватит автоматически
  }

  // ─── TTS — озвучка фразы ───────────────────────────────────────

  async function speakCue(cue) {
    // Останавливаем предыдущую озвучку
    if (currentSource) {
      try { currentSource.stop(); } catch {}
      currentSource = null;
    }

    if (!cue.translated || !cue.translated.trim()) return;

    try {
      let audioBase64 = cue.audioBase64;

      if (!audioBase64) {
        // Синтезируем через background
        const voice = resolveVoice();
        const result = await chrome.runtime.sendMessage({
          action: "synthesizeSpeech",
          text: cue.translated,
          voice,
          rate: settings.voiceoverSpeed || 0,
          volume: 100,
        });
        if (!result.ok) {
          // Edge TTS и Azure (если настроен) недоступны — последняя
          // страховка: локальный голос браузера, качеством хуже, но
          // всегда доступен и без сети.
          speakWithWebSpeech(cue.translated);
          return;
        }
        audioBase64 = result.audio;
        cue.audioBase64 = audioBase64; // кэшируем
      }

      // Проверяем, что мы ещё на том же cue
      if (!active || !audioCtx) return;

      // Декодируем и воспроизводим
      const binaryStr = atob(audioBase64);
      const bytes = new Uint8Array(binaryStr.length);
      for (let i = 0; i < binaryStr.length; i++) {
        bytes[i] = binaryStr.charCodeAt(i);
      }

      const audioBuffer = await audioCtx.decodeAudioData(bytes.buffer.slice(0));

      if (!active) return;

      const source = audioCtx.createBufferSource();
      const gainNode = audioCtx.createGain();
      gainNode.gain.value = settings.voiceoverVolume;

      source.buffer = audioBuffer;
      source.connect(gainNode);
      gainNode.connect(audioCtx.destination);

      source.start(0);
      currentSource = source;

      source.onended = () => {
        if (currentSource === source) currentSource = null;
      };
    } catch (err) {
      // Молча пропускаем ошибки TTS — видео продолжает играть
      console.warn("[LingvoOS voiceover] TTS error:", err.message);
    }
  }

  function speakWithWebSpeech(text) {
    if (!window.speechSynthesis || !text || !text.trim()) return;
    try {
      speechSynthesis.cancel(); // не накладываем реплики друг на друга
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = resolveSpeechLangTag();
      utter.volume = settings.voiceoverVolume ?? 0.85;
      speechSynthesis.speak(utter);
    } catch { /* ignore */ }
  }

  function resolveSpeechLangTag() {
    const defaults = {
      RU: "ru-RU",
      "EN-GB": "en-GB",
      EN: "en-US",
      DE: "de-DE",
      FR: "fr-FR",
      ES: "es-ES",
      HE: "he-IL",
    };
    return defaults[settings.targetLang] || "en-US";
  }

  function resolveVoice() {
    if (settings.voiceoverVoice) return settings.voiceoverVoice;
    // Авто: по языку перевода
    const defaults = {
      RU: "ru-RU-DmitryNeural",
      "EN-GB": "en-GB-RyanNeural",
      EN: "en-US-GuyNeural",
      DE: "de-DE-ConradNeural",
      FR: "fr-FR-HenriNeural",
      ES: "es-ES-AlvaroNeural",
      HE: "he-IL-AvriNeural",
    };
    return defaults[settings.targetLang] || "ru-RU-DmitryNeural";
  }

  // ─── Предзагрузка аудио ────────────────────────────────────────

  function prefetchAhead(startIdx, count) {
    const voice = resolveVoice();
    for (let i = startIdx; i < Math.min(startIdx + count, translatedCues.length); i++) {
      const cue = translatedCues[i];
      if (cue.audioBase64 || prefetchQueue.has(i)) continue;
      if (!cue.translated || !cue.translated.trim()) continue;

      prefetchQueue.add(i);

      chrome.runtime.sendMessage({
        action: "synthesizeSpeech",
        text: cue.translated,
        voice,
        rate: settings.voiceoverSpeed || 0,
        volume: 100,
      }).then((result) => {
        prefetchQueue.delete(i);
        if (result.ok) {
          cue.audioBase64 = result.audio;
        }
      }).catch(() => {
        prefetchQueue.delete(i);
      });
    }
  }

  // ─── DOM Watcher для динамических субтитров ────────────────────

  let domObserver = null;
  let domCueBuffer = [];
  let domDebounce = null;

  function startDOMWatcher() {
    if (domObserver) return;

    domObserver = new MutationObserver(() => {
      if (domDebounce) clearTimeout(domDebounce);
      domDebounce = setTimeout(async () => {
        const cues = extractFromDOM();
        if (cues && cues.length > domCueBuffer.length + 2) {
          domCueBuffer = cues;
          // Переводим новые cues
          try {
            const result = await chrome.runtime.sendMessage({
              action: "translateForVoiceover",
              cues,
              targetLang: settings.targetLang,
            });
            if (result && result.error) throw new Error(result.error);
            translatedCues = result.cues || [];
            dispatchEvent("voiceover-status", {
              status: "active",
              message: `Озвучка: ${translatedCues.length} фраз`,
              cueCount: translatedCues.length,
            });

            // Запускаем синхронизацию если ещё не запущена
            if (!syncInterval && active) {
              syncInterval = setInterval(syncWithVideo, 100);
            }
          } catch (err) {
            dispatchEvent("voiceover-status", { status: "error", message: `Ошибка перевода: ${err.message}` });
            stop();
          }
        }
      }, 1000);
    });

    // Наблюдаем за транскрипцией
    const target = document.querySelector(
      '[class*="transcript"], [class*="Transcript"], ' +
      '.captions-text, .ytp-caption-window-container'
    ) || document.body;

    domObserver.observe(target, { childList: true, subtree: true, characterData: true });
  }

  function stopDOMWatcher() {
    if (domObserver) {
      domObserver.disconnect();
      domObserver = null;
    }
    domCueBuffer = [];
    if (domDebounce) {
      clearTimeout(domDebounce);
      domDebounce = null;
    }
  }

  // ─── Events для UI overlay ─────────────────────────────────────

  function dispatchEvent(name, detail) {
    window.dispatchEvent(new CustomEvent(name, { detail }));
  }

  // ─── Управление громкостью на лету ─────────────────────────────

  function setVolumes(voiceoverVol, originalVol) {
    settings.voiceoverVolume = voiceoverVol;
    settings.voiceoverOriginalVolume = originalVol;
    if (videoEl && active) {
      videoEl.volume = originalVol;
    }
  }

  // ─── Публичный API ─────────────────────────────────────────────

  window.__lingvoosVoiceoverAPI = {
    start,
    stop,
    isActive: () => active,
    setVolumes,
    getTranslatedCues: () => translatedCues,
    updateSettings: (newSettings) => Object.assign(settings, newSettings),
    seekToCue,
    nextCue,
    prevCue,
    repeatCue,
    setAutoPause,
    isAutoPause: () => autoPauseEnabled,
  };

  // ─── Обработка сообщений от content.js ─────────────────────────

  window.addEventListener("voiceover-command", (e) => {
    const { command, video } = e.detail || {};
    if (command === "start" && video) start(video);
    if (command === "stop") stop();
    if (command === "toggle") {
      if (active) stop();
      else if (video) start(video);
    }
  });
})();
