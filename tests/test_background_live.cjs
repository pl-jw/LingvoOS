// Живые субтитры в extension/background.js: запросы к серверу LingvoOS.
// Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const EXT = path.join(__dirname, "../extension");

function loadBackground(fetch) {
  const noop = () => {};
  const event = { addListener: noop };
  const ctx = {
    console: { info: noop, log: noop, warn: noop, error: noop },
    fetch, TextEncoder, TextDecoder, URLSearchParams, crypto, btoa, atob, setTimeout, clearTimeout,
    WebSocket: class {},
    chrome: {
      runtime: { onInstalled: event, onMessage: event, getManifest: () => ({ version: "test" }) },
      contextMenus: { onClicked: event, create: noop },
      storage: {
        sync: { get: async () => ({}), set: async () => {} },
        local: { get: async () => ({}), set: async () => {} },
      },
    },
  };
  ctx.importScripts = (...files) => {
    for (const f of files) vm.runInContext(fs.readFileSync(path.join(EXT, f), "utf8"), ctx);
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(EXT, "background.js"), "utf8"), ctx);
  return ctx;
}

const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });

test("звук уходит на сервер, текст возвращается расширению", async () => {
  const sent = [];
  const ctx = loadBackground(async (url, init) => {
    sent.push({ url, body: JSON.parse(init.body) });
    return reply(200, { original: "שלום", translated: "Мир" });
  });
  const result = await ctx.handleMessage({ action: "liveAudio", session: "s1", rate: 48000, pcm: "AAA=" });
  assert.equal(result.translated, "Мир");
  assert.equal(sent[0].url, "http://127.0.0.1:8765/live/audio");
  assert.deepEqual(sent[0].body, { session: "s1", rate: 48000, pcm: "AAA=" });
});

test("язык речи для фильтра уходит на сервер", async () => {
  const sent = [];
  const ctx = loadBackground(async (url, init) => {
    sent.push(JSON.parse(init.body));
    return reply(200, { session: "s1" });
  });
  await ctx.handleMessage({ action: "liveStart", onlyLang: "he" });
  await ctx.handleMessage({ action: "liveStart", onlyLang: null });
  assert.deepEqual(sent, [{ only_lang: "he" }, { only_lang: null }]);
});

test("сессии на сервере нет — расширение узнаёт, что она истекла", async () => {
  const ctx = loadBackground(async () => reply(404, { error: "Сессия не найдена" }));
  const result = await ctx.handleMessage({ action: "liveAudio", session: "old", rate: 48000, pcm: "" });
  assert.equal(result.expired, true);
});

test("ошибка сервера доходит до расширения словами сервера", async () => {
  const ctx = loadBackground(async () => reply(400, { error: "Нет ключа Gemini" }));
  const result = await ctx.handleMessage({ action: "liveStart" });
  assert.equal(result.error, "Нет ключа Gemini");
});

test("сервер не запущен — понятная подсказка", async () => {
  const ctx = loadBackground(async () => { throw new TypeError("Failed to fetch"); });
  const result = await ctx.handleMessage({ action: "liveStart" });
  assert.match(result.error, /LingvoOS/);
});
