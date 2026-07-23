/**
 * LingvoOS — Live Captions Overlay UI
 *
 * Оверлей текстового перевода субтитров в Teams/Zoom/Meet (без TTS —
 * звук звонка не трогаем).
 * Отличия от voiceover-overlay:
 *  - Нет привязки к конкретному <video> (в звонках много участников)
 *  - Фиксированная панель внизу экрана
 *  - Показывает оригинал + перевод в реальном времени
 *  - Компактнее — не мешает интерфейсу звонка
 */

(function () {
  "use strict";

  if (window.__lingvoosLcOverlay) return;
  window.__lingvoosLcOverlay = true;

  let overlayHost = null;
  let overlayShadow = null;
  let subtitleOrigEl = null;
  let subtitleTransEl = null;
  let panelEl = null;
  let statusEl = null;

  // ─── Создание ─────────────────────────────────────────────────

  function create(platformName) {
    if (overlayHost) remove();

    overlayHost = document.createElement("lingvoos-livecaptions-overlay");
    overlayHost.style.cssText =
      "position:fixed;bottom:0;left:0;width:100%;z-index:2147483646;" +
      "pointer-events:none;";
    document.documentElement.appendChild(overlayHost);

    overlayShadow = overlayHost.attachShadow({ mode: "closed" });

    const styleEl = document.createElement("style");
    styleEl.textContent = getCSS();
    overlayShadow.appendChild(styleEl);

    // Субтитры (оригинал + перевод)
    const subtitleBox = document.createElement("div");
    subtitleBox.className = "lc-subtitles";

    subtitleOrigEl = document.createElement("div");
    subtitleOrigEl.className = "lc-sub-orig";

    subtitleTransEl = document.createElement("div");
    subtitleTransEl.className = "lc-sub-trans";

    subtitleBox.appendChild(subtitleOrigEl);
    subtitleBox.appendChild(subtitleTransEl);
    overlayShadow.appendChild(subtitleBox);

    // Панель управления (правый нижний угол)
    panelEl = document.createElement("div");
    panelEl.className = "lc-panel";
    panelEl.style.pointerEvents = "auto";
    panelEl.innerHTML = buildPanelHTML(platformName);
    overlayShadow.appendChild(panelEl);

    // Статус
    statusEl = document.createElement("div");
    statusEl.className = "lc-status";
    overlayShadow.appendChild(statusEl);

    setupEvents();
  }

  function remove() {
    if (overlayHost) {
      overlayHost.remove();
      overlayHost = null;
      overlayShadow = null;
      subtitleOrigEl = null;
      subtitleTransEl = null;
      panelEl = null;
      statusEl = null;
    }
  }

  // ─── HTML ─────────────────────────────────────────────────────

  function buildPanelHTML(platformName) {
    return `
      <div class="lc-panel-row">
        <button class="lc-btn lc-btn-toggle active" title="Остановить перевод">
          <span class="lc-icon">💬</span>
          <span class="lc-label">${platformName || "Перевод"}</span>
        </button>
      </div>
    `;
  }

  // ─── События ──────────────────────────────────────────────────

  function setupEvents() {
    const btnToggle = panelEl.querySelector(".lc-btn-toggle");

    btnToggle.addEventListener("click", () => {
      const api = window.__lingvoosLiveCaptionsAPI;
      if (!api) return;

      if (api.isActive()) {
        api.stop();
        remove();
      }
    });
  }

  // ─── Слушаем события от live-captions.js ──────────────────────

  window.addEventListener("livecaptions-cue", (e) => {
    const { original, translated, phase } = e.detail;
    if (!subtitleOrigEl || !subtitleTransEl) return;

    if (original) {
      subtitleOrigEl.textContent = original;
      subtitleOrigEl.classList.add("visible");
    }

    if (translated) {
      subtitleTransEl.textContent = translated;
      subtitleTransEl.classList.add("visible");
    } else if (phase === "translating") {
      subtitleTransEl.textContent = "…";
      subtitleTransEl.classList.add("visible");
    }

    // Скрываем через 8 секунд
    clearTimeout(subtitleOrigEl._timer);
    clearTimeout(subtitleTransEl._timer);
    subtitleOrigEl._timer = setTimeout(() => {
      subtitleOrigEl.classList.remove("visible");
    }, 8000);
    subtitleTransEl._timer = setTimeout(() => {
      subtitleTransEl.classList.remove("visible");
    }, 8000);
  });

  window.addEventListener("livecaptions-status", (e) => {
    const { status, message } = e.detail;
    if (!statusEl) return;

    statusEl.textContent = message || "";
    statusEl.className = `lc-status ${status}`;
    statusEl.classList.add("visible");

    if (status === "active") {
      setTimeout(() => statusEl.classList.remove("visible"), 3000);
    }

    if (status === "stopped") {
      remove();
    }
  });

  // ─── CSS ──────────────────────────────────────────────────────

  function getCSS() {
    return `
      :host {
        all: initial;
        font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
        font-size: 14px;
        line-height: 1.4;
      }

      /* ─── Субтитры ─────────────────────────────────────────── */

      .lc-subtitles {
        position: fixed;
        bottom: 80px;
        left: 50%;
        transform: translateX(-50%);
        max-width: 70%;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        pointer-events: none;
        z-index: 5;
      }

      .lc-sub-orig {
        background: rgba(0, 0, 0, 0.55);
        color: rgba(255, 255, 255, 0.7);
        font-size: 13px;
        padding: 4px 14px;
        border-radius: 6px;
        text-align: center;
        opacity: 0;
        transition: opacity 0.3s ease;
      }

      .lc-sub-trans {
        background: rgba(0, 0, 0, 0.82);
        color: #FFFFFF;
        font-size: 17px;
        font-weight: 500;
        padding: 6px 18px;
        border-radius: 8px;
        text-align: center;
        opacity: 0;
        transition: opacity 0.3s ease;
        text-shadow: 0 1px 3px rgba(0,0,0,0.5);
      }

      .lc-sub-orig.visible,
      .lc-sub-trans.visible {
        opacity: 1;
      }

      /* ─── Панель управления ─────────────────────────────────── */

      .lc-panel {
        position: fixed;
        bottom: 16px;
        right: 16px;
        display: flex;
        flex-direction: column;
        gap: 0;
        z-index: 10;
      }

      .lc-panel-row {
        display: flex;
        gap: 4px;
        align-items: center;
      }

      .lc-btn {
        background: rgba(30, 30, 46, 0.90);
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

      .lc-btn:hover {
        background: rgba(49, 50, 68, 0.95);
        border-color: rgba(137, 180, 250, 0.4);
      }

      .lc-btn.active {
        background: rgba(137, 180, 250, 0.2);
        border-color: #89B4FA;
        color: #89B4FA;
      }

      .lc-btn-toggle:hover {
        background: rgba(243, 139, 168, 0.18);
        border-color: #F38BA8;
        color: #F38BA8;
      }

      .lc-icon { font-size: 15px; }
      .lc-label { font-size: 12px; }

      /* ─── Статус ─────────────────────────────────────────────── */

      .lc-status {
        position: fixed;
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
        -webkit-backdrop-filter: blur(8px);
        z-index: 10;
      }

      .lc-status.visible { opacity: 1; }
      .lc-status.active { border-left: 3px solid #A6E3A1; }
      .lc-status.error { border-left: 3px solid #F38BA8; color: #F38BA8; }
      .lc-status.watching { border-left: 3px solid #89B4FA; color: #89B4FA; }
    `;
  }

  // ─── Публичный API ────────────────────────────────────────────

  window.__lingvoosLcOverlayAPI = {
    create,
    remove,
  };
})();
