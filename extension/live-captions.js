/**
 * LingvoOS — Live Captions Module
 *
 * Перевод субтитров в реальном времени для видеозвонков:
 * Microsoft Teams, Zoom, Google Meet.
 *
 * В отличие от voiceover.js (закадровая озвучка видео), здесь только
 * текстовый перевод — без TTS, чтобы не мешать живой речи собеседников:
 *   DOM-наблюдатель → новая фраза → перевод → субтитр на экране
 *
 * Инжектируется content.js по требованию на страницах Teams/Zoom/Meet.
 */

(function () {
  "use strict";

  if (window.__lingvoosLiveCaptions) return;
  window.__lingvoosLiveCaptions = true;

  // ─── Определение платформы ────────────────────────────────────

  const PLATFORMS = {
    teams: {
      name: "Microsoft Teams",
      detect: () =>
        location.hostname.includes("teams.microsoft.com") ||
        location.hostname.includes("teams.live.com"),
      // Teams live captions: разные версии UI используют разные селекторы
      captionSelectors: [
        // New Teams (v2)
        '[data-tid="closed-caption-banner"] span',
        '[data-tid="closed-captions-renderer"] span',
        // Classic Teams
        ".ts-captions-container .ts-captions-line",
        ".caption-line .caption-text",
        // Teams live transcription panel
        '[data-tid="transcript-message"] .ui-chat__message__content',
        '[data-tid="live-captions-text"]',
        // Generic fallback
        '[class*="captions"] [class*="text"]',
        '[class*="Caption"] [class*="text"]',
        '[class*="caption-text"]',
      ],
      // Контейнер для наблюдения (сужаем область)
      containerSelectors: [
        '[data-tid="closed-caption-banner"]',
        '[data-tid="closed-captions-renderer"]',
        ".ts-captions-container",
        '[class*="captions-container"]',
        '[class*="CaptionsContainer"]',
        '[data-tid="transcript-pane"]',
      ],
      // Извлечь имя говорящего (если есть)
      speakerSelector: [
        '[data-tid="closed-caption-speaker"]',
        ".ts-captions-speaker",
        '[class*="caption-speaker"]',
        '[class*="speaker-name"]',
      ],
    },

    zoom: {
      name: "Zoom",
      detect: () =>
        location.hostname.includes("zoom.us") ||
        location.hostname.includes("zoomgov.com"),
      captionSelectors: [
        // Zoom Web Client
        ".subtitle-text",
        ".closedcaption-text",
        ".closed-caption--text",
        '[class*="closedcaption"] span',
        ".subtitle--text",
        // Zoom live transcript
        ".transcript-message-content",
        '[class*="subtitle-content"]',
        // Generic
        '[class*="caption"] [class*="text"]',
      ],
      containerSelectors: [
        ".subtitle-container",
        ".closedcaption-container",
        '[class*="subtitle-wrap"]',
        '[class*="closedcaption-wrap"]',
        ".transcript-container",
      ],
      speakerSelector: [
        ".subtitle-speaker",
        ".closedcaption-speaker",
        '[class*="speaker"]',
      ],
    },

    meet: {
      name: "Google Meet",
      detect: () => location.hostname.includes("meet.google.com"),
      captionSelectors: [
        // Google Meet captions
        ".a4cQT", // dynamic class, may change
        '[jscontroller] [class*="caption"] span',
        '[data-is-caption="true"]',
        ".CNusmb span", // caption text spans
        '[class*="caption-window"] span',
      ],
      containerSelectors: [
        ".a4cQT",
        '[jscontroller][class*="caption"]',
        '[class*="caption-window"]',
      ],
      speakerSelector: [
        '[class*="caption-speaker"]',
        '[class*="zs7s8d"]', // dynamic class for speaker name
      ],
    },
  };

  // ─── Состояние ────────────────────────────────────────────────

  let active = false;
  let platform = null;        // текущая платформа (teams | zoom | meet)

  let settings = {
    targetLang: "RU",
  };

  // Дебаунс и дедупликация
  let lastCaptionText = "";
  let lastCaptionTime = 0;
  let captionDebounceTimer = null;

  // Наблюдатели
  let captionObserver = null;
  let containerCheckInterval = null;

  // Статистика сессии
  let translatedCount = 0;

  // ─── Определение текущей платформы ────────────────────────────

  function detectPlatform() {
    for (const [id, p] of Object.entries(PLATFORMS)) {
      if (p.detect()) return id;
    }
    return null;
  }

  // ─── Запуск ───────────────────────────────────────────────────

  async function start() {
    if (active) stop();

    platform = detectPlatform();
    if (!platform) {
      dispatchEvent("livecaptions-status", {
        status: "error",
        message: "Платформа не определена",
      });
      return;
    }

    active = true;
    translatedCount = 0;
    lastCaptionText = "";

    // Загрузить настройки
    try {
      settings = await chrome.runtime.sendMessage({ action: "getSettings" });
    } catch { /* defaults */ }

    dispatchEvent("livecaptions-status", {
      status: "watching",
      message: `${PLATFORMS[platform].name}: ожидание субтитров…`,
    });

    // Начинаем наблюдение за субтитрами
    startCaptionObserver();

    // Периодически проверяем, не появился ли контейнер субтитров
    containerCheckInterval = setInterval(() => {
      if (!captionObserver) {
        startCaptionObserver();
      }
    }, 3000);
  }

  function stop() {
    active = false;

    if (captionObserver) {
      captionObserver.disconnect();
      captionObserver = null;
    }

    if (containerCheckInterval) {
      clearInterval(containerCheckInterval);
      containerCheckInterval = null;
    }

    if (captionDebounceTimer) {
      clearTimeout(captionDebounceTimer);
      captionDebounceTimer = null;
    }

    dispatchEvent("livecaptions-status", {
      status: "stopped",
      message: `Переведено фраз: ${translatedCount}`,
    });
  }

  // ─── Наблюдение за субтитрами ─────────────────────────────────

  function startCaptionObserver() {
    if (!active || !platform) return;

    const cfg = PLATFORMS[platform];

    // Ищем контейнер субтитров
    let container = null;
    for (const sel of cfg.containerSelectors) {
      container = document.querySelector(sel);
      if (container) break;
    }

    // Если контейнер не найден — наблюдаем за body
    const target = container || document.body;

    captionObserver = new MutationObserver((mutations) => {
      for (const mut of mutations) {
        // Новые узлы
        if (mut.type === "childList" && mut.addedNodes.length > 0) {
          checkForNewCaptions();
        }
        // Изменение текста
        if (mut.type === "characterData") {
          checkForNewCaptions();
        }
      }
    });

    captionObserver.observe(target, {
      childList: true,
      subtree: true,
      characterData: true,
    });

    // Если нашли контейнер — уведомляем
    if (container) {
      dispatchEvent("livecaptions-status", {
        status: "active",
        message: `${PLATFORMS[platform].name}: субтитры обнаружены`,
      });
    }
  }

  function checkForNewCaptions() {
    if (!active || !platform) return;

    const cfg = PLATFORMS[platform];
    let captionText = "";
    let speakerName = "";

    // Извлекаем текст субтитров
    for (const sel of cfg.captionSelectors) {
      const els = document.querySelectorAll(sel);
      if (els.length > 0) {
        // Берём последний (самый новый) элемент субтитров
        const lastEl = els[els.length - 1];
        captionText = lastEl.textContent.trim();
        if (captionText) break;
      }
    }

    if (!captionText || captionText.length < 2) return;

    // Извлекаем имя спикера (если есть)
    for (const sel of cfg.speakerSelector) {
      const el = document.querySelector(sel);
      if (el) {
        speakerName = el.textContent.trim();
        if (speakerName) break;
      }
    }

    // Дедупликация — не переводить одно и то же
    if (captionText === lastCaptionText) return;

    // Дебаунс — подождать, пока фраза «стабилизируется»
    // (в live captions текст появляется по частям)
    if (captionDebounceTimer) clearTimeout(captionDebounceTimer);

    captionDebounceTimer = setTimeout(() => {
      // Перечитываем текст после дебаунса
      let stableText = "";
      for (const sel of cfg.captionSelectors) {
        const els = document.querySelectorAll(sel);
        if (els.length > 0) {
          stableText = els[els.length - 1].textContent.trim();
          if (stableText) break;
        }
      }

      if (stableText && stableText.length >= 2 && stableText !== lastCaptionText) {
        lastCaptionText = stableText;
        lastCaptionTime = Date.now();
        processCaptionLine(stableText, speakerName);
      }
    }, 600); // 600мс дебаунс — баланс между задержкой и стабильностью
  }

  // ─── Конвейер: перевод + озвучка ──────────────────────────────

  async function processCaptionLine(text, speaker) {
    if (!active) return;

    // Показываем оригинал в UI
    dispatchEvent("livecaptions-cue", {
      original: speaker ? `${speaker}: ${text}` : text,
      translated: "",
      phase: "translating",
    });

    // Переводим
    let translated = text;
    try {
      const result = await chrome.runtime.sendMessage({
        action: "translate",
        text,
        targetLang: settings.targetLang,
      });

      if (result && result.error) {
        translated = `[ошибка: ${result.error}]`;
      } else if (result.isError) {
        translated = result.translatedText; // Содержит текст ошибки, напр. [нет API ключа DeepL]
      } else {
        translated = result.translatedText;
      }
    } catch (err) {
      translated = `[ошибка сети: ${err.message}]`;
    }

    if (!active) return;

    translatedCount++;

    // Показываем перевод в UI
    dispatchEvent("livecaptions-cue", {
      original: speaker ? `${speaker}: ${text}` : text,
      translated: translated,
      phase: "translated",
    });

    dispatchEvent("livecaptions-status", {
      status: "active",
      message: `Переведено: ${translatedCount}`,
    });
  }

  // ─── Events ───────────────────────────────────────────────────

  function dispatchEvent(name, detail) {
    window.dispatchEvent(new CustomEvent(name, { detail }));
  }

  // ─── Публичный API ────────────────────────────────────────────

  window.__lingvoosLiveCaptionsAPI = {
    start,
    stop,
    isActive: () => active,
    getPlatform: () => platform,
    detectPlatform,
    updateSettings: (newSettings) => Object.assign(settings, newSettings),
  };
})();
