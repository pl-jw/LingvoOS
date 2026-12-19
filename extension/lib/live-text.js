/**
 * LingvoOS — живые субтитры прямых трансляций: сборка текста и упаковка звука.
 *
 * Перевод приходит кусками по несколько слов. Копим его и показываем хвост,
 * начиная с начала предложения, чтобы строка не росла бесконечно.
 */
(function (root) {
  "use strict";

  const MAX_KEPT = 2000;   // столько символов помним, остальное выбрасываем
  const MAX_SHOWN = 160;   // столько помещается в рамку субтитров

  function append(text, fragment) {
    const joined = text + (fragment || "");
    return joined.length > MAX_KEPT ? joined.slice(-MAX_KEPT) : joined;
  }

  function tail(text, max = MAX_SHOWN) {
    const trimmed = text.trim();
    if (trimmed.length <= max) return trimmed;
    const window = trimmed.slice(-max);
    const sentence = window.search(/[.!?…]\s+\S/);   // начало предложения внутри хвоста
    if (sentence >= 0) return window.slice(sentence + 1).trim();
    const space = window.indexOf(" ");
    return (space >= 0 ? window.slice(space + 1) : window).trim();
  }

  // Перевод читают глазами, а речь не остановишь: держим на экране несколько
  // последних предложений, каждое с новой строки. Новое появляется снизу, старое
  // уходит вверх — каждое предложение видно в несколько раз дольше.
  function lastSentences(text, count = 3, maxChars = 320) {
    const parts = text.trim().match(/[^.!?…]+[.!?…]*/g) || [];
    const picked = [];
    let total = 0;
    for (let i = parts.length - 1; i >= 0 && picked.length < count; i--) {
      const sentence = parts[i].trim();
      if (picked.length && total + sentence.length > maxChars) break;
      picked.unshift(sentence);
      total += sentence.length;
    }
    if (picked.length === 1 && picked[0].length > maxChars) return tail(picked[0], maxChars);
    return picked.join("\n");
  }

  // Отсчёты Web Audio (float от −1 до 1) → 16-битный звук в base64 для сервера
  function pcm16Base64(chunks) {
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const pcm = new Int16Array(total);
    let i = 0;
    for (const chunk of chunks) {
      for (const v of chunk) {
        const s = Math.max(-1, Math.min(1, v));
        pcm[i++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
    }
    const bytes = new Uint8Array(pcm.buffer);
    let binary = "";
    for (let j = 0; j < bytes.length; j += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(j, j + 0x8000));
    }
    return btoa(binary);
  }

  root.LingvoLive = { append, tail, lastSentences, pcm16Base64 };
})(typeof window !== "undefined" ? window : globalThis);
