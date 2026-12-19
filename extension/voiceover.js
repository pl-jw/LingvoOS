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

  // Версия для проверки, что в браузере загружен свежий код (см. chrome://extensions)
  console.info(`[LingvoOS] voiceover.js ${chrome.runtime.getManifest().version} загружен`);

  // ─── Состояние ──────────────────────────────────────────────────

  let active = false;        // озвучка запущена
  let videoEl = null;        // целевой <video>
  let audioCtx = null;       // AudioContext для воспроизведения
  let currentSource = null;  // текущий аудио-источник
  let speaking = false;      // фраза синтезируется или звучит — новые реплики ждут
  let pendingCue = null;     // {cue, idx}: самая свежая из ждущих реплик
  let speechGen = 0;         // растёт при обрыве: ответы прерванных синтезов отбрасываем
  let originalVolume = 1;    // исходная громкость видео (до нашего вмешательства)

  let translatedCues = [];   // [{start, end, text, translated, audioBase64?}, ...]
  let currentCueIdx = -1;
  let prefetchQueue = new Set();
  let prefetchInProgress = false;
  let prefetchDisabled = false;
  let syncInterval = null;
  let ttsFailNotified = false; // показать плашку «озвучка недоступна» один раз
  let ttsOkLogged = false;     // залогировать движок озвучки один раз

  // Прямая трансляция: {track, source, processor, pending, session, timer, ...} или null
  let live = null;
  const LIVE_SEND_MS = 250;               // как часто отправлять звук на сервер
  const LIVE_MARK = "прямая трансляция";  // так сервер сообщает, что качать нечего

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

  /**
   * Настоящие субтитры имеют хотя бы 3 реплики с разными таймкодами.
   * Случайные DOM-элементы дают либо пару штук, либо всё с start=0.
   */
  function looksLikeTimedCues(cues) {
    if (!cues || cues.length < 3) return false;
    const distinctStarts = new Set(cues.map((c) => Math.round(c.start)));
    return distinctStarts.size >= 3;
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

  // Последняя ошибка серверного распознавания — start() показывает её
  // ПОСЛЕ stop(), чтобы сообщение не стёрлось статусом "stopped".
  let lastServerError = null;

  /**
   * Адреса медиапотоков, которые плеер страницы уже запрашивал (манифесты
   * HLS/DASH из журнала ресурсов, прямой src видео). Сервер скачает поток
   * по ним напрямую, если сам сайт не поддерживается yt-dlp (SPA-плееры
   * вроде stream.jw.org, где в URL страницы нет идентификатора видео).
   */
  function collectMediaUrls() {
    const urls = new Set();
    if (videoEl && /^https?:/i.test(videoEl.src || "")) urls.add(videoEl.src);
    document.querySelectorAll("video source[src]").forEach((s) => {
      if (/^https?:/i.test(s.src)) urls.add(s.src);
    });
    for (const entry of performance.getEntriesByType("resource")) {
      if (/\.(m3u8|mpd)(\?|#|$)/i.test(entry.name)) urls.add(entry.name);
    }
    return [...urls].slice(-10);
  }

  /**
   * Отправляет URL страницы локальному серверу (python -m tools.dubbing serve),
   * который скачивает звук, распознаёт речь Whisper-ом и переводит на русский.
   *
   * Сервер отдаёт реплики потоково: на каждом опросе возвращает уже
   * накопленный (растущий) список. onCues вызывается с этим списком по мере
   * поступления — озвучка стартует с первых фраз, пока хвост видео ещё
   * обрабатывается. Возвращает финальный массив реплик или null (причина — в
   * lastServerError).
   */
  async function requestServerTranscription(onCues) {
    lastServerError = null;
    let jobId;
    try {
      const startRes = await chrome.runtime.sendMessage({
        action: "dubbingServerStart",
        url: location.href,
        mediaUrls: collectMediaUrls(),
        // Сервер распознаёт с этого места, а не с начала видео: на процессоре
        // он лишь в ~3 раза быстрее видео и догонял бы зрителя минутами
        position: videoEl ? videoEl.currentTime : 0,
      });
      if (!startRes || startRes.error || !startRes.job_id) {
        lastServerError = (startRes && startRes.error) || "Сервер LingvoOS не ответил";
        return null;
      }
      jobId = startRes.job_id;
    } catch {
      lastServerError = "Сервер LingvoOS не запущен. Запустите: python -m tools.dubbing serve";
      return null;
    }

    // Опрашиваем сервер до 30 минут: длинное видео распознаётся не мгновенно.
    // Пока нет ни одной реплики — вчетверо чаще: первые реплики не ждут
    // лишнюю секунду до очередного опроса.
    const deadline = Date.now() + 30 * 60 * 1000;
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, translatedCues.length ? 2000 : 500));
      if (!active) return null; // озвучку выключили — бросаем ожидание
      let st;
      try {
        st = await chrome.runtime.sendMessage({ action: "dubbingServerPoll", jobId });
      } catch {
        lastServerError = "Сервер LingvoOS перестал отвечать во время обработки";
        return null;
      }
      if (!st || st.error) {
        lastServerError = (st && st.error) || "Сервер LingvoOS перестал отвечать";
        return null;
      }
      // Частичные реплики — отдаём сразу, не дожидаясь конца обработки
      if (st.cues && st.cues.length && onCues) onCues(st.cues);
      if (st.status === "done") {
        if (st.cues && st.cues.length) return st.cues;
        lastServerError = "Сервер не нашёл речь в этом видео";
        return null;
      }
      if (st.status === "error") {
        lastServerError = st.message || "ошибка сервера";
        return null;
      }
      // Пока ни одной реплики не пришло — показываем прогресс обработки.
      // Как только озвучка началась, статус-плашку не трогаем: оверлеем
      // управляют события voiceover-cue.
      if (translatedCues.length === 0) {
        dispatchEvent("voiceover-status", {
          status: "translating",
          message: `LingvoOS: ${st.message || "обработка…"}`,
        });
      }
    }
    lastServerError = "Сервер не справился за 30 минут — видео слишком длинное?";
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
    prefetchInProgress = false;
    prefetchDisabled = false;
    ttsFailNotified = false;
    ttsOkLogged = false;

    // AudioContext создаём СРАЗУ, пока выполняемся в обработчике клика (жест
    // пользователя). Если создать его после await, Chrome по autoplay-политике
    // откроет контекст в состоянии suspended — субтитры идут, а озвучки не
    // слышно. resume() ниже подстрахует, если контекст всё же уснул.
    audioCtx = new AudioContext();

    try {
      settings = await chrome.runtime.sendMessage({ action: "getSettings" });
    } catch { /* defaults */ }

    originalVolume = videoEl.volume;

    // Прямая трансляция (или галочка «для любого видео»): качать нечего —
    // звук берём у самого видео, переводит сервер, показываем только текст
    // У трансляции длительность бесконечна; NaN — данные видео ещё не загружены
    if (settings.liveSubtitlesAnyVideo || videoEl.duration === Infinity) {
      await startLive();
      return;
    }

    // В режиме «только субтитры» оригинал не приглушаем — его и слушают
    if (!settings.voiceoverSubtitlesOnly) {
      videoEl.volume = settings.voiceoverOriginalVolume;
    }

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
      // DOM-эвристика широкая и может зацепить случайные элементы страницы.
      // Если у «субтитров» нет осмысленных таймкодов — это не субтитры.
      if (rawCues && !looksLikeTimedCues(rawCues)) {
        console.info("[LingvoOS] Найденное в DOM не похоже на субтитры с таймкодами — использую сервер");
        rawCues = null;
      }
    }

    // ─── Видео без субтитров: потоковое распознавание на сервере ───
    if (!rawCues || rawCues.length === 0) {
      let activated = false;
      const onServerCues = (cues) => {
        if (!active) return;
        ingestServerCues(cues);
        // Как только пришла первая реплика — стартуем озвучку, не дожидаясь
        // конца обработки видео.
        if (!activated && translatedCues.length > 0) {
          activated = true;
          activatePlayback();
        }
      };

      const finalCues = await requestServerTranscription(onServerCues);
      if (!active) return; // озвучку выключили, пока ждали сервер

      if (!finalCues || finalCues.length === 0) {
        const msg = lastServerError || "Не удалось распознать видео";
        if (msg.includes(LIVE_MARK)) {   // плеер не выдал трансляцию по длительности
          videoEl.volume = originalVolume;
          await startLive();
          return;
        }
        stop();
        dispatchEvent("voiceover-status", { status: "error", message: `LingvoOS: ${msg}` });
        return;
      }
      ingestServerCues(finalCues);
      if (!activated) activatePlayback();
      return;
    }

    // ─── Субтитры на странице есть: переводим и озвучиваем ───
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

    if (translatedCues.length === 0) {
      dispatchEvent("voiceover-status", { status: "error", message: "Нет субтитров для перевода" });
      stop();
      return;
    }

    activatePlayback();
  }

  /**
   * Дописывает новые реплики из накопительного списка сервера. Существующие не
   * трогаем — их аудио-кэш (audioBase64) сохраняется, а видео продолжает играть.
   */
  function ingestServerCues(cues) {
    if (!cues || cues.length <= translatedCues.length) return;
    for (let i = translatedCues.length; i < cues.length; i++) {
      translatedCues.push(cues[i]);
    }
    // Подгружаем озвучку реплик рядом с текущим местом видео
    if (active && videoEl) {
      const idx = upcomingCueIndex(videoEl.currentTime);
      if (idx >= 0) prefetchAhead(idx, 5);
    }
  }

  /**
   * Переводит озвучку в активное состояние: статус, предзагрузка, цикл
   * синхронизации с видео и обработчики перемотки/паузы. Вызывается один раз.
   */
  function activatePlayback() {
    console.info("[LingvoOS] Озвучка активна, AudioContext:", audioCtx && audioCtx.state);
    dispatchEvent("voiceover-status", {
      status: "active",
      message: `Озвучка: ${translatedCues.length} фраз`,
      cueCount: translatedCues.length,
    });

    // Пока сервер готовил реплики, видео могло уйти вперёд: прошедшие фразы
    // озвучивать незачем — грузим те, что впереди
    const upcoming = upcomingCueIndex(videoEl.currentTime);
    if (upcoming >= 0) prefetchAhead(upcoming, 5);
    syncInterval = setInterval(syncWithVideo, 100);
    videoEl.addEventListener("seeked", onVideoSeeked);
    videoEl.addEventListener("pause", onVideoPause);
    videoEl.addEventListener("play", onVideoPlay);
  }

  // ─── Прямая трансляция: живые субтитры по звуку самого видео ───
  //
  // Трансляцию сервер скачать не может (у неё нет конца, а stream.jw.org отдаёт её
  // только ffmpeg, которому отвечает 403). Поэтому берём звук, который уже играет
  // в видео на странице, и кусками отправляем серверу LingvoOS; тот переводит его
  // Gemini Live и возвращает текст. Голоса нет: оригинал звучит как обычно.

  async function startLive() {
    let track = null;
    try {
      track = videoEl.captureStream().getAudioTracks()[0] || null;
    } catch (err) {
      console.warn("[LingvoOS] Звук видео не взять:", err);
    }
    if (!track) {
      failLive("звук этого видео недоступен для перевода");
      return;
    }
    const source = audioCtx.createMediaStreamSource(new MediaStream([track]));
    const processor = audioCtx.createScriptProcessor(4096, 1, 1);
    live = { track, source, processor, pending: [], session: null, timer: null,
             busy: false, original: "", translated: "", shown: "" };
    processor.onaudioprocess = (e) => {
      // На паузе звука нет — и слать нечего
      if (live && !videoEl.paused) live.pending.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    };
    source.connect(processor);
    processor.connect(audioCtx.destination);   // без выхода узел не работает; пишет он тишину

    dispatchEvent("voiceover-status", { status: "translating", message: "Живые субтитры: подключаюсь…" });
    if (!(await openLiveSession())) return;
    live.timer = setInterval(sendLiveAudio, LIVE_SEND_MS);
    dispatchEvent("voiceover-status", {
      status: "active",
      message: "Живые субтитры: перевод отстаёт от речи на несколько секунд",
    });
  }

  async function openLiveSession() {
    const current = live;
    let res = null;
    try {
      res = await chrome.runtime.sendMessage({
        action: "liveStart",
        // Трансляции из Израиля идут вперемешку на иврите и английском — по умолчанию
        // переводим только иврит (галочка в настройках)
        onlyLang: settings.liveOnlyHebrew === false ? null : "he",
      });
    } catch { /* сервер не ответил */ }
    if (live !== current) return false;   // выключили, пока ждали
    if (!res || !res.session) {
      failLive((res && res.error) || "сервер LingvoOS не ответил. Запущена ли программа LingvoOS?");
      return false;
    }
    current.session = res.session;
    return true;
  }

  async function sendLiveAudio() {
    if (!live || live.busy || !live.session || !live.pending.length) return;
    const current = live;
    const chunks = current.pending.splice(0);
    current.busy = true;
    let res;
    try {
      res = await chrome.runtime.sendMessage({
        action: "liveAudio",
        session: current.session,
        rate: audioCtx.sampleRate,
        pcm: window.LingvoLive.pcm16Base64(chunks),
      });
    } catch {
      res = { error: "сервер LingvoOS перестал отвечать" };
    }
    current.busy = false;
    if (live !== current) return;
    if (res && res.expired) {   // долгая пауза — сервер закрыл сессию: открываем новую
      current.session = null;
      await openLiveSession();
      return;
    }
    if (!res || res.error) {
      failLive((res && res.error) || "сервер LingvoOS не ответил");
      return;
    }
    const L = window.LingvoLive;
    current.original = L.append(current.original, res.original);
    current.translated = L.append(current.translated, res.translated);
    // Сервер присылает субтитры целиком: законченные предложения он переводит
    // заново, и грубый текст на экране сменяется чистым без новых слов речи
    const shown = L.lastSentences(typeof res.subtitles === "string" ? res.subtitles : current.translated);
    if (res.original || shown !== current.shown) {
      current.shown = shown;
      dispatchEvent("voiceover-cue", {
        original: L.tail(current.original),   // одна строка: текущая фраза
        translated: shown,                    // до трёх предложений, по строке
        index: -1,
      });
    }
  }

  function stopLive() {
    if (!live) return;
    const { track, source, processor, session, timer } = live;
    live = null;
    if (timer) clearInterval(timer);
    processor.onaudioprocess = null;
    try {
      source.disconnect();
      processor.disconnect();
    } catch { /* уже отключены */ }
    track.stop();
    if (session) chrome.runtime.sendMessage({ action: "liveStop", session }).catch(() => {});
  }

  function failLive(reason) {
    stop();
    dispatchEvent("voiceover-status", {
      status: "error",
      message: `LingvoOS: живые субтитры остановлены: ${reason}`,
    });
  }

  function stop() {
    active = false;
    stopLive();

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
    interruptSpeech();

    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
    }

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
      speakCue(cue, idx);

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

  /** Первая реплика, которая к моменту time ещё не кончилась (-1 — все позади). */
  function upcomingCueIndex(time) {
    return translatedCues.findIndex((c) => c.end > time);
  }

  function onVideoSeeked() {
    currentCueIdx = -1; // сброс — syncWithVideo подберёт новый cue
    interruptSpeech();
  }

  function onVideoPause() {
    interruptSpeech();
  }

  function onVideoPlay() {
    // sync подхватит автоматически
  }

  // ─── TTS — озвучка фразы ───────────────────────────────────────

  // Темп под окно реплики. Русский перевод в среднем на ~30 % длиннее
  // оригинала (замер на «Утреннем поклонении»: 35 с иврита → 45 с русской
  // речи, 8 реплик из 12 не успевали до начала следующей). Не влезающую
  // реплику ускоряет сам синтезатор — тембр не меняется; влезающие звучат в
  // обычном темпе. Выше +35 % речь неразборчива: остаток просто доиграет,
  // speakCue фразы не обрывает.
  const CHARS_PER_SEC = 11; // ru-RU-SvetlanaNeural на темпе 0 % (замер: 10.8)
  const MAX_FIT_RATE = 35;

  function rateForCue(idx) {
    const base = settings.voiceoverSpeed || 0;
    const cue = translatedCues[idx];
    if (!cue || !cue.translated) return base;
    const next = translatedCues[idx + 1];
    const slot = (next ? next.start : cue.end) - cue.start;
    if (slot <= 0) return Math.max(base, MAX_FIT_RATE);
    const needed = Math.ceil((cue.translated.length / CHARS_PER_SEC / slot - 1) * 100);
    return Math.max(base, Math.min(MAX_FIT_RATE, needed));
  }

  /** Фраза договорена (или озвучить не вышло) — запускаем ждущую. */
  function finishSpeaking() {
    speaking = false;
    currentSource = null;
    const next = pendingCue;
    pendingCue = null;
    if (next && active) speakCue(next.cue, next.idx);
  }

  /** Перемотка, пауза, стоп: обрываем сразу и забываем ждущую реплику. */
  function interruptSpeech() {
    speechGen++;
    speaking = false;
    pendingCue = null;
    const source = currentSource;
    currentSource = null; // onended увидит null и не запустит следующую
    if (source) {
      try { source.stop(); } catch {}
    }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  /**
   * Озвучивает реплику, не обрывая предыдущую. Раньше новая реплика глушила
   * старую, и длинный русский перевод резался на полуслове. Теперь, пока фраза
   * звучит, новая ждёт в pendingCue — только самая свежая, поэтому голос
   * отстаёт от видео не больше чем на одну фразу.
   */
  async function speakCue(cue, idx) {
    if (!cue.translated || !cue.translated.trim()) return;

    // Режим «только субтитры»: реплика уже показана на экране, голос не нужен —
    // и оригинальный звук видео остаётся на своей громкости.
    if (settings.voiceoverSubtitlesOnly) return;

    if (speaking) {
      pendingCue = { cue, idx };
      return;
    }
    speaking = true;
    const gen = speechGen;

    try {
      let audioBase64 = cue.audioBase64;

      if (!audioBase64) {
        // Синтезируем через background
        const voice = resolveVoice();
        const result = await chrome.runtime.sendMessage({
          action: "synthesizeSpeech",
          text: cue.translated,
          voice,
          rate: rateForCue(idx),
          volume: Math.round((settings.voiceoverVolume ?? 0.85) * 100),
          lang: resolveSpeechLangTag(),
          playNow: true,
        });
        if (gen !== speechGen) return; // пока синтезировали — перемотка, пауза или стоп
        if (!result || !result.ok) {
          // Edge TTS и Azure (если настроен) недоступны — последняя
          // страховка: локальный голос браузера, качеством хуже, но
          // всегда доступен и без сети.
          const reason = (result && result.error) || "нет ответа от фонового процесса";
          console.warn("[LingvoOS] Озвучка недоступна:", reason,
                       "| AudioContext:", audioCtx && audioCtx.state);
          if (!ttsFailNotified) {
            ttsFailNotified = true;
            dispatchEvent("voiceover-status", {
              status: "active",
              message: result && result.fallback === "chrome-tts"
                ? `Облачная озвучка недоступна (${reason}) — используется голос Chrome`
                : `Облачная озвучка недоступна (${reason}) — используется голос браузера`,
            });
          }
          if (!result || result.fallback !== "chrome-tts") {
            speakWithWebSpeech(cue.translated);
          }
          // Запасные голоса не сообщают, когда договорили, — их, как и
          // раньше, перебивает следующая реплика.
          finishSpeaking();
          return;
        }
        audioBase64 = result.audio;
        cue.audioBase64 = audioBase64; // кэшируем
        if (!ttsOkLogged) {
          ttsOkLogged = true;
          console.info("[LingvoOS] Озвучка через", result.engine || "?",
                       "| AudioContext:", audioCtx && audioCtx.state);
        }
      }

      // Контекст мог уснуть (autoplay-политика) — будим перед проигрыванием
      if (audioCtx.state === "suspended") {
        try { await audioCtx.resume(); } catch { /* ignore */ }
      }

      // Декодируем и воспроизводим
      const binaryStr = atob(audioBase64);
      const bytes = new Uint8Array(binaryStr.length);
      for (let i = 0; i < binaryStr.length; i++) {
        bytes[i] = binaryStr.charCodeAt(i);
      }

      const audioBuffer = await audioCtx.decodeAudioData(bytes.buffer.slice(0));
      if (gen !== speechGen) return;

      const source = audioCtx.createBufferSource();
      const gainNode = audioCtx.createGain();
      gainNode.gain.value = settings.voiceoverVolume;

      source.buffer = audioBuffer;
      source.connect(gainNode);
      gainNode.connect(audioCtx.destination);

      source.onended = () => {
        // interruptSpeech() обнуляет currentSource заранее: тогда это обрыв,
        // а не конец фразы, и ждущую реплику запускать не нужно.
        if (currentSource === source) finishSpeaking();
      };
      currentSource = source;
      source.start(0);
    } catch (err) {
      // Молча пропускаем ошибки TTS — видео продолжает играть
      console.warn("[LingvoOS voiceover] TTS error:", err.message);
      if (gen === speechGen) finishSpeaking();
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
      RU: "ru-RU-SvetlanaNeural",
      "EN-GB": "en-GB-RyanNeural",
      EN: "en-US-GuyNeural",
      DE: "de-DE-ConradNeural",
      FR: "fr-FR-HenriNeural",
      ES: "es-ES-AlvaroNeural",
      HE: "he-IL-AvriNeural",
    };
    return defaults[settings.targetLang] || "ru-RU-SvetlanaNeural";
  }

  // ─── Предзагрузка аудио ────────────────────────────────────────

  // Microsoft отдаёт первый звук только через ~4 с после запроса, а реплики
  // идут каждые 3–4 с: по одной предзагрузка за видео не успевает. Параллельные
  // запросы сервис в очередь не ставит (замер: 4 фразы за 7.6 с вместо ~21 с),
  // поэтому грузим по нескольку сразу. Сервер держит на слот больше — для
  // текущей фразы.
  const PREFETCH_PARALLEL = 3;

  async function prefetchAhead(startIdx, count) {
    if (prefetchDisabled || prefetchInProgress) return;

    const voice = resolveVoice();
    const sessionCues = translatedCues;
    const todo = [];
    for (let i = startIdx; i < Math.min(startIdx + count, sessionCues.length); i++) {
      const cue = sessionCues[i];
      if (cue.audioBase64 || prefetchQueue.has(i)) continue;
      if (!cue.translated || !cue.translated.trim()) continue;
      todo.push(i);
    }

    const worker = async () => {
      // sessionCues !== translatedCues — озвучку остановили или перезапустили
      while (todo.length && !prefetchDisabled && sessionCues === translatedCues) {
        const i = todo.shift();
        const cue = sessionCues[i];
        prefetchQueue.add(i);

        try {
          const result = await chrome.runtime.sendMessage({
            action: "synthesizeSpeech",
            text: cue.translated,
            voice,
            rate: rateForCue(i),
            volume: Math.round((settings.voiceoverVolume ?? 0.85) * 100),
            lang: resolveSpeechLangTag(),
            playNow: false,
          });
          if (result && result.ok) {
            cue.audioBase64 = result.audio;
          } else {
            prefetchDisabled = true;
          }
        } catch {
          prefetchDisabled = true;
        } finally {
          prefetchQueue.delete(i);
        }
      }
    };

    prefetchInProgress = true;
    try {
      await Promise.all(Array.from({ length: PREFETCH_PARALLEL }, worker));
    } finally {
      prefetchInProgress = false;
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
    setSubtitlesOnly: (enabled) => {
      settings.voiceoverSubtitlesOnly = !!enabled;
      chrome.runtime.sendMessage({
        action: "updateSettings",
        patch: { voiceoverSubtitlesOnly: !!enabled },
      }).catch(() => {});
      if (videoEl) {
        // Вкл: возвращаем оригиналу полную громкость. Выкл: снова приглушаем.
        videoEl.volume = enabled ? originalVolume : settings.voiceoverOriginalVolume;
      }
      if (enabled) interruptSpeech();
    },
    isSubtitlesOnly: () => !!settings.voiceoverSubtitlesOnly,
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
