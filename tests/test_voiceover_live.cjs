// Живые субтитры прямых трансляций в extension/voiceover.js: звук берётся у самого
// видео, текст приходит от сервера LingvoOS. Запуск: node --test tests/*.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const LIVE = fs.readFileSync(path.join(__dirname, "../extension/lib/live-text.js"), "utf8");
const VOICEOVER = fs.readFileSync(path.join(__dirname, "../extension/voiceover.js"), "utf8");

async function flush() {
  for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r));
}

function setup({ duration = Infinity, settings = {}, audioReplies = [], polls = [] } = {}) {
  const messages = [];
  const events = [];
  const intervals = [];
  const track = { stopped: false, stop() { this.stopped = true; } };
  let processor = null;

  class FakeAudioContext {
    constructor() { this.state = "running"; this.destination = {}; this.sampleRate = 48000; }
    createMediaStreamSource(stream) { return { stream, connect() {}, disconnect() {} }; }
    createScriptProcessor() {
      processor = { onaudioprocess: null, connect() {}, disconnect() { this.disconnected = true; } };
      return processor;
    }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    async resume() {}
    async close() {}
  }

  const replies = [...audioReplies];
  const chrome = {
    runtime: {
      getManifest: () => ({ version: "test" }),
      sendMessage: async (msg) => {
        messages.push(msg);
        if (msg.action === "getSettings") {
          return { targetLang: "RU", voiceoverOriginalVolume: 0.15, ...settings };
        }
        if (msg.action === "liveStart") return { session: `s${messages.filter((m) => m.action === "liveStart").length}` };
        if (msg.action === "liveAudio") return replies.length ? replies.shift() : {};
        if (msg.action === "dubbingServerStart") return { job_id: "job1" };
        if (msg.action === "dubbingServerPoll") return polls.length > 1 ? polls.shift() : polls[0];
        return {};
      },
    },
  };

  const video = {
    duration, volume: 0.8, currentTime: 5, paused: false, textTracks: [],
    querySelectorAll: () => [],
    captureStream: () => ({ getAudioTracks: () => [track] }),
    addEventListener() {},
    removeEventListener() {},
  };

  const ctx = {
    chrome, atob, btoa: (s) => Buffer.from(s, "binary").toString("base64"), clearTimeout,
    setTimeout: (fn) => setImmediate(fn),
    setInterval: (fn) => { intervals.push(fn); return intervals.length; },
    clearInterval: (id) => { intervals[id - 1] = null; },
    console: { info() {}, log() {}, warn() {}, error() {} },
    AudioContext: FakeAudioContext,
    MediaStream: class { constructor(tracks) { this.tracks = tracks; } getAudioTracks() { return this.tracks; } },
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } },
    location: { href: "https://stream.jw.org/home", hostname: "stream.jw.org" },
    document: { querySelectorAll: () => [] },
    performance: { getEntriesByType: () => [] },
    addEventListener() {},
    dispatchEvent: (e) => events.push(e),
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(LIVE, ctx);
  vm.runInContext(VOICEOVER, ctx);

  return {
    messages, events, video, track,
    actions: () => messages.map((m) => m.action),
    start: async () => { await ctx.__lingvoosVoiceoverAPI.start(video); await flush(); },
    stop: async () => { ctx.__lingvoosVoiceoverAPI.stop(); await flush(); },
    // Звук из видео: кусок отсчётов, как его отдаёт ScriptProcessor
    sound: (samples = 4096) => processor.onaudioprocess({
      inputBuffer: { getChannelData: () => new Float32Array(samples).fill(0.1) },
    }),
    tick: async () => { for (const fn of intervals) if (fn) fn(); await flush(); },
    shown: () => events.filter((e) => e.type === "voiceover-cue").map((e) => e.detail.translated),
  };
}

test("прямая трансляция: живые субтитры, звук видео не приглушается", async () => {
  const vo = setup({ audioReplies: [{ original: "שלום", translated: "Мир вам." }] });
  await vo.start();
  assert.ok(vo.actions().includes("liveStart"));
  assert.ok(!vo.actions().includes("dubbingServerStart"), "трансляцию не надо качать");
  assert.equal(vo.video.volume, 0.8);

  vo.sound();
  await vo.tick();
  const sent = vo.messages.find((m) => m.action === "liveAudio");
  assert.equal(sent.session, "s1");
  assert.equal(sent.rate, 48000);
  assert.ok(sent.pcm.length > 0);
  assert.deepEqual(vo.shown(), ["Мир вам."]);
});

test("на экране держатся три последних предложения перевода", async () => {
  const vo = setup({ audioReplies: [
    { original: "א.", translated: "Раз. Два." },
    { original: "ב.", translated: " Три. Четыре" },
  ] });
  await vo.start();
  vo.sound();
  await vo.tick();
  vo.sound();
  await vo.tick();
  assert.equal(vo.shown().at(-1), "Два.\nТри.\nЧетыре");
});

test("уточнённое предложение сменяет грубое, даже когда новых слов нет", async () => {
  const vo = setup({ audioReplies: [
    { original: "יש לנו תוכנית.", translated: " Программа, интересная.", subtitles: "Программа, интересная." },
    { original: "", translated: "", subtitles: "У нас интересная программа." },
    { original: "", translated: "", subtitles: "У нас интересная программа." },
  ] });
  await vo.start();
  for (let i = 0; i < 3; i++) {
    vo.sound();
    await vo.tick();
  }
  assert.deepEqual(vo.shown(), ["Программа, интересная.", "У нас интересная программа."]);
});

test("по умолчанию сервер оставляет только речь на иврите", async () => {
  const vo = setup();
  await vo.start();
  assert.equal(vo.messages.find((m) => m.action === "liveStart").onlyLang, "he");
});

test("галочку «только иврит» можно снять", async () => {
  const vo = setup({ settings: { liveOnlyHebrew: false } });
  await vo.start();
  assert.equal(vo.messages.find((m) => m.action === "liveStart").onlyLang, null);
});

test("на паузе звук не отправляется", async () => {
  const vo = setup();
  await vo.start();
  vo.video.paused = true;
  vo.sound();
  await vo.tick();
  assert.ok(!vo.actions().includes("liveAudio"));
});

test("галочка включает живые субтитры и на обычной записи", async () => {
  const vo = setup({ duration: 600, settings: { liveSubtitlesAnyVideo: true } });
  await vo.start();
  assert.ok(vo.actions().includes("liveStart"));
  assert.ok(!vo.actions().includes("dubbingServerStart"));
});

test("сервер распознал трансляцию — включаются живые субтитры вместо ошибки", async () => {
  const vo = setup({
    duration: 600,
    polls: [{ status: "error", message: "Это прямая трансляция: озвучка работает с записями, включаю живые субтитры" }],
  });
  await vo.start();
  assert.ok(vo.actions().includes("liveStart"));
  const errors = vo.events.filter((e) => e.type === "voiceover-status" && e.detail.status === "error");
  assert.deepEqual(errors, []);
  assert.equal(vo.video.volume, 0.8, "оригинал вернули на прежнюю громкость");
});

test("сессия истекла на сервере — начинается новая", async () => {
  const vo = setup({ audioReplies: [{ expired: true }] });
  await vo.start();
  vo.sound();
  await vo.tick();
  assert.equal(vo.actions().filter((a) => a === "liveStart").length, 2);
});

test("ошибка перевода показывается, захват останавливается", async () => {
  const vo = setup({ audioReplies: [{ error: "нет сети" }] });
  await vo.start();
  vo.sound();
  await vo.tick();
  const errors = vo.events.filter((e) => e.type === "voiceover-status" && e.detail.status === "error");
  assert.equal(errors.length, 1);
  assert.match(errors[0].detail.message, /нет сети/);
  assert.ok(vo.track.stopped);
});

test("стоп останавливает захват звука и сессию", async () => {
  const vo = setup();
  await vo.start();
  await vo.stop();
  assert.ok(vo.track.stopped);
  assert.ok(vo.actions().includes("liveStop"));
});
