// Озвучка реплик в extension/voiceover.js: фраза не обрывается следующей,
// темп подстраивается под окно реплики. Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SRC = fs.readFileSync(path.join(__dirname, "../extension/voiceover.js"), "utf8");

async function flush() {
  for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r));
}

// Поднимает voiceover.js в песочнице: поддельные video, AudioContext, chrome.
// «Звук» реплики — её текст, так видно, какая фраза зазвучала.
function setup(cues, { synth, server, startTime = 0 } = {}) {
  const played = [];
  const messages = [];
  const ticks = [];
  const videoListeners = {};
  const pollDelays = [];   // паузы перед опросами сервера (только при server)
  const polls = server ? [...server] : [];

  class FakeSource {
    connect() {}
    start() { played.push(this); }
    stop() { this.stopped = true; }
  }
  class FakeAudioContext {
    constructor() { this.state = "running"; this.destination = {}; }
    createBufferSource() { return new FakeSource(); }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    async decodeAudioData(buf) { return { text: new TextDecoder().decode(new Uint8Array(buf)) }; }
    async resume() {}
    async close() {}
  }

  const chrome = {
    runtime: {
      getManifest: () => ({ version: "test" }),
      sendMessage: async (msg) => {
        messages.push(msg);
        if (msg.action === "getSettings") {
          return { targetLang: "RU", voiceoverVolume: 0.85, voiceoverOriginalVolume: 0.15, voiceoverSpeed: 0 };
        }
        if (msg.action === "translateForVoiceover") {
          return { cues: msg.cues.map((c) => ({ ...c, translated: c.text })) };
        }
        if (msg.action === "synthesizeSpeech") {
          return synth ? synth(msg) : { ok: true, audio: Buffer.from(msg.text).toString("base64") };
        }
        if (msg.action === "dubbingServerStart") return { job_id: "job1" };
        if (msg.action === "dubbingServerPoll") return polls.length > 1 ? polls.shift() : polls[0];
        return {};
      },
    },
  };

  const video = {
    volume: 1, currentTime: startTime, paused: false,
    // Без субтитров на странице озвучка идёт через локальный сервер
    textTracks: server ? [] : [{
      kind: "subtitles", language: "en", mode: "hidden",
      cues: cues.map(([startTime, endTime, text]) => ({ startTime, endTime, text })),
    }],
    querySelectorAll: () => [],
    addEventListener: (type, fn) => { videoListeners[type] = fn; },
    removeEventListener() {},
  };

  const ctx = {
    chrome, atob, clearTimeout,
    // Опросы сервера — без настоящих пауз, но с записью их длины
    setTimeout: server ? (fn, ms) => { pollDelays.push(ms); return setImmediate(fn); } : setTimeout,
    console: { info() {}, log() {}, warn() {}, error() {} },
    AudioContext: FakeAudioContext,
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } },
    location: { href: "https://example.com/watch", hostname: "example.com" },
    document: { querySelectorAll: () => [] },
    performance: { getEntriesByType: () => [] },
    setInterval: (fn) => { ticks.push(fn); return ticks.length; },
    clearInterval() {},
    addEventListener() {},
    dispatchEvent() {},
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);

  return {
    messages,
    played,
    pollDelays,
    start: async () => { await ctx.__lingvoosVoiceoverAPI.start(video); await flush(); },
    at: async (t) => { video.currentTime = t; ticks[0](); await flush(); },   // такт синхронизации
    seek: async (t) => { video.currentTime = t; videoListeners.seeked(); await flush(); },
    ended: async (source) => { source.onended(); await flush(); },            // фраза договорена
    spoken: () => played.map((s) => s.buffer.text),
  };
}

test("фраза не обрывается следующей; после неё звучит самая свежая из ждущих", async () => {
  const vo = setup([[0, 2, "Первая длинная фраза"], [2, 4, "Вторая"], [4, 6, "Третья"]]);
  await vo.start();

  await vo.at(0.5);
  await vo.at(2.5);   // первая ещё звучит
  await vo.at(4.5);
  assert.deepEqual(vo.spoken(), ["Первая длинная фраза"], "новая реплика перебила звучащую");
  assert.equal(vo.played[0].stopped, undefined, "первую фразу оборвали");

  await vo.ended(vo.played[0]);
  // «Вторая» устарела, пока ждала: голос отстаёт не больше чем на одну фразу
  assert.deepEqual(vo.spoken(), ["Первая длинная фраза", "Третья"]);
});

test("перемотка обрывает фразу сразу и забывает ждущую реплику", async () => {
  const vo = setup([[0, 2, "Первая"], [2, 4, "Вторая"], [10, 12, "Далёкая"]]);
  await vo.start();
  await vo.at(0.5);
  await vo.at(2.5);   // «Вторая» ждёт

  await vo.seek(10.5);
  assert.equal(vo.played[0].stopped, true);
  await vo.ended(vo.played[0]);   // stop() тоже вызывает onended — это обрыв, а не конец
  assert.deepEqual(vo.spoken(), ["Первая"], "после перемотки зазвучала старая реплика");

  await vo.at(10.6);
  assert.deepEqual(vo.spoken(), ["Первая", "Далёкая"]);
});

test("неудачный синтез не блокирует следующие фразы", async () => {
  const vo = setup([[0, 2, "Первая"], [2, 4, "Вторая"]], {
    synth: () => ({ ok: false, error: "нет сети", fallback: "browser" }),
  });
  await vo.start();
  await vo.at(0.5);
  await vo.at(2.5);

  const live = vo.messages.filter((m) => m.action === "synthesizeSpeech" && m.playNow);
  assert.deepEqual(live.map((m) => m.text), ["Первая", "Вторая"]);
});

test("темп: не влезающий перевод ускоряется до +35 %, влезающий звучит как есть", async () => {
  const huge = "а".repeat(66);     // 6 с речи на окно 2 с
  const tight = "б".repeat(44);    // 4 с речи на окно 3 с
  const vo = setup([[0, 2, huge], [2, 10, "Да."], [10, 13, tight], [13, 20, "Конец."]]);
  await vo.start();                 // предзагрузка синтезирует все четыре

  const rate = (text) => vo.messages.find((m) => m.action === "synthesizeSpeech" && m.text === text).rate;
  assert.equal(rate(huge), 35);     // нужно бы +200 %, но выше +35 % речь неразборчива
  assert.equal(rate("Да."), 0);
  assert.equal(rate(tight), 34);    // 4 с / 3 с → +33.3 % → с запасом +34 %
  assert.equal(rate("Конец."), 0);
});

test("предзагрузка держит три запроса сразу: Microsoft отвечает по ~4 с", async () => {
  const waiting = [];
  const vo = setup([[0, 2, "1"], [2, 4, "2"], [4, 6, "3"], [6, 8, "4"], [8, 10, "5"]], {
    synth: (msg) => new Promise((resolve) => {
      waiting.push(() => resolve({ ok: true, audio: Buffer.from(msg.text).toString("base64") }));
    }),
  });
  await vo.start();
  assert.equal(waiting.length, 3, "предзагрузка снова идёт по одной фразе");

  waiting.splice(0).forEach((done) => done());
  await flush();
  assert.equal(waiting.length, 2);   // оставшиеся две из пяти
});

const serverCue = (start, end, text) => ({ start, end, text, translated: text });

test("пока реплик нет, сервер опрашивается вчетверо чаще", async () => {
  const cues = [serverCue(0, 2, "Первая"), serverCue(2, 4, "Вторая")];
  const vo = setup([], {
    server: [{ status: "transcribing" }, { status: "transcribing" },
             { status: "translating", cues }, { status: "done", cues }],
  });
  await vo.start();
  // Три опроса до первых реплик — по 0.5 с; дальше, как раньше, раз в 2 с
  assert.deepEqual(vo.pollDelays, [500, 500, 500, 2000]);
});

test("сервер распознаёт с того места, где зритель смотрит, а не с начала видео", async () => {
  const cues = [serverCue(754, 756, "Здесь")];
  const vo = setup([], { server: [{ status: "done", cues }], startTime: 754.2 });
  await vo.start();
  const startMsg = vo.messages.find((m) => m.action === "dubbingServerStart");
  assert.equal(startMsg.position, 754.2);
});

test("предзагрузка — с реплик впереди, а не с начала: видео ушло вперёд, пока ждали сервер", async () => {
  const cues = [serverCue(0, 2, "a"), serverCue(2, 4, "b"), serverCue(9, 11, "c"),
                serverCue(12, 14, "d"), serverCue(15, 17, "e")];
  const vo = setup([], { server: [{ status: "done", cues }], startTime: 8 });
  await vo.start();
  const prefetched = vo.messages.filter((m) => m.action === "synthesizeSpeech" && !m.playNow);
  assert.deepEqual(prefetched.map((m) => m.text), ["c", "d", "e"]);
});
