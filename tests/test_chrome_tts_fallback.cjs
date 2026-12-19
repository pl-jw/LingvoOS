const assert = require("node:assert/strict");
const test = require("node:test");

const { speakWithChromeTts } = require("../extension/lib/chrome-tts-fallback.js");

test("plays the active cue through the extension TTS API", async () => {
  const calls = [];
  const chromeApi = {
    tts: {
      getVoices: async () => [
        { voiceName: "Microsoft Irina", lang: "ru-RU", localService: true },
      ],
      stop: () => calls.push(["stop"]),
      speak: (text, options) => calls.push(["speak", text, options]),
    },
  };

  const started = await speakWithChromeTts(chromeApi, {
    text: "Проверка звука",
    lang: "ru-RU",
    rate: 25,
    volume: 85,
  });

  assert.equal(started, true);
  assert.deepEqual(calls, [
    ["stop"],
    ["speak", "Проверка звука", {
      lang: "ru-RU",
      rate: 1.25,
      volume: 0.85,
      enqueue: false,
      voiceName: "Microsoft Irina",
    }],
  ]);
});

test("does not claim playback when the extension TTS API is unavailable", async () => {
  assert.equal(await speakWithChromeTts({}, { text: "Проверка" }), false);
});

test("uses a local voice when no voice matches the requested language", async () => {
  let options;
  const chromeApi = {
    tts: {
      getVoices: async () => [
        { voiceName: "Microsoft David", lang: "en-US", localService: true },
        { voiceName: "Online Spanish", lang: "es-ES", localService: false },
      ],
      stop: () => {},
      speak: (_text, receivedOptions) => { options = receivedOptions; },
    },
  };

  assert.equal(await speakWithChromeTts(chromeApi, { text: "Проверка", lang: "ru-RU" }), true);
  assert.equal(options.voiceName, "Microsoft David");
});
