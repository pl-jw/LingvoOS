const assert = require("node:assert/strict");
const test = require("node:test");

const { TtsCircuitBreaker } = require("../extension/lib/tts-circuit-breaker.js");

test("opens immediately after a failed TTS request and closes after cooldown", () => {
  let now = 1_000;
  const breaker = new TtsCircuitBreaker({ cooldownMs: 5_000, now: () => now });

  assert.equal(breaker.canTry(), true);

  breaker.recordFailure();
  assert.equal(breaker.canTry(), false);
  assert.equal(breaker.retryAfterMs(), 5_000);

  now += 5_000;
  assert.equal(breaker.canTry(), true);
});

test("a successful TTS request clears an open circuit", () => {
  let now = 1_000;
  const breaker = new TtsCircuitBreaker({ cooldownMs: 5_000, now: () => now });

  breaker.recordFailure();
  breaker.recordSuccess();

  assert.equal(breaker.canTry(), true);
  assert.equal(breaker.retryAfterMs(), 0);
});
