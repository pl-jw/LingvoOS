// Порядок движков озвучки в extension/background.js: локальный сервер — первым.
// Браузерный Edge TTS Microsoft отклоняет с 403, попытка лишь задерживала фразу.
// Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const EXT = path.join(__dirname, "../extension");

// Поднимает service worker расширения в песочнице с поддельными chrome, fetch, WebSocket
function loadBackground({ fetch }) {
  const sockets = [];
  const noop = () => {};
  const event = { addListener: noop };
  class FakeWebSocket {
    constructor(url) {
      sockets.push(url);
      setImmediate(() => this.onerror && this.onerror(new Error("403")));   // как Microsoft сейчас
    }
    send() {}
    close() {}
  }
  const ctx = {
    console: { info: noop, log: noop, warn: noop, error: noop },
    fetch, WebSocket: FakeWebSocket,
    TextEncoder, TextDecoder, URLSearchParams, crypto, btoa, atob, setTimeout, clearTimeout,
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
  return { ctx, sockets };
}

const speak = { action: "synthesizeSpeech", text: "Привет", voice: "ru-RU-SvetlanaNeural" };

test("фраза сразу идёт через локальный сервер, без попытки Edge TTS из браузера", async () => {
  const requested = [];
  const { ctx, sockets } = loadBackground({
    fetch: async (url) => {
      requested.push(url);
      return { ok: true, status: 200, arrayBuffer: async () => new TextEncoder().encode("mp3").buffer };
    },
  });

  const result = await ctx.handleMessage({ ...speak, playNow: true });

  assert.equal(result.engine, "server");
  assert.deepEqual(sockets, [], "сначала полезли в браузерный Edge TTS");
  assert.deepEqual(requested, ["http://127.0.0.1:8765/tts"]);
});

test("локальный сервер не запущен — пробуем Edge TTS из браузера", async () => {
  const { ctx, sockets } = loadBackground({
    fetch: async () => { throw new TypeError("Failed to fetch"); },
  });

  const result = await ctx.handleMessage({ ...speak, playNow: false });

  assert.equal(sockets.length, 1);
  assert.equal(result.ok, false);
});
