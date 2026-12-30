/**
 * LingvoOS — Voiceover Overlay UI (Language Reactor Style)
 *
 * Панель управления закадровым переводом и изучения языков по видео.
 * - Двойные интерактивные субтитры (Оригинал + Перевод)
 * - Клик по слову в оригинале -> Попап перевода + Сохранение в словарь 📖 + IPA
 * - Боковая панель со списком всех субтитров (стенограмма)
 * - Автопауза после каждой реплики
 * - Навигация с клавиатуры: A (назад), S (повтор), D (вперед), P (автопауза)
 */

(function () {
  "use strict";

  if (window.__lingvoosOverlay) return;
  window.__lingvoosOverlay = true;

  let overlayHost = null;
  let overlayShadow = null;
  let panelEl = null;
  let subtitleEl = null;
  let wordPopupEl = null;
  let transcriptSideEl = null;
  let statusEl = null;
  let overlayVideo = null;
  let hostObserver = null;
  let isExpanded = false;
  let isTranscriptOpen = false;
  let subtitlesEnabled = true;

  let currentSettings = {};
  let voicesList = {};
  let voiceDefaults = {};

  // ─── Создание оверлея ─────────────────────────────────────────

  function createOverlay(videoEl) {
    if (overlayHost) removeOverlay();

    overlayHost = document.createElement("lingvoos-voiceover-overlay");
    overlayHost.style.cssText =
      "position:absolute;top:0;left:0;width:100%;height:100%;" +
      "pointer-events:none;z-index:2147483645;";

    const container = videoEl.closest(
      ".video-player, .html5-video-container, [class*='player'], " +
      "[class*='Player'], [class*='video-container'], [class*='Video']"
    ) || videoEl.parentElement;

    if (container) {
      const style = getComputedStyle(container);
      if (style.position === "static") {
        container.style.position = "relative";
      }
      container.appendChild(overlayHost);
    } else {
      document.body.appendChild(overlayHost);
    }

    overlayShadow = overlayHost.attachShadow({ mode: "closed" });

    const styleEl = document.createElement("style");
    styleEl.textContent = getOverlayCSS();
    overlayShadow.appendChild(styleEl);

    // 1. Нижняя панель управления плеером
    panelEl = document.createElement("div");
    panelEl.className = "vo-panel";
    panelEl.innerHTML = buildPanelHTML();
    overlayShadow.appendChild(panelEl);

    // 2. Блок Двойных Интерактивных Субтитров (по центру внизу)
    subtitleEl = document.createElement("div");
    subtitleEl.className = "vo-subtitle-container";
    subtitleEl.innerHTML = `
      <div class="vo-sub-orig"></div>
      <div class="vo-sub-trans"></div>
    `;
    overlayShadow.appendChild(subtitleEl);
    applySubtitlePosition();
    applyOriginalVisibility();

    // 3. Попап кликнутого слова (словарная карточка прямо поверх субтитра)
    wordPopupEl = document.createElement("div");
    wordPopupEl.className = "vo-word-popup";
    wordPopupEl.style.display = "none";
    overlayShadow.appendChild(wordPopupEl);

    // 4. Боковая панель стенограммы субтитров (справа)
    transcriptSideEl = document.createElement("div");
    transcriptSideEl.className = "vo-transcript-side";
    transcriptSideEl.style.display = "none";
    transcriptSideEl.innerHTML = `
      <div class="vo-ts-header">
        <span>📜 Стенограмма субтитров</span>
        <button class="vo-ts-close">×</button>
      </div>
      <div class="vo-ts-list"></div>
    `;
    overlayShadow.appendChild(transcriptSideEl);

    // 5. Статус
    statusEl = document.createElement("div");
    statusEl.className = "vo-status";
    overlayShadow.appendChild(statusEl);

    setupPanelEvents(videoEl);
    setupWordInteraction(videoEl);
    setupDragging();
    setupTranscriptEvents(videoEl);
    loadVoices();

    overlayVideo = videoEl;
    fitHostToVideo();
    hostObserver = new ResizeObserver(fitHostToVideo);
    hostObserver.observe(videoEl);
    if (overlayHost.parentElement) hostObserver.observe(overlayHost.parentElement);
  }

  /**
   * Рамка оверлея — по самому видео, а не по обёртке плеера: обёртка бывает
   * короче видео (stream.jw.org), и панель «внизу обёртки» висела посреди кадра.
   * Размер видео меняется (окно, весь экран) — рамку пересчитывает ResizeObserver.
   */
  function fitHostToVideo() {
    if (!overlayHost || !overlayVideo) return;
    const parent = overlayHost.parentElement;
    const video = overlayVideo.getBoundingClientRect();
    if (!parent || !video.width || !video.height) return;   // видео ещё не разложено — рамка во всю обёртку
    const box = window.LingvoSubPos.hostBox(video, parent.getBoundingClientRect(), parent);
    Object.assign(overlayHost.style, {
      left: `${box.left}px`,
      top: `${box.top}px`,
      width: `${box.width}px`,
      height: `${box.height}px`,
    });
  }

  function removeOverlay() {
    if (hostObserver) hostObserver.disconnect();
    hostObserver = null;
    overlayVideo = null;
    if (overlayHost) {
      overlayHost.remove();
      overlayHost = null;
      overlayShadow = null;
      panelEl = null;
      subtitleEl = null;
      wordPopupEl = null;
      transcriptSideEl = null;
      statusEl = null;
    }
  }

  // ─── HTML ─────────────────────────────────────────────────────

  function buildPanelHTML() {
    return `
      <div class="vo-panel-row vo-panel-main">
        <span class="vo-grip" title="Перетащить меню. Двойной щелчок — вернуть в правый нижний угол">⠿</span>

        <button class="vo-btn vo-btn-toggle" title="Включить/выключить закадровый перевод">
          <span class="vo-icon">🎙</span>
          <span class="vo-label">Перевод</span>
        </button>

        <div class="vo-nav-group">
          <button class="vo-btn vo-btn-nav vo-btn-prev" title="Предыдущий субтитр (Клавиша A)">⏮ A</button>
          <button class="vo-btn vo-btn-nav vo-btn-repeat" title="Повторить текущий (Клавиша S)">🔁 S</button>
          <button class="vo-btn vo-btn-nav vo-btn-next" title="Следующий субтитр (Клавиша D)">⏭ D</button>
        </div>

        <button class="vo-btn vo-btn-autopause" title="Автопауза после каждой реплики (Клавиша P)">
          <span>⏸</span> <span class="vo-ap-lbl">Автопауза</span>
        </button>

        <button class="vo-btn vo-btn-subs active" title="Показать/скрыть субтитры поверх видео">
          <span>💬 Субтитры</span>
        </button>

        <div class="vo-nav-group">
          <button class="vo-btn vo-btn-nav vo-btn-font-down" title="Уменьшить шрифт перевода">A−</button>
          <button class="vo-btn vo-btn-nav vo-btn-font-up" title="Увеличить шрифт перевода">A+</button>
        </div>

        <button class="vo-btn vo-btn-subsonly" title="Только субтитры: речь распознаётся и переводится, но голос не звучит — оригинал слышно как обычно">
          <span>📝 Без голоса</span>
        </button>

        <button class="vo-btn vo-btn-transcript" title="Открыть список всех субтитров">
          <span>📜 Стенограмма</span>
        </button>

        <button class="vo-btn vo-btn-expand" title="Голос озвучки, громкость перевода и оригинала, размер субтитров">
          <span>⚙ Голос и громкость</span>
        </button>

        <button class="vo-btn vo-btn-collapse" title="Скрыть меню">✕</button>
      </div>

      <div class="vo-panel-expanded" style="display:none">
        <div class="vo-setting">
          <label>Голос озвучки</label>
          <select class="vo-select vo-voice-select"></select>
        </div>
        <label class="vo-check">
          <input type="checkbox" class="vo-show-orig"> Показывать оригинал над переводом
        </label>
        <div class="vo-setting">
          <label>Размер оригинала</label>
          <input type="range" class="vo-range vo-orig-size" min="60" max="400" step="5" value="100">
          <span class="vo-range-val vo-orig-size-val">100%</span>
        </div>
        <div class="vo-setting">
          <label>Размер перевода</label>
          <input type="range" class="vo-range vo-trans-size" min="60" max="400" step="5" value="100">
          <span class="vo-range-val vo-trans-size-val">100%</span>
        </div>
        <div class="vo-setting">
          <label>Громкость перевода</label>
          <input type="range" class="vo-range vo-vol-translation" min="0" max="100" value="85">
          <span class="vo-range-val vo-vol-translation-val">85%</span>
        </div>
        <div class="vo-setting">
          <label>Громкость оригинала</label>
          <input type="range" class="vo-range vo-vol-original" min="0" max="100" value="15">
          <span class="vo-range-val vo-vol-original-val">15%</span>
        </div>
      </div>
    `;
  }

  // ─── События панели ───────────────────────────────────────────

  function setupPanelEvents(videoEl) {
    panelEl.style.pointerEvents = "auto";
    transcriptSideEl.style.pointerEvents = "auto";
    wordPopupEl.style.pointerEvents = "auto";

    const btnToggle = panelEl.querySelector(".vo-btn-toggle");
    const btnPrev = panelEl.querySelector(".vo-btn-prev");
    const btnRepeat = panelEl.querySelector(".vo-btn-repeat");
    const btnNext = panelEl.querySelector(".vo-btn-next");
    const btnAutoPause = panelEl.querySelector(".vo-btn-autopause");
    const btnTranscript = panelEl.querySelector(".vo-btn-transcript");
    const btnExpand = panelEl.querySelector(".vo-btn-expand");
    const expandedPanel = panelEl.querySelector(".vo-panel-expanded");
    const volTranslation = panelEl.querySelector(".vo-vol-translation");
    const volOriginal = panelEl.querySelector(".vo-vol-original");
    const volTranslationVal = panelEl.querySelector(".vo-vol-translation-val");
    const volOriginalVal = panelEl.querySelector(".vo-vol-original-val");
    const voiceSelect = panelEl.querySelector(".vo-voice-select");
    const origSizeSlider = panelEl.querySelector(".vo-orig-size");
    const transSizeSlider = panelEl.querySelector(".vo-trans-size");
    const origSizeVal = panelEl.querySelector(".vo-orig-size-val");
    const transSizeVal = panelEl.querySelector(".vo-trans-size-val");
    const btnSubs = panelEl.querySelector(".vo-btn-subs");

    btnToggle.addEventListener("click", () => {
      const api = window.__lingvoosVoiceoverAPI;
      if (!api) return;
      if (api.isActive()) {
        api.stop();
        btnToggle.classList.remove("active");
        btnToggle.querySelector(".vo-label").textContent = "Перевод";
      } else {
        api.start(videoEl);
        btnToggle.classList.add("active");
        btnToggle.querySelector(".vo-label").textContent = "Стоп";
      }
    });

    btnPrev.addEventListener("click", () => {
      window.__lingvoosVoiceoverAPI?.prevCue();
    });
    btnRepeat.addEventListener("click", () => {
      window.__lingvoosVoiceoverAPI?.repeatCue();
    });
    btnNext.addEventListener("click", () => {
      window.__lingvoosVoiceoverAPI?.nextCue();
    });

    btnAutoPause.addEventListener("click", () => {
      const api = window.__lingvoosVoiceoverAPI;
      if (!api) return;
      const nextState = !api.isAutoPause();
      api.setAutoPause(nextState);
      btnAutoPause.classList.toggle("active", nextState);
    });

    btnTranscript.addEventListener("click", () => {
      isTranscriptOpen = !isTranscriptOpen;
      transcriptSideEl.style.display = isTranscriptOpen ? "flex" : "none";
      btnTranscript.classList.toggle("active", isTranscriptOpen);
      if (isTranscriptOpen) {
        renderTranscriptList(videoEl);
      }
    });

    btnExpand.addEventListener("click", () => {
      isExpanded = !isExpanded;
      expandedPanel.style.display = isExpanded ? "flex" : "none";
      btnExpand.classList.toggle("active", isExpanded);
    });

    volTranslation.addEventListener("input", () => {
      const val = volTranslation.value / 100;
      volTranslationVal.textContent = `${volTranslation.value}%`;
      currentSettings.voiceoverVolume = val;
      window.__lingvoosVoiceoverAPI?.setVolumes(val, currentSettings.voiceoverOriginalVolume);
      saveVoiceoverSettings();
    });

    volOriginal.addEventListener("input", () => {
      const val = volOriginal.value / 100;
      volOriginalVal.textContent = `${volOriginal.value}%`;
      currentSettings.voiceoverOriginalVolume = val;
      window.__lingvoosVoiceoverAPI?.setVolumes(currentSettings.voiceoverVolume, val);
      saveVoiceoverSettings();
    });

    voiceSelect.addEventListener("change", () => {
      currentSettings.voiceoverVoice = voiceSelect.value;
      window.__lingvoosVoiceoverAPI?.updateSettings({ voiceoverVoice: voiceSelect.value });
      saveVoiceoverSettings();
    });

    origSizeSlider.addEventListener("input", () => {
      currentSettings.voiceoverOrigScale = (parseInt(origSizeSlider.value, 10) || 100) / 100;
      origSizeVal.textContent = `${origSizeSlider.value}%`;
      applySubtitleScales();
      saveVoiceoverSettings();
    });

    transSizeSlider.addEventListener("input", () => {
      currentSettings.voiceoverTransScale = (parseInt(transSizeSlider.value, 10) || 100) / 100;
      transSizeVal.textContent = `${transSizeSlider.value}%`;
      applySubtitleScales();
      saveVoiceoverSettings();
    });

    // A− / A+ — размер перевода в один клик, не раскрывая настроек. Ползунок
    // двигается вместе (и сам держит границы 60–400 %), сохраняет он же.
    const stepTransSize = (delta) => {
      transSizeSlider.value = (parseInt(transSizeSlider.value, 10) || 100) + delta;
      transSizeSlider.dispatchEvent(new Event("input"));
    };
    panelEl.querySelector(".vo-btn-font-down").addEventListener("click", () => stepTransSize(-20));
    panelEl.querySelector(".vo-btn-font-up").addEventListener("click", () => stepTransSize(20));

    btnSubs.addEventListener("click", () => {
      subtitlesEnabled = !subtitlesEnabled;
      currentSettings.voiceoverSubtitlesEnabled = subtitlesEnabled;
      btnSubs.classList.toggle("active", subtitlesEnabled);
      applySubtitlesVisibility();
      saveVoiceoverSettings();
    });

    const showOrigBox = panelEl.querySelector(".vo-show-orig");
    showOrigBox.addEventListener("change", () => {
      currentSettings.voiceoverShowOriginal = showOrigBox.checked;
      applyOriginalVisibility();
      saveVoiceoverSettings();
    });

    // ✕ сворачивает меню в кнопку «☰ Меню» на том же месте, она разворачивает обратно
    const btnCollapse = panelEl.querySelector(".vo-btn-collapse");
    const applyCollapsed = () => {
      const collapsed = currentSettings.voiceoverPanelCollapsed === true;
      panelEl.classList.toggle("collapsed", collapsed);
      btnCollapse.textContent = collapsed ? "☰ Меню" : "✕";
      btnCollapse.title = collapsed ? "Показать меню" : "Скрыть меню";
    };
    btnCollapse.addEventListener("click", () => {
      currentSettings.voiceoverPanelCollapsed = currentSettings.voiceoverPanelCollapsed !== true;
      applyCollapsed();
      saveVoiceoverSettings();
    });
    applyCollapsed();

    const btnSubsOnly = panelEl.querySelector(".vo-btn-subsonly");
    btnSubsOnly.addEventListener("click", () => {
      const enabled = !btnSubsOnly.classList.contains("active");
      btnSubsOnly.classList.toggle("active", enabled);
      currentSettings.voiceoverSubtitlesOnly = enabled;
      // Переключаем «на ходу»: голос замолкает, оригиналу возвращается громкость
      window.__lingvoosVoiceoverAPI?.setSubtitlesOnly?.(enabled);
    });

    loadSettings().then((s) => {
      currentSettings = s;
      btnSubsOnly.classList.toggle("active", !!s.voiceoverSubtitlesOnly);
      volTranslation.value = Math.round(s.voiceoverVolume * 100);
      volTranslationVal.textContent = `${volTranslation.value}%`;
      volOriginal.value = Math.round(s.voiceoverOriginalVolume * 100);
      volOriginalVal.textContent = `${volOriginal.value}%`;
      origSizeSlider.value = Math.round((s.voiceoverOrigScale || 1) * 100);
      origSizeVal.textContent = `${origSizeSlider.value}%`;
      transSizeSlider.value = Math.round((s.voiceoverTransScale || 1) * 100);
      transSizeVal.textContent = `${transSizeSlider.value}%`;
      applySubtitleScales();
      subtitlesEnabled = s.voiceoverSubtitlesEnabled !== false;
      btnSubs.classList.toggle("active", subtitlesEnabled);
      applySubtitlesVisibility();
      showOrigBox.checked = s.voiceoverShowOriginal === true;
      applyOriginalVisibility();
      applySubtitlePosition();
      applyCollapsed();
      applyPanelPosition();
    });
  }

  /**
   * Масштаб шрифта субтитров — раздельно оригинал и перевод. Кастомные
   * CSS-свойства наследуются в закрытый shadow DOM от host-элемента.
   */
  function applySubtitleScales() {
    if (!overlayHost) return;
    overlayHost.style.setProperty("--vo-sub-scale-orig", currentSettings.voiceoverOrigScale || 1);
    overlayHost.style.setProperty("--vo-sub-scale-trans", currentSettings.voiceoverTransScale || 1);
  }

  /** Прячет/показывает блок субтитров, не трогая озвучку. */
  function applySubtitlesVisibility() {
    if (subtitleEl) subtitleEl.style.display = subtitlesEnabled ? "" : "none";
  }

  /** Строка оригинала над переводом — по умолчанию скрыта, на экране только русский. */
  function applyOriginalVisibility() {
    if (subtitleEl) subtitleEl.classList.toggle("no-orig", currentSettings.voiceoverShowOriginal !== true);
  }

  /** Ставит окно субтитров на запомненное место (без него — по центру внизу). */
  function applySubtitlePosition() {
    if (subtitleEl) Object.assign(subtitleEl.style, window.LingvoSubPos.toStyle(currentSettings.voiceoverSubPos));
  }

  /** Ставит меню на запомненное место (без него — в правый нижний угол видео). */
  function applyPanelPosition() {
    if (!panelEl) return;
    const pos = currentSettings.voiceoverPanelPos;
    if (!pos) {
      Object.assign(panelEl.style, { left: "", top: "", bottom: "", right: "", width: "", maxWidth: "", transform: "" });
      return;
    }
    const { left, top, bottom, maxWidth } = window.LingvoSubPos.toStyle(pos);
    Object.assign(panelEl.style, {
      left, top, bottom, maxWidth,
      right: "auto",
      width: "max-content",   // без этого при left:… меню сжимается до места справа от себя
      transform: "translateX(-50%)",
    });
  }

  // ─── Перетаскивание окна субтитров и меню ────────────────────
  // Окно тянут за любое место, меню — за ручку ⠿. Место запоминается.
  // Двойной щелчок по окну или по ручке возвращает обычное место.

  const DRAG_THRESHOLD_PX = 4;   // сдвиг меньше — это щелчок, а не перетаскивание

  function setupDragging() {
    makeDraggable(subtitleEl, "voiceoverSubPos", applySubtitlePosition, () => true);
    makeDraggable(panelEl, "voiceoverPanelPos", applyPanelPosition, (e) => !!e.target.closest(".vo-grip"));
  }

  function makeDraggable(el, settingKey, applyPosition, canGrab) {
    const P = window.LingvoSubPos;
    let drag = null;
    let suppressClick = false;

    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !canGrab(e)) return;
      const r = el.getBoundingClientRect();
      drag = {
        id: e.pointerId,
        x: e.clientX,
        y: e.clientY,
        box: { left: r.left, top: r.top, width: r.width, height: r.height },
        host: overlayHost.getBoundingClientRect(),   // за время перетаскивания видео не двигается
        moved: false,
      };
    });

    el.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x;
      const dy = e.clientY - drag.y;
      if (!drag.moved) {
        if (Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) return;
        drag.moved = true;
        el.setPointerCapture(e.pointerId);
        el.classList.add("dragging");
      }
      const box = P.clampBox({ ...drag.box, left: drag.box.left + dx, top: drag.box.top + dy }, drag.host);
      currentSettings[settingKey] = P.fromBox(box, drag.host);
      applyPosition();
    });

    const finish = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const moved = drag.moved;
      drag = null;
      if (!moved) return;
      el.classList.remove("dragging");
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 0);   // щелчка может и не быть
      saveVoiceoverSettings();
    };
    el.addEventListener("pointerup", finish);
    el.addEventListener("pointercancel", finish);

    // Отпущенная после перетаскивания кнопка — не щелчок: ни по слову, ни по плееру
    el.addEventListener("click", (e) => {
      if (suppressClick) e.stopImmediatePropagation();
    }, true);

    el.addEventListener("dblclick", (e) => {
      if (!canGrab(e) || e.target.closest(".lr-word")) return;
      e.stopPropagation();   // двойной щелчок по плееру разворачивает его во весь экран
      currentSettings[settingKey] = null;
      applyPosition();
      saveVoiceoverSettings();
    });
  }

  // ─── Интерактивный клик по словам субтитра ───────────────────

  function setupWordInteraction(videoEl) {
    subtitleEl.style.pointerEvents = "auto";

    subtitleEl.addEventListener("click", async (e) => {
      const target = e.target.closest(".lr-word");
      if (!target) return;

      const rawWord = target.dataset.word || target.textContent;
      const cleanWord = rawWord.replace(/[^\w'-]/g, "").trim();
      if (!cleanWord) return;

      // Если кликнули — ставим видео на паузу для удобного изучения
      videoEl.pause();

      wordPopupEl.style.display = "block";
      wordPopupEl.innerHTML = `<div class="vo-wp-loading">Перевод «${cleanWord}»...</div>`;

      try {
        const res = await chrome.runtime.sendMessage({
          action: "translateText",
          text: cleanWord,
          targetLang: currentSettings.targetLang || "RU",
        });

        const translated = res.translatedText || "—";
        const ipaRes = await chrome.runtime.sendMessage({
          action: "fetchIPA",
          text: cleanWord,
        });

        const ipaStr = ipaRes && ipaRes.ipa ? ` → /${ipaRes.ipa.replace(/\//g, "")}/` : "";

        wordPopupEl.innerHTML = `
          <div class="vo-wp-header">
            <b class="vo-wp-orig">${cleanWord}</b>
            <span class="vo-wp-ipa">${escapeHtml(ipaStr)}</span>
            <button class="vo-wp-tts" title="Озвучить слово">🔊</button>
            <button class="vo-wp-close">×</button>
          </div>
          <div class="vo-wp-trans">${escapeHtml(translated)}</div>
          <button class="vo-wp-add" data-word="${cleanWord}" data-trans="${escapeHtml(translated)}">
            + 📖 Сохранить в словарь LingvoOS
          </button>
        `;

        wordPopupEl.querySelector(".vo-wp-close").onclick = () => {
          wordPopupEl.style.display = "none";
        };

        wordPopupEl.querySelector(".vo-wp-tts").onclick = () => {
          chrome.runtime.sendMessage({
            action: "synthesizeSpeech",
            text: cleanWord,
            voice: "en-US-GuyNeural",
          });
        };

        wordPopupEl.querySelector(".vo-wp-add").onclick = async (evt) => {
          const btn = evt.currentTarget;
          await chrome.runtime.sendMessage({
            action: "addToDictionary",
            word: cleanWord,
            translation: translated,
            targetLang: currentSettings.targetLang || "RU",
          });
          btn.textContent = "✓ Добавлено в словарь";
          btn.style.background = "#A6E3A1";
          btn.style.color = "#1E1E2E";
        };
      } catch (err) {
        wordPopupEl.innerHTML = `<div class="vo-wp-err">Ошибка перевода слова</div>`;
      }
    });
  }

  // ─── Боковая стенограмма ───────────────────────────────────────

  function setupTranscriptEvents(videoEl) {
    transcriptSideEl.querySelector(".vo-ts-close").onclick = () => {
      isTranscriptOpen = false;
      transcriptSideEl.style.display = "none";
      panelEl.querySelector(".vo-btn-transcript")?.classList.remove("active");
    };

    transcriptSideEl.addEventListener("click", (e) => {
      const item = e.target.closest(".vo-ts-item");
      if (!item) return;
      const index = parseInt(item.dataset.index);
      if (!isNaN(index)) {
        window.__lingvoosVoiceoverAPI?.seekToCue(index);
      }
    });
  }

  function renderTranscriptList(videoEl) {
    const listEl = transcriptSideEl.querySelector(".vo-ts-list");
    if (!listEl) return;

    const cues = window.__lingvoosVoiceoverAPI?.getTranslatedCues() || [];
    if (cues.length === 0) {
      listEl.innerHTML = `<div class="vo-ts-empty">Субтитры загружаются или не найдены</div>`;
      return;
    }

    const currentCt = videoEl ? videoEl.currentTime : 0;

    let html = "";
    cues.forEach((cue, idx) => {
      const timeStr = formatTime(cue.start);
      const isActive = currentCt >= cue.start && currentCt < cue.end;
      html += `
        <div class="vo-ts-item ${isActive ? "active" : ""}" data-index="${idx}">
          <span class="vo-ts-time">${timeStr}</span>
          <div class="vo-ts-text">
            <div class="vo-ts-orig">${escapeHtml(cue.text)}</div>
            <div class="vo-ts-trans">${escapeHtml(cue.translated)}</div>
          </div>
        </div>
      `;
    });

    listEl.innerHTML = html;
  }

  function formatTime(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s < 10 ? "0" : ""}${s}`;
  }

  function escapeHtml(str) {
    // Кавычки тоже: функция используется внутри HTML-атрибутов (data-word="…"),
    // а субтитры и ответы переводчика приходят извне.
    return (str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function loadSettings() {
    try {
      return await chrome.runtime.sendMessage({ action: "getSettings" });
    } catch {
      return {
        voiceoverVolume: 0.85,
        voiceoverOriginalVolume: 0.15,
        voiceoverVoice: "",
        voiceoverSpeed: 0,
        targetLang: "RU",
      };
    }
  }

  async function loadVoices() {
    try {
      const data = await chrome.runtime.sendMessage({ action: "getEdgeVoices" });
      voicesList = data.voices || {};
      voiceDefaults = data.defaults || {};
      populateVoiceSelect();
    } catch { /* ignore */ }
  }

  function populateVoiceSelect() {
    const select = panelEl?.querySelector(".vo-voice-select");
    if (!select) return;

    select.innerHTML = '<option value="">Авто (по языку)</option>';
    const groups = {};

    for (const [name, info] of Object.entries(voicesList)) {
      const lang = info.lang.split("-")[0].toUpperCase();
      if (!groups[lang]) groups[lang] = [];
      groups[lang].push({ name, ...info });
    }

    for (const [lang, voices] of Object.entries(groups)) {
      const group = document.createElement("optgroup");
      group.label = lang;
      for (const v of voices) {
        const opt = document.createElement("option");
        opt.value = v.name;
        opt.textContent = v.label;
        group.appendChild(opt);
      }
      select.appendChild(group);
    }

    if (currentSettings.voiceoverVoice) {
      select.value = currentSettings.voiceoverVoice;
    }
  }

  function saveVoiceoverSettings() {
    chrome.runtime.sendMessage({
      action: "updateSettings",
      patch: {
        voiceoverVoice: currentSettings.voiceoverVoice || "",
        voiceoverVolume: currentSettings.voiceoverVolume,
        voiceoverOriginalVolume: currentSettings.voiceoverOriginalVolume,
        voiceoverOrigScale: currentSettings.voiceoverOrigScale || 1,
        voiceoverTransScale: currentSettings.voiceoverTransScale || 1,
        voiceoverSubtitlesEnabled: currentSettings.voiceoverSubtitlesEnabled !== false,
        voiceoverShowOriginal: currentSettings.voiceoverShowOriginal === true,
        voiceoverSubPos: currentSettings.voiceoverSubPos || null,
        voiceoverPanelPos: currentSettings.voiceoverPanelPos || null,
        voiceoverPanelCollapsed: currentSettings.voiceoverPanelCollapsed === true,
      },
    }).catch(() => {});
  }

  // ─── Обработка событий от voiceover.js ─────────────────────────

  window.addEventListener("voiceover-cue", (e) => {
    if (!subtitleEl) return;
    const { original, translated, index } = e.detail;

    if (translated || original) {
      const origEl = subtitleEl.querySelector(".vo-sub-orig");
      const transEl = subtitleEl.querySelector(".vo-sub-trans");

      // Формируем интерактивные кликабельные слова для оригинала
      if (original) {
        const words = original.split(/\s+/);
        origEl.innerHTML = words
          .map((w) => `<span class="lr-word" data-word="${escapeHtml(w)}">${escapeHtml(w)}</span>`)
          .join(" ");
      } else {
        origEl.innerHTML = "";
      }

      transEl.textContent = translated || "";
      subtitleEl.classList.add("visible");
    } else {
      subtitleEl.classList.remove("visible");
    }

    // Обновляем активность в стенограмме
    if (isTranscriptOpen && transcriptSideEl && index >= 0) {
      const items = transcriptSideEl.querySelectorAll(".vo-ts-item");
      items.forEach((it, i) => it.classList.toggle("active", i === index));
    }
  });

  window.addEventListener("voiceover-autopause", (e) => {
    const { enabled } = e.detail;
    const btn = panelEl?.querySelector(".vo-btn-autopause");
    if (btn) btn.classList.toggle("active", enabled);
  });

  window.addEventListener("voiceover-status", (e) => {
    if (!statusEl) return;
    const { status, message } = e.detail;

    statusEl.textContent = message || "";
    statusEl.className = `vo-status ${status}`;

    if (status === "active") {
      statusEl.classList.add("visible");
      setTimeout(() => statusEl.classList.remove("visible"), 3000);

      const btn = panelEl?.querySelector(".vo-btn-toggle");
      if (btn) {
        btn.classList.add("active");
        btn.querySelector(".vo-label").textContent = "Стоп";
      }
    } else if (status === "stopped") {
      const btn = panelEl?.querySelector(".vo-btn-toggle");
      if (btn) {
        btn.classList.remove("active");
        btn.querySelector(".vo-label").textContent = "Перевод";
      }
    } else if (status === "error" || status === "translating" || status === "watching") {
      statusEl.classList.add("visible");
    }
  });

  // ─── CSS ──────────────────────────────────────────────────────

  function getOverlayCSS() {
    return `
      :host {
        all: initial;
        font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
        font-size: 13px;
        line-height: 1.4;
      }

      /* ─── Панель управления (внизу видео) ─────────────────── */

      .vo-panel {
        position: absolute;
        bottom: 56px;
        right: 12px;
        display: flex;
        flex-direction: column;
        gap: 0;
        z-index: 10;
      }

      .vo-panel-main {
        display: flex;
        flex-wrap: wrap;   /* у края видео меню уже — кнопки переносятся, а не вылезают */
        gap: 6px;
        align-items: center;
      }

      /* Ручка перетаскивания меню */
      .vo-grip {
        cursor: move;
        color: #A6ADC8;
        background: rgba(30, 30, 46, 0.88);
        border: 1px solid rgba(137, 180, 250, 0.2);
        border-radius: 8px;
        padding: 5px 7px;
        font-size: 16px;
        line-height: 1;
        user-select: none;
        touch-action: none;
      }

      .vo-panel.dragging .vo-grip {
        border-color: #89B4FA;
        color: #89B4FA;
      }

      /* Свёрнутое меню: остаются только ручка и кнопка «☰ Меню» */
      .vo-panel.collapsed .vo-panel-main > :not(.vo-grip):not(.vo-btn-collapse),
      .vo-panel.collapsed .vo-panel-expanded {
        display: none !important;
      }

      .vo-nav-group {
        display: flex;
        gap: 2px;
        background: rgba(30, 30, 46, 0.88);
        border: 1px solid rgba(137, 180, 250, 0.2);
        border-radius: 8px;
        padding: 2px;
      }

      .vo-btn {
        background: rgba(30, 30, 46, 0.88);
        color: #CDD6F4;
        border: 1px solid rgba(137, 180, 250, 0.2);
        border-radius: 8px;
        padding: 6px 12px;
        font-size: 13px;
        cursor: pointer;
        display: flex;
        align-items: center;
        gap: 6px;
        transition: all 0.2s ease;
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        font-family: inherit;
      }

      .vo-btn-nav {
        border: none;
        background: transparent;
        padding: 4px 8px;
        font-size: 12px;
      }

      .vo-btn:hover {
        background: rgba(49, 50, 68, 0.95);
        border-color: rgba(137, 180, 250, 0.4);
      }

      .vo-btn.active {
        background: rgba(137, 180, 250, 0.2);
        border-color: #89B4FA;
        color: #89B4FA;
      }

      /* ─── Развёрнутые настройки ─────────────────────────────── */

      .vo-panel-expanded {
        display: flex;
        flex-direction: column;
        gap: 8px;
        background: rgba(30, 30, 46, 0.92);
        border: 1px solid rgba(137, 180, 250, 0.15);
        border-radius: 10px;
        padding: 12px;
        margin-top: 6px;
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        min-width: 240px;
      }

      .vo-setting {
        display: flex;
        flex-direction: column;
        gap: 3px;
      }

      .vo-setting label {
        color: #A6ADC8;
        font-size: 11px;
        text-transform: uppercase;
      }

      .vo-check {
        display: flex;
        align-items: center;
        gap: 6px;
        color: #CDD6F4;
        font-size: 12px;
        cursor: pointer;
      }

      .vo-select {
        background: #313244;
        color: #CDD6F4;
        border: 1px solid rgba(137, 180, 250, 0.2);
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 12px;
        outline: none;
      }

      .vo-range {
        width: 100%;
        height: 4px;
        -webkit-appearance: none;
        appearance: none;
        background: #313244;
        border-radius: 2px;
      }

      .vo-range::-webkit-slider-thumb {
        -webkit-appearance: none;
        width: 14px;
        height: 14px;
        border-radius: 50%;
        background: #89B4FA;
      }

      .vo-range-val {
        color: #585B70;
        font-size: 11px;
        text-align: right;
      }

      /* ─── Двойные Интерактивные Субтитры (Language Reactor) ──── */

      /* Место и предельный размер задаёт applySubtitlePosition() (по краям видео).
         Не влезающий текст обрезается сверху: на экране остаются новые строки. */
      .vo-subtitle-container {
        position: absolute;
        bottom: 12%;
        left: 50%;
        transform: translateX(-50%);
        width: max-content;   /* без этого при left:50% окно не шире половины видео */
        max-width: 85%;
        max-height: calc(88% - 8px);
        box-sizing: border-box;
        overflow: hidden;
        display: flex;
        flex-direction: column;
        justify-content: flex-end;
        cursor: move;
        user-select: none;
        touch-action: none;
        background: rgba(15, 15, 23, 0.88);
        border: 1px solid rgba(137, 180, 250, 0.25);
        border-radius: 12px;
        padding: 10px 20px;
        text-align: center;
        opacity: 0;
        transition: opacity 0.2s ease;
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        z-index: 5;
        box-shadow: 0 4px 20px rgba(0,0,0,0.5);
      }

      .vo-subtitle-container.visible {
        opacity: 1;
      }

      .vo-subtitle-container.dragging {
        border-color: #89B4FA;
      }

      .vo-subtitle-container.no-orig .vo-sub-orig {
        display: none;
      }

      .vo-sub-orig, .vo-sub-trans {
        flex-shrink: 0;   /* не сжимать строки — лишнее обрежет рамка */
      }

      .vo-sub-orig {
        color: #FFFFFF;
        font-size: calc(20px * var(--vo-sub-scale-orig, 1));
        font-weight: 600;
        margin-bottom: 4px;
        line-height: 1.4;
      }

      .vo-sub-trans {
        color: #89B4FA;
        font-size: calc(17px * var(--vo-sub-scale-trans, 1));
        font-weight: 500;
        line-height: 1.3;
        white-space: pre-line;   /* живые субтитры: каждое предложение с новой строки */
      }

      /* Интерактивные кликабельные слова */
      .lr-word {
        display: inline-block;
        padding: 0 3px;
        border-radius: 4px;
        cursor: pointer;
        transition: background 0.15s ease, color 0.15s ease;
      }

      .lr-word:hover {
        background: #89B4FA;
        color: #1E1E2E;
      }

      /* ─── Словарный Pop-up для кликнутого слова ───────────────── */

      .vo-word-popup {
        position: absolute;
        bottom: 26%;
        left: 50%;
        transform: translateX(-50%);
        background: rgba(30, 30, 46, 0.96);
        border: 1px solid #89B4FA;
        border-radius: 10px;
        padding: 12px 16px;
        color: #CDD6F4;
        min-width: 220px;
        z-index: 20;
        box-shadow: 0 6px 24px rgba(0,0,0,0.6);
        backdrop-filter: blur(16px);
      }

      .vo-wp-header {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 6px;
      }

      .vo-wp-orig {
        color: #89B4FA;
        font-size: 17px;
      }

      .vo-wp-ipa {
        color: #F5E0DC;
        font-style: italic;
        font-size: 14px;
      }

      .vo-wp-tts {
        background: transparent;
        border: none;
        cursor: pointer;
        font-size: 15px;
      }

      .vo-wp-close {
        margin-left: auto;
        background: transparent;
        border: none;
        color: #A6ADC8;
        font-size: 18px;
        cursor: pointer;
      }

      .vo-wp-trans {
        font-size: 15px;
        color: #A6E3A1;
        font-weight: 500;
        margin-bottom: 10px;
      }

      .vo-wp-add {
        background: #89B4FA;
        color: #1E1E2E;
        border: none;
        border-radius: 6px;
        padding: 6px 12px;
        font-size: 12px;
        font-weight: bold;
        cursor: pointer;
        width: 100%;
      }

      /* ─── Боковая Стенограмма (Side Transcript) ─────────────── */

      .vo-transcript-side {
        position: absolute;
        top: 10px;
        right: 10px;
        bottom: 70px;
        width: 320px;
        background: rgba(24, 24, 37, 0.94);
        border: 1px solid rgba(137, 180, 250, 0.2);
        border-radius: 12px;
        display: flex;
        flex-direction: column;
        z-index: 15;
        backdrop-filter: blur(16px);
        box-shadow: 0 4px 20px rgba(0,0,0,0.6);
      }

      .vo-ts-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 12px 14px;
        border-bottom: 1px solid rgba(255,255,255,0.1);
        font-weight: bold;
        color: #89B4FA;
      }

      .vo-ts-close {
        background: transparent;
        border: none;
        color: #A6ADC8;
        font-size: 20px;
        cursor: pointer;
      }

      .vo-ts-list {
        flex: 1;
        overflow-y: auto;
        padding: 8px;
        display: flex;
        flex-direction: column;
        gap: 6px;
      }

      .vo-ts-item {
        display: flex;
        gap: 8px;
        padding: 8px;
        border-radius: 6px;
        cursor: pointer;
        transition: background 0.15s ease;
      }

      .vo-ts-item:hover {
        background: rgba(255,255,255,0.06);
      }

      .vo-ts-item.active {
        background: rgba(137, 180, 250, 0.2);
        border-left: 3px solid #89B4FA;
      }

      .vo-ts-time {
        color: #A6ADC8;
        font-size: 11px;
        font-weight: bold;
        min-width: 36px;
      }

      .vo-ts-orig {
        color: #FFFFFF;
        font-weight: 500;
        font-size: 13px;
      }

      .vo-ts-trans {
        color: #89B4FA;
        font-size: 12px;
      }

      /* ─── Статус ────────────────────────────────────────────── */

      .vo-status {
        position: absolute;
        top: 12px;
        right: 12px;
        background: rgba(30, 30, 46, 0.88);
        color: #CDD6F4;
        font-size: 12px;
        padding: 6px 12px;
        border-radius: 6px;
        opacity: 0;
        transition: opacity 0.3s ease;
        pointer-events: none;
        backdrop-filter: blur(8px);
        z-index: 10;
      }

      .vo-status.visible { opacity: 1; }
      .vo-status.active { border-left: 3px solid #A6E3A1; }
      .vo-status.error { border-left: 3px solid #F38BA8; color: #F38BA8; }
      .vo-status.translating { border-left: 3px solid #F9E2AF; color: #F9E2AF; }
      .vo-status.watching { border-left: 3px solid #89B4FA; color: #89B4FA; }
    `;
  }

  // ─── Публичный API ─────────────────────────────────────────────

  window.__lingvoosOverlayAPI = {
    create: createOverlay,
    remove: removeOverlay,
  };
})();
