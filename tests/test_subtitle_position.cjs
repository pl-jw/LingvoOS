// Положение окна субтитров поверх видео (extension/lib/subtitle-position.js).
// Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SRC = fs.readFileSync(path.join(__dirname, "../extension/lib/subtitle-position.js"), "utf8");

function load() {
  const ctx = {};
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  return ctx.LingvoSubPos;
}

const HOST = { left: 0, top: 0, width: 1000, height: 500 };

test("без сохранённого места окно стоит по центру внизу, как раньше", () => {
  const P = load();
  assert.deepEqual({ ...P.toStyle(null) }, {
    left: "50%",
    top: "auto",
    bottom: "12%",
    maxWidth: "85%",
    maxHeight: "calc(88% - 8px)",
  });
});

test("окно в нижней половине держится за нижний край и растёт вверх", () => {
  const P = load();
  const pos = P.fromBox({ left: 400, top: 300, width: 200, height: 100 }, HOST);
  assert.deepEqual({ ...pos }, { x: 0.5, y: 0.2, fromTop: false });
});

test("окно в верхней половине держится за верхний край и растёт вниз", () => {
  const P = load();
  const pos = P.fromBox({ left: 400, top: 50, width: 200, height: 100 }, HOST);
  assert.deepEqual({ ...pos }, { x: 0.5, y: 0.1, fromTop: true });
  const style = P.toStyle(pos);
  assert.equal(style.top, "10%");
  assert.equal(style.bottom, "auto");
  assert.equal(style.maxHeight, "calc(90% - 8px)");
});

test("высота окна не больше места до края видео — текст не уходит за экран", () => {
  const P = load();
  const style = P.toStyle({ x: 0.5, y: 0.3, fromTop: false });
  assert.equal(style.bottom, "30%");
  assert.equal(style.maxHeight, "calc(70% - 8px)");
});

test("у края видео окно сужается, но целиком остаётся в кадре", () => {
  const P = load();
  const pos = P.fromBox({ left: 0, top: 300, width: 100, height: 100 }, HOST);
  assert.equal(pos.x, 0.15);
  assert.equal(P.toStyle(pos).maxWidth, "30.2%");   // +0,2 % запаса на округление
  assert.equal(P.toStyle({ x: 0.7, y: 0.1, fromTop: false }).maxWidth, "60.2%");
});

test("окно, прижатое к краю, не теряет ширину на округлении — кнопки не переносятся", () => {
  const P = load();
  const host = { left: 0, top: 0, width: 1280, height: 720 };
  const box = P.clampBox({ left: 300, top: 40, width: 1012, height: 32 }, host);   // прижато к правому краю
  const maxWidthPx = parseFloat(P.toStyle(P.fromBox(box, host)).maxWidth) / 100 * host.width;
  assert.ok(maxWidthPx >= box.width, `${maxWidthPx} < ${box.width}`);
});

test("при перетаскивании окно нельзя вытащить за пределы видео", () => {
  const P = load();
  const box = { left: 950, top: -40, width: 200, height: 100 };
  assert.deepEqual({ ...P.clampBox(box, HOST) }, { left: 800, top: 0, width: 200, height: 100 });
});

test("испорченное сохранённое место заменяется обычным", () => {
  const P = load();
  const fallback = { ...P.toStyle(null) };
  for (const bad of [{ x: "1", y: 0.1, fromTop: false }, { x: NaN, y: 0.1 }, { x: 0.5, y: 2 }, "низ", 5]) {
    assert.deepEqual({ ...P.toStyle(bad) }, fallback, JSON.stringify(bad));
  }
});

test("рамка оверлея совпадает с самим видео, а не с его обёрткой", () => {
  const P = load();
  const video = { left: 110, top: 70, width: 800, height: 450 };
  const parent = { left: 100, top: 50, width: 820, height: 300 };
  const box = P.hostBox(video, parent, { clientLeft: 2, clientTop: 3, scrollLeft: 0, scrollTop: 10 });
  assert.deepEqual({ ...box }, { left: 8, top: 27, width: 800, height: 450 });
});
