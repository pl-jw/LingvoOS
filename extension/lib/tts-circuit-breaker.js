/**
 * Небольшой circuit breaker для необязательных облачных движков TTS.
 * Когда движок недоступен, вызывающий код сразу использует локальный голос
 * браузера, не создавая очередь сетевых запросов.
 */
class TtsCircuitBreaker {
  constructor({ cooldownMs, now = () => Date.now() }) {
    this.cooldownMs = cooldownMs;
    this.now = now;
    this.retryAt = 0;
  }

  canTry() {
    return this.now() >= this.retryAt;
  }

  recordFailure() {
    this.retryAt = this.now() + this.cooldownMs;
  }

  recordSuccess() {
    this.retryAt = 0;
  }

  retryAfterMs() {
    return Math.max(0, this.retryAt - this.now());
  }
}

if (typeof globalThis !== "undefined") {
  globalThis.TtsCircuitBreaker = TtsCircuitBreaker;
}

if (typeof module === "object" && module.exports) {
  module.exports = { TtsCircuitBreaker };
}
