/** Бесплатная системная озвучка через Chrome Extension API. */
async function speakWithChromeTts(
  chromeApi,
  { text, lang = "", rate = 0, volume = 100, onEvent } = {}
) {
  if (!text || !chromeApi?.tts?.speak) return false;

  let voices = [];
  try {
    const result = chromeApi.tts.getVoices?.();
    voices = Array.isArray(result) ? result : await result;
  } catch {
    return false;
  }
  if (!Array.isArray(voices) || voices.length === 0) return false;

  const requestedLang = lang.toLowerCase();
  const requestedBaseLang = requestedLang.split("-")[0];
  const voice =
    voices.find((item) => item.lang?.toLowerCase() === requestedLang) ||
    voices.find((item) => item.lang?.toLowerCase().split("-")[0] === requestedBaseLang) ||
    voices.find((item) => item.localService) ||
    voices[0];

  const percent = Number(rate);
  const normalizedRate = Math.min(10, Math.max(0.1, 1 + (Number.isFinite(percent) ? percent : 0) / 100));
  const rawVolume = Number(volume);
  const normalizedVolume = Math.min(
    1,
    Math.max(0, Number.isFinite(rawVolume) ? (rawVolume > 1 ? rawVolume / 100 : rawVolume) : 1)
  );

  try {
    chromeApi.tts.stop();
    const options = {
      lang,
      rate: normalizedRate,
      volume: normalizedVolume,
      enqueue: false,
      voiceName: voice.voiceName,
    };
    if (typeof onEvent === "function") options.onEvent = onEvent;
    chromeApi.tts.speak(text, options);
    return true;
  } catch {
    return false;
  }
}

if (typeof globalThis !== "undefined") {
  globalThis.speakWithChromeTts = speakWithChromeTts;
}

if (typeof module === "object" && module.exports) {
  module.exports = { speakWithChromeTts };
}
