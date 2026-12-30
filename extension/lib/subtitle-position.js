/**
 * LingvoOS — где стоит окно субтитров поверх видео.
 *
 * Место хранится в долях размера видео, а не в пикселях: так оно остаётся
 * тем же в окне браузера и во весь экран. Окно держится за ближний к нему
 * край видео: внизу растёт вверх, вверху — вниз. Высота и ширина ограничены
 * местом до краёв, поэтому длинный текст не уходит за экран.
 */
(function (root) {
  "use strict";

  const DEFAULT = { x: 0.5, y: 0.12, fromTop: false };   // по центру, внизу
  const MIN_X = 0.15;      // центр окна не ближе к краю — иначе оно слишком узкое
  const MAX_Y = 0.9;       // отступ от края не больше — иначе окну не хватит высоты
  const MAX_WIDTH = 0.85;  // доля ширины видео
  const MARGIN_PX = 8;     // зазор между окном и дальним краем видео
  const WIDTH_SLACK = 0.002;  // запас ширины: у самого края округление съедает долю пикселя — и строка переносится

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
  const round = (v) => Math.round(v * 10000) / 10000;
  const pct = (v) => `${Math.round(v * 10000) / 100}%`;

  function valid(pos) {
    return !!pos && typeof pos === "object"
      && Number.isFinite(pos.x) && pos.x >= 0 && pos.x <= 1
      && Number.isFinite(pos.y) && pos.y >= 0 && pos.y <= MAX_Y
      && typeof pos.fromTop === "boolean";
  }

  /** Прямоугольник окна (в пикселях страницы) → место в долях видео. */
  function fromBox(box, host) {
    const cx = (box.left + box.width / 2 - host.left) / host.width;
    const cy = (box.top + box.height / 2 - host.top) / host.height;
    const fromTop = cy < 0.5;
    const y = fromTop
      ? (box.top - host.top) / host.height
      : (host.top + host.height - box.top - box.height) / host.height;
    return { x: round(clamp(cx, MIN_X, 1 - MIN_X)), y: round(clamp(y, 0, MAX_Y)), fromTop };
  }

  /** Место → стили окна. Испорченное или пустое место — обычное, по центру внизу. */
  function toStyle(pos) {
    const p = valid(pos) ? pos : DEFAULT;
    const edge = pct(p.y);
    return {
      left: pct(p.x),
      top: p.fromTop ? edge : "auto",
      bottom: p.fromTop ? "auto" : edge,
      maxWidth: pct(Math.min(MAX_WIDTH, 2 * Math.min(p.x, 1 - p.x) + WIDTH_SLACK)),
      maxHeight: `calc(${pct(1 - p.y)} - ${MARGIN_PX}px)`,
    };
  }

  /** Сдвигает перетаскиваемое окно так, чтобы оно не вышло за видео. */
  function clampBox(box, host) {
    return {
      left: Math.max(host.left, Math.min(box.left, host.left + host.width - box.width)),
      top: Math.max(host.top, Math.min(box.top, host.top + host.height - box.height)),
      width: box.width,
      height: box.height,
    };
  }

  /** Рамка оверлея по самому видео — от внутреннего края обёртки, с учётом её рамки и прокрутки. */
  function hostBox(video, parent, parentEl) {
    return {
      left: video.left - parent.left - parentEl.clientLeft + parentEl.scrollLeft,
      top: video.top - parent.top - parentEl.clientTop + parentEl.scrollTop,
      width: video.width,
      height: video.height,
    };
  }

  root.LingvoSubPos = { fromBox, toStyle, clampBox, hostBox };
})(typeof window !== "undefined" ? window : globalThis);
