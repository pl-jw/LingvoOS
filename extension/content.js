/**
 * LingvoOS — Content Script
 *
 * Инжектируется на каждую страницу. Ответственность:
 * 1. Слушает mouseup → если есть выделенный текст, показывает иконку-триггер
 * 2. По клику на триггер (или по сообщению от background) — показывает popup
 * 3. Popup отображается через Shadow DOM (изоляция стилей от страницы)
 * 4. TTS через Web Speech API
 * 5. Перетаскивание popup'а
 */

(function () {
  "use strict";

  // Защита от повторной инъекции
  if (window.__lingvoosInjected) return;
  window.__lingvoosInjected = true;

  // ─── Константы ──────────────────────────────────────────────────

  const LOADING_WORDS = {
    RU: "переводим",
    DE: "übersetze",
    FR: "traduction",
    ES: "traduciendo",
    "EN-GB": "translating",
    HE: "מתרגם",
  };

  // ─── Shadow DOM host ────────────────────────────────────────────

  let hostEl = null;
  let shadow = null;
  let triggerEl = null;
  let popupEl = null;
  let currentTheme = "dark";
  let isPopupVisible = false;
  let isDragging = false;
  let dragOffset = { x: 0, y: 0 };
  let closeTimer = null;

  function ensureHost() {
    if (hostEl) return;

    hostEl = document.createElement("lingvoos-host");
    hostEl.style.cssText =
      "position:fixed;top:0;left:0;width:0;height:0;z-index:2147483647;pointer-events:none;";
    document.documentElement.appendChild(hostEl);

    shadow = hostEl.attachShadow({ mode: "closed" });

    // Подключаем стили
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = chrome.runtime.getURL("styles/content.css");
    shadow.appendChild(link);

    // Тема
    applyTheme(currentTheme);
  }

  function applyTheme(theme) {
    let resolved = theme;
    if (theme === "auto") {
      resolved = window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";
    }
    currentTheme = theme;
    if (hostEl) {
      hostEl.classList.remove("theme-dark", "theme-light");
      hostEl.classList.add(`theme-${resolved}`);
    }
  }

  // Загружаем тему из настроек
  chrome.runtime.sendMessage({ action: "getSettings" }).then((settings) => {
    if (settings && settings.theme) {
      applyTheme(settings.theme);
    }
  }).catch(() => {});

  // Слушаем изменения настроек
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.settings && changes.settings.newValue) {
      const newTheme = changes.settings.newValue.theme;
      if (newTheme && newTheme !== currentTheme) {
        applyTheme(newTheme);
      }
    }
  });

  // ─── Триггер (иконка рядом с выделением) ────────────────────────

  function showTrigger(x, y) {
    ensureHost();

    if (!triggerEl) {
      triggerEl = document.createElement("button");
      triggerEl.className = "lingvoos-trigger";
      triggerEl.textContent = "L";
      triggerEl.style.pointerEvents = "auto";
      triggerEl.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const selectedText = window.getSelection()?.toString().trim();
        if (selectedText) {
          translateAndShow(selectedText, x, y);
        }
        hideTrigger();
      });
      shadow.appendChild(triggerEl);
    }

    // Позиционирование
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    let posX = x + 8;
    let posY = y - 36;
    if (posX + 32 > vw) posX = x - 36;
    if (posY < 4) posY = y + 12;
    if (posY + 28 > vh) posY = vh - 32;

    triggerEl.style.left = `${posX}px`;
    triggerEl.style.top = `${posY}px`;

    // Анимация появления
    requestAnimationFrame(() => {
      triggerEl.classList.add("visible");
    });
  }

  function hideTrigger() {
    if (triggerEl) {
      triggerEl.classList.remove("visible");
    }
  }

  // ─── Popup ──────────────────────────────────────────────────────

  function createPopup() {
    ensureHost();

    if (popupEl) {
      popupEl.remove();
    }

    popupEl = document.createElement("div");
    popupEl.className = "lingvoos-popup";
    popupEl.style.pointerEvents = "auto";

    popupEl.innerHTML = `
      <div class="popup-top popup-drag-handle">
        <span class="popup-original">—</span>
        <button class="popup-btn-icon popup-btn-dict" title="В словарь">📖</button>
        <button class="popup-btn-icon popup-btn-close" title="Закрыть">×</button>
      </div>
      <div class="popup-separator"></div>
      <div class="popup-translation">—</div>
      <div class="popup-separator"></div>
      <div class="popup-bottom">
        <span class="popup-ipa" style="display:none"></span>
        <button class="popup-btn popup-btn-src" style="display:none">▶ EN</button>
        <button class="popup-btn popup-btn-tgt" style="display:none">▶ RU</button>
        <button class="popup-btn popup-btn-copy" style="display:none">⎘ Копировать</button>
      </div>
    `;

    // Закрытие
    popupEl.querySelector(".popup-btn-close").addEventListener("click", () => {
      hidePopup();
    });

    // Копирование
    popupEl.querySelector(".popup-btn-copy").addEventListener("click", () => {
      const btn = popupEl.querySelector(".popup-btn-copy");
      const text = popupEl.querySelector(".popup-translation").textContent;
      navigator.clipboard.writeText(text).then(() => {
        btn.textContent = "✓ Скопировано";
        btn.disabled = true;
        setTimeout(() => {
          btn.textContent = "⎘ Копировать";
          btn.disabled = false;
        }, 1500);
      });
    });

    // TTS src
    popupEl.querySelector(".popup-btn-src").addEventListener("click", function () {
      const text = this.dataset.text;
      const lang = this.dataset.lang;
      if (text) speakText(text, lang, this);
    });

    // TTS tgt
    popupEl.querySelector(".popup-btn-tgt").addEventListener("click", function () {
      const text = this.dataset.text;
      const lang = this.dataset.lang;
      if (text) speakText(text, lang, this);
    });

    // В словарь
    popupEl.querySelector(".popup-btn-dict").addEventListener("click", function () {
      handleDictClick(this);
    });

    // Drag
    setupDrag(popupEl);

    shadow.appendChild(popupEl);
    return popupEl;
  }

  function showPopup(x, y) {
    if (!popupEl) createPopup();

    // Позиционирование
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const pw = 400; // approximate width
    const ph = 180; // approximate height

    let posX = x;
    let posY = y - ph - 12;

    // Не выходим за viewport
    if (posX + pw > vw) posX = vw - pw - 16;
    if (posX < 8) posX = 8;
    if (posY < 8) posY = y + 24;
    if (posY + ph > vh) posY = vh - ph - 8;

    popupEl.style.left = `${posX}px`;
    popupEl.style.top = `${posY}px`;

    requestAnimationFrame(() => {
      popupEl.classList.add("visible");
    });
    isPopupVisible = true;
  }

  function hidePopup() {
    if (popupEl) {
      popupEl.classList.remove("visible");
      speechSynthesis.cancel();
    }
    isPopupVisible = false;
    if (closeTimer) {
      clearTimeout(closeTimer);
      closeTimer = null;
    }
  }

  // ─── Перевод и отображение ─────────────────────────────────────

  let currentGen = 0;

  async function translateAndShow(text, x, y) {
    currentGen++;
    const gen = currentGen;

    // Получаем настройки
    let settings;
    try {
      settings = await chrome.runtime.sendMessage({ action: "getSettings" });
    } catch {
      settings = { targetLang: "RU" };
    }

    const popup = createPopup();

    // Показываем загрузку
    const loadingWord =
      LOADING_WORDS[settings.targetLang] || "translating";
    const preview = text.length > 120 ? text.slice(0, 117) + "…" : text;

    popup.querySelector(".popup-original").textContent = preview;
    popup.querySelector(".popup-translation").innerHTML = `<span class="popup-loading">${loadingWord}<span class="loading-dots"></span></span>`;
    popup.querySelector(".popup-ipa").style.display = "none";
    popup.querySelector(".popup-btn-src").style.display = "none";
    popup.querySelector(".popup-btn-tgt").style.display = "none";
    popup.querySelector(".popup-btn-copy").style.display = "none";
    popup.querySelector(".popup-btn-dict").classList.remove("in-dict");
    popup.querySelector(".popup-btn-dict").title = "В словарь";

    // Сохраняем текст и язык для dict
    popup.dataset.originalText = text;
    popup.dataset.targetLang = settings.targetLang;

    showPopup(x, y);

    // Запрос перевода
    try {
      const result = await chrome.runtime.sendMessage({
        action: "translate",
        text,
        targetLang: settings.targetLang,
      });

      if (gen !== currentGen) return; // устаревший запрос

      // Показываем перевод
      popup.querySelector(".popup-translation").textContent =
        result.translatedText;

      if (!result.isError) {
        // Кнопка копирования
        popup.querySelector(".popup-btn-copy").style.display = "";

        // IPA
        if (result.ipa) {
          popup.querySelector(".popup-ipa").textContent = result.ipa;
          popup.querySelector(".popup-ipa").style.display = "";
        }

        // TTS кнопки
        const srcLang = result.sourceLang || "EN";
        const btnSrc = popup.querySelector(".popup-btn-src");
        btnSrc.textContent = `▶ ${srcLang.split("-")[0]}`;
        btnSrc.dataset.text = text;
        btnSrc.dataset.lang = langToTTS(srcLang);
        btnSrc.style.display = "";

        const btnTgt = popup.querySelector(".popup-btn-tgt");
        btnTgt.textContent = `▶ ${settings.targetLang}`;
        btnTgt.dataset.text = result.translatedText;
        btnTgt.dataset.lang = langToTTS(settings.targetLang);
        btnTgt.style.display = "";

        // Сохраняем данные для словаря
        popup.dataset.translatedText = result.translatedText;
        popup.dataset.sourceLang = result.sourceLang;

        // Проверяем, есть ли слово в словаре
        try {
          const dictResult = await chrome.runtime.sendMessage({
            action: "dictContains",
            word: text,
            targetLang: settings.targetLang,
          });
          if (dictResult.contains) {
            popup.querySelector(".popup-btn-dict").classList.add("in-dict");
            popup.querySelector(".popup-btn-dict").title = "Уже в словаре";
          }
        } catch { /* ignore */ }

        // Автозакрытие
        if (settings.popupCloseTimeout > 0) {
          closeTimer = setTimeout(() => hidePopup(), settings.popupCloseTimeout * 1000);
        }
      }
    } catch (err) {
      if (gen !== currentGen) return;
      popup.querySelector(".popup-translation").textContent =
        `[ошибка: ${err.message}]`;
    }
  }

  // ─── Словарь ───────────────────────────────────────────────────

  async function handleDictClick(btn) {
    if (!popupEl) return;

    const word = popupEl.dataset.originalText;
    const translation = popupEl.dataset.translatedText;
    const targetLang = popupEl.dataset.targetLang;
    const sourceLang = popupEl.dataset.sourceLang;

    if (!word || !translation) return;

    if (btn.classList.contains("in-dict")) {
      // Удалить из словаря
      try {
        await chrome.runtime.sendMessage({
          action: "removeFromDict",
          word,
          targetLang,
        });
        btn.classList.remove("in-dict");
        btn.title = "В словарь";
      } catch { /* ignore */ }
    } else {
      // Добавить в словарь
      try {
        await chrome.runtime.sendMessage({
          action: "addToDict",
          entry: { word, translation, sourceLang, targetLang },
        });
        btn.classList.add("in-dict");
        btn.title = "Уже в словаре";
      } catch { /* ignore */ }
    }
  }

  // ─── TTS (Web Speech API) ─────────────────────────────────────

  const LANG_TTS_MAP = {
    EN: "en-US", "EN-GB": "en-GB", "EN-US": "en-US",
    RU: "ru-RU",
    DE: "de-DE",
    FR: "fr-FR",
    ES: "es-ES",
    HE: "he-IL",
    IT: "it-IT",
    PT: "pt-PT",
    NL: "nl-NL",
    PL: "pl-PL",
    UK: "uk-UA",
    TR: "tr-TR",
    JA: "ja-JP",
    ZH: "zh-CN",
    KO: "ko-KR",
    AR: "ar-SA",
  };

  function langToTTS(code) {
    return LANG_TTS_MAP[code.toUpperCase()] || LANG_TTS_MAP[code.split("-")[0].toUpperCase()] || "en-US";
  }

  function speakText(text, lang, btn) {
    speechSynthesis.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = lang || "en-US";
    utterance.rate = 0.95;

    // Подбираем голос
    const voices = speechSynthesis.getVoices();
    const match = voices.find((v) => v.lang.startsWith(lang.split("-")[0]));
    if (match) utterance.voice = match;

    const origText = btn.textContent;
    btn.textContent = origText.replace("▶", "⏸");
    btn.disabled = false;

    utterance.onend = () => {
      btn.textContent = origText;
    };
    utterance.onerror = () => {
      btn.textContent = origText;
    };

    speechSynthesis.speak(utterance);
  }

  // ─── Drag ─────────────────────────────────────────────────────

  function setupDrag(popup) {
    const handle = popup.querySelector(".popup-drag-handle");

    handle.addEventListener("mousedown", (e) => {
      // Не тащим, если кликнули по кнопке
      if (e.target.closest("button")) return;

      isDragging = true;
      const rect = popup.getBoundingClientRect();
      dragOffset.x = e.clientX - rect.left;
      dragOffset.y = e.clientY - rect.top;
      e.preventDefault();
    });

    // Слушаем на document через capturing, чтобы drag работал за пределами shadow
    document.addEventListener("mousemove", (e) => {
      if (!isDragging || !popupEl) return;
      popupEl.style.left = `${e.clientX - dragOffset.x}px`;
      popupEl.style.top = `${e.clientY - dragOffset.y}px`;
    }, true);

    document.addEventListener("mouseup", () => {
      isDragging = false;
    }, true);
  }

  // ─── Обнаружение выделения ────────────────────────────────────

  let selectionTimeout = null;

  document.addEventListener("mouseup", (e) => {
    // Клик внутри нашего popup — игнорируем
    if (e.target.closest?.("lingvoos-host")) return;
    if (hostEl && hostEl.contains(e.target)) return;

    // Задержка, чтобы selection стабилизировался
    if (selectionTimeout) clearTimeout(selectionTimeout);
    selectionTimeout = setTimeout(() => {
      const sel = window.getSelection();
      const text = sel?.toString().trim();

      if (text && text.length >= 2) {
        showTrigger(e.clientX, e.clientY);
      } else {
        hideTrigger();
        // Если кликнули вне popup и нет выделения — закрываем popup
        if (isPopupVisible && !isDragging) {
          hidePopup();
        }
      }
    }, 150);
  });

  // Закрытие при скроллинге
  document.addEventListener("scroll", () => {
    hideTrigger();
  }, { passive: true });

  // Escape закрывает popup
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hideTrigger();
      hidePopup();
    }
  });

  // ─── Перевод всей страницы ────────────────────────────────────

  const SKIP_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "KBD", "SAMP",
    "INPUT", "TEXTAREA", "SELECT", "OPTION", "IFRAME", "OBJECT",
    "EMBED", "MATH", "SVG", "CANVAS", "HEAD", "META", "LINK", "TITLE",
  ]);

  let pageTranslated = false;
  const originalTexts = new Map(); // WeakMap не нужен — нам нужна итерация

  function collectTextNodes() {
    const nodes = [];
    const walker = document.createTreeWalker(
      document.body,
      NodeFilter.SHOW_TEXT,
      {
        acceptNode(node) {
          const p = node.parentElement;
          if (!p) return NodeFilter.FILTER_REJECT;
          if (SKIP_TAGS.has(p.tagName)) return NodeFilter.FILTER_REJECT;
          if (p.closest("script,style,noscript,code,pre,[contenteditable]"))
            return NodeFilter.FILTER_REJECT;
          const text = node.textContent.trim();
          if (!text || text.length < 2) return NodeFilter.FILTER_SKIP;
          return NodeFilter.FILTER_ACCEPT;
        },
      }
    );
    let n;
    while ((n = walker.nextNode())) nodes.push(n);
    return nodes;
  }

  async function translatePage(targetLang) {
    if (pageTranslated) return;
    const nodes = collectTextNodes();
    if (!nodes.length) return;

    // Сохраняем оригиналы
    originalTexts.clear();
    for (const n of nodes) originalTexts.set(n, n.textContent);

    // Батчи: ≤50 строк и ≤4000 символов каждый (DeepL лимиты)
    const batches = [];
    let cur = [], curLen = 0;
    for (const n of nodes) {
      const t = n.textContent;
      if (cur.length >= 50 || curLen + t.length > 4000) {
        if (cur.length) batches.push(cur);
        cur = []; curLen = 0;
      }
      cur.push(n); curLen += t.length;
    }
    if (cur.length) batches.push(cur);

    for (const batch of batches) {
      try {
        const res = await chrome.runtime.sendMessage({
          action: "translateBatch",
          texts: batch.map((n) => n.textContent),
          targetLang,
        });
        if (res && res.translations) {
          batch.forEach((n, i) => {
            if (res.translations[i]) n.textContent = res.translations[i];
          });
        }
      } catch { /* пропускаем батч */ }
    }
    pageTranslated = true;
  }

  function restorePage() {
    for (const [n, text] of originalTexts) n.textContent = text;
    originalTexts.clear();
    pageTranslated = false;
  }

  // Слушаем команды от popup
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.action === "translatePage") {
      translatePage(msg.targetLang)
        .then(() => sendResponse({ ok: true }))
        .catch(() => sendResponse({ ok: false }));
      return true; // async
    }
    if (msg.action === "restorePage") {
      restorePage();
      sendResponse({ ok: true });
    }
    if (msg.action === "getPageTranslateState") {
      sendResponse({ pageTranslated });
    }
  });

  // ─── Сообщения от background (контекстное меню) ───────────────

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.action === "translateSelection") {
      const sel = window.getSelection();
      const text = msg.text || sel?.toString().trim();
      if (text) {
        // Позиция — центр viewport, если нет выделения
        let x = window.innerWidth / 2 - 200;
        let y = window.innerHeight / 2 - 100;

        if (sel && sel.rangeCount > 0) {
          const rect = sel.getRangeAt(0).getBoundingClientRect();
          x = rect.left;
          y = rect.top;
        }

        translateAndShow(text, x, y);
      }
    }
  });

  // ─── Закадровый перевод видео ─────────────────────────────────

  let voiceoverInjected = false;
  let voiceoverBtn = null;
  let trackedVideos = new WeakSet();

  // Scripts are now injected via manifest.json

  /**
   * Показывает кнопку «🎙 Перевод» рядом с видеоплеером.
   */
  function showVoiceoverButton(video) {
    if (trackedVideos.has(video)) return;
    trackedVideos.add(video);

    ensureHost();

    const btn = document.createElement("button");
    btn.className = "lingvoos-voiceover-btn";
    btn.innerHTML = "🎙 <span>Перевод</span>";
    btn.style.pointerEvents = "auto";

    let isActive = false;

    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();

      // Modules are injected via manifest, no need to wait

      const api = window.__lingvoosVoiceoverAPI;
      const overlayAPI = window.__lingvoosOverlayAPI;

      if (!api) {
        console.warn("[LingvoOS] Voiceover API not ready");
        return;
      }

      if (isActive) {
        api.stop();
        if (overlayAPI) overlayAPI.remove();
        btn.innerHTML = "🎙 <span>Перевод</span>";
        btn.classList.remove("active");
        isActive = false;
      } else {
        if (overlayAPI) overlayAPI.create(video);
        api.start(video);
        btn.innerHTML = "⏹ <span>Стоп</span>";
        btn.classList.add("active");
        isActive = true;
      }
    });

    shadow.appendChild(btn);
    voiceoverBtn = btn;

    // Позиционирование: привязка к видео
    function positionBtn() {
      const rect = video.getBoundingClientRect();
      if (rect.width < 200 || rect.height < 100) {
        btn.style.display = "none";
        return;
      }
      btn.style.display = "";
      btn.style.left = `${rect.left + 12}px`;
      btn.style.top = `${rect.top + 12}px`;
    }

    positionBtn();

    // Обновляем позицию при скроллинге/ресайзе
    const observer = new ResizeObserver(positionBtn);
    observer.observe(video);
    document.addEventListener("scroll", positionBtn, { passive: true });
    window.addEventListener("resize", positionBtn, { passive: true });

    // Слушаем событие остановки озвучки
    window.addEventListener("voiceover-status", (ev) => {
      if (ev.detail.status === "stopped") {
        btn.innerHTML = "🎙 <span>Перевод</span>";
        btn.classList.remove("active");
        isActive = false;
      }
    });
  }

  /**
   * Сканирует страницу на наличие видеоплееров.
   */
  function scanForVideos() {
    const videos = document.querySelectorAll("video");
    for (const video of videos) {
      // Только достаточно большие видео (не иконки/превью)
      if (video.videoWidth > 0 && video.videoWidth < 200) continue;
      const rect = video.getBoundingClientRect();
      if (rect.width >= 300 && rect.height >= 150) {
        showVoiceoverButton(video);
      }
    }
  }

  // Сканируем при загрузке
  scanForVideos();

  // Наблюдаем за появлением новых видео
  const videoObserver = new MutationObserver(() => {
    scanForVideos();
  });
  videoObserver.observe(document.body || document.documentElement, {
    childList: true,
    subtree: true,
  });

  // Повторное сканирование через 2 секунды (для SPA)
  setTimeout(scanForVideos, 2000);
  setTimeout(scanForVideos, 5000);

  // ─── Живые субтитры (Teams / Zoom / Meet) ────────────────────

  const MEETING_PLATFORMS = {
    teams: {
      detect: () =>
        location.hostname.includes("teams.microsoft.com") ||
        location.hostname.includes("teams.live.com"),
      name: "Microsoft Teams",
      icon: "📞",
    },
    zoom: {
      detect: () =>
        location.hostname.includes("zoom.us") ||
        location.hostname.includes("zoomgov.com"),
      name: "Zoom",
      icon: "📹",
    },
    meet: {
      detect: () => location.hostname.includes("meet.google.com"),
      name: "Google Meet",
      icon: "🎥",
    },
  };

  let liveCaptionsInjected = false;
  let liveCaptionsBtn = null;
  let meetingDetected = false;

  function detectMeetingPlatform() {
    for (const [id, p] of Object.entries(MEETING_PLATFORMS)) {
      if (p.detect()) return { id, ...p };
    }
    return null;
  }

  // Scripts are now injected via manifest.json

  function showLiveCaptionsButton(platform) {
    if (meetingDetected) return;
    meetingDetected = true;

    ensureHost();

    const btn = document.createElement("button");
    btn.className = "lingvoos-voiceover-btn lingvoos-meeting-btn";
    btn.innerHTML = `${platform.icon} <span>Перевод звонка</span>`;
    btn.style.pointerEvents = "auto";
    btn.style.position = "fixed";
    btn.style.top = "12px";
    btn.style.left = "50%";
    btn.style.transform = "translateX(-50%)";

    let isActive = false;

    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();

      // Modules are injected via manifest, no need to wait

      const api = window.__lingvoosLiveCaptionsAPI;
      const overlayAPI = window.__lingvoosLcOverlayAPI;

      if (!api) {
        console.warn("[LingvoOS] Live captions API not ready");
        return;
      }

      if (isActive) {
        api.stop();
        if (overlayAPI) overlayAPI.remove();
        btn.innerHTML = `${platform.icon} <span>Перевод звонка</span>`;
        btn.classList.remove("active");
        isActive = false;
      } else {
        if (overlayAPI) overlayAPI.create(platform.name);
        api.start();
        btn.innerHTML = `⏹ <span>Остановить</span>`;
        btn.classList.add("active");
        isActive = true;
      }
    });

    shadow.appendChild(btn);
    liveCaptionsBtn = btn;

    // Слушаем остановку
    window.addEventListener("livecaptions-status", (ev) => {
      if (ev.detail.status === "stopped") {
        btn.innerHTML = `${platform.icon} <span>Перевод звонка</span>`;
        btn.classList.remove("active");
        isActive = false;
      }
    });
  }

  // Проверяем, находимся ли мы на платформе для звонков
  function checkForMeeting() {
    const platform = detectMeetingPlatform();
    if (platform) {
      showLiveCaptionsButton(platform);
    }
  }

  checkForMeeting();
  // Повторные проверки для SPA-навигации
  setTimeout(checkForMeeting, 3000);
  setTimeout(checkForMeeting, 8000);

  // Слушаем навигацию (SPA)
  let lastHref = location.href;
  const navCheckInterval = setInterval(() => {
    if (location.href !== lastHref) {
      lastHref = location.href;
      meetingDetected = false;
      checkForMeeting();
    }
  }, 2000);
})();
