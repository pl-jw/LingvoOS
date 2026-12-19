# Free Voiceover Fallback Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep voiceover audible for free when Edge TTS rejects requests by falling back immediately to the browser's local voice.

**Architecture:** `extension/background.js` owns cloud-TTS circuit breakers and tells callers when a free browser fallback is required. `extension/voiceover.js` limits asynchronous prefetching so failed cloud synthesis cannot block the current cue; its existing `speechSynthesis` path becomes the prompt fallback. No paid service or API key is introduced.

**Tech Stack:** Chrome Manifest V3 service worker, JavaScript Web Speech API, Python pytest for the local TTS server.

---

### Task 1: Add a local-server circuit breaker

**Files:**
- Modify: `extension/background.js:15-25,442-490`
- Test: `extension/background.js` manual service-worker verification (the project has no JavaScript test runner)

- [ ] **Step 1: Define the failing scenario**
  Start the local server with an unavailable `edge-tts` upstream and request two cues. The second request currently repeats `POST /tts` instead of returning immediately for the browser fallback.

- [ ] **Step 2: Add a local TTS cooldown state**
  Track the next retry time. On an unsuccessful local `/tts` response or fetch failure, open the breaker for a bounded cooldown; a success closes it.

- [ ] **Step 3: Return a fallback-specific error**
  When the breaker is open, return `{ok: false, error: "...", fallback: "browser"}` without contacting Edge or the local server.

- [ ] **Step 4: Manually verify the service worker**
  With Edge unavailable, confirm that only the first local request occurs during the cooldown and that subsequent `synthesizeSpeech` messages return promptly.

### Task 2: Make prefetch non-blocking for current speech

**Files:**
- Modify: `extension/voiceover.js:912-937`

- [ ] **Step 1: Define the failing scenario**
  Start a video while Edge TTS is unavailable. The initial five prefetches race and occupy the server while the active cue waits.

- [ ] **Step 2: Serialize prefetch work**
  Replace the fire-and-forget loop with one low-priority prefetch worker. It processes one future cue at a time and stops after a cloud failure so it does not create a request storm.

- [ ] **Step 3: Preserve immediate current-cue fallback**
  Leave `playCue()` independent from the low-priority worker. Its existing `speakWithWebSpeech()` path must run immediately when `synthesizeSpeech` returns `ok: false`.

- [ ] **Step 4: Manually verify ordering**
  Confirm a current cue uses `speechSynthesis` while a failed prefetch is in progress, and that later prefetches do not continue during the cooldown.

### Task 3: Cover local server busy handling

**Files:**
- Modify: `tools/dubbing/server.py:20-70,223-249`
- Test: `tests/test_dubbing_server.py`

- [ ] **Step 1: Write a failing test**
  Add a test that a busy TTS synthesizer returns a stable, retryable response instead of accumulating concurrent requests.

- [ ] **Step 2: Run the targeted test**
  Run: `python -m pytest tests/test_dubbing_server.py -v`
  Expected: FAIL because busy synthesis is not distinguished.

- [ ] **Step 3: Implement minimal busy response**
  Serve cached audio immediately; otherwise reject a concurrent `/tts` synthesis with HTTP 429 and a JSON error. Do not change successful audio responses.

- [ ] **Step 4: Run targeted tests**
  Run: `python -m pytest tests/test_dubbing_server.py -v`
  Expected: PASS.

### Task 4: Regression verification

**Files:**
- Modify: `.agents/superpowers/specs/2026-07-24-free-voiceover-fallback.md` (check off completed items)

- [ ] **Step 1: Run relevant Python tests**
  Run: `python -m pytest tests/test_dubbing_server.py tests/test_dubbing_auto.py -v`
  Expected: PASS.

- [ ] **Step 2: Inspect JavaScript syntax and behavior**
  Reload the unpacked extension and use a video page. Verify that `background.js` logs one failed Edge/local attempt, then voiceover status indicates the browser voice.

- [ ] **Step 3: Review working tree**
  Run: `git diff --check` and `git status --short`.

- [ ] **Step 4: Commit implementation**
  Stage only the modified fallback files and tests, then commit with `fix: fall back to browser voice when Edge TTS fails`.
