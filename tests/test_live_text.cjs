// Живые субтитры: сборка текста из кусков и упаковка звука (extension/lib/live-text.js).
// Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SRC = fs.readFileSync(path.join(__dirname, "../extension/lib/live-text.js"), "utf8");

function load() {
  const ctx = { btoa: (s) => Buffer.from(s, "binary").toString("base64") };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  return ctx.LingvoLive;
}

test("короткий текст показывается целиком", () => {
  const L = load();
  assert.equal(L.tail("  Мир вам. "), "Мир вам.");
});

test("длинный текст показывается с начала предложения", () => {
  const L = load();
  const text = "Первое предложение здесь. Второе предложение тоже длинное. Третье.";
  assert.equal(L.tail(text, 40), "Третье.");
});

test("очень длинное предложение режется по границе слова", () => {
  const L = load();
  const shown = L.tail("слово ".repeat(50).trim(), 30);
  assert.ok(shown.length <= 30);
  assert.ok(shown.startsWith("слово"), shown);
});

test("перевод: последние три предложения, каждое с новой строки", () => {
  const L = load();
  assert.equal(L.lastSentences("Раз. Два! Три? Четыре и"), "Два!\nТри?\nЧетыре и");
  assert.equal(L.lastSentences("  Мир вам. "), "Мир вам.");
});

test("перевод: старые предложения уходят, если строки слишком длинные", () => {
  const L = load();
  const long = "Очень длинное предложение номер один про всё на свете.";
  assert.equal(L.lastSentences(`${long} ${long} Коротко.`, 3, 70), `${long}\nКоротко.`);
});

test("перевод: одно огромное предложение режется по словам", () => {
  const L = load();
  const shown = L.lastSentences("слово ".repeat(100).trim(), 3, 50);
  assert.ok(shown.length <= 50 && shown.startsWith("слово"), shown);
});

test("накопленный текст не растёт бесконечно", () => {
  const L = load();
  let text = "";
  for (let i = 0; i < 1000; i++) text = L.append(text, "фраза. ");
  assert.ok(text.length <= 2000);
  assert.ok(text.endsWith("фраза. "));
});

test("звук превращается в 16-битные отсчёты без переполнения", () => {
  const L = load();
  const b64 = L.pcm16Base64([new Float32Array([0, 0.5]), new Float32Array([-1, 2])]);
  const expected = Buffer.from(new Int16Array([0, 16383, -32768, 32767]).buffer).toString("base64");
  assert.equal(b64, expected);
});
