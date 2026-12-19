// API-ключи расширения должны лежать в chrome.storage.local, а не в sync:
// sync отправляет содержимое на серверы Google и на все устройства профиля.
// Запуск: node --test tests/test_storage_secrets.cjs
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SECRET_KEYS = ["deeplApiKey", "geminiApiKey", "azureSpeechKey", "azureTranslatorKey"];

function makeChrome() {
  const stores = { sync: {}, local: {} };
  const area = (name) => ({
    get: async (key) => (key in stores[name] ? { [key]: structuredClone(stores[name][key]) } : {}),
    set: async (obj) => { Object.assign(stores[name], structuredClone(obj)); },
  });
  return { stores, chrome: { storage: { sync: area("sync"), local: area("local") } } };
}

function loadStorage(chrome) {
  const src = fs.readFileSync(path.join(__dirname, "../extension/lib/storage.js"), "utf8");
  const ctx = { chrome, console, module: { exports: {} } };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return ctx;
}

test("saveSettings puts API keys in local and keeps them out of sync", async () => {
  const { stores, chrome } = makeChrome();
  const s = loadStorage(chrome);

  await s.saveSettings({ ...(await s.getSettings()), targetLang: "HE", geminiApiKey: "AIza-SECRET", deeplApiKey: "dl:fx" });

  assert.equal(stores.sync.settings.targetLang, "HE");
  for (const k of SECRET_KEYS) assert.equal(k in stores.sync.settings, false, `${k} утёк в sync`);
  assert.equal(stores.local.secrets.geminiApiKey, "AIza-SECRET");
  assert.equal(stores.local.secrets.deeplApiKey, "dl:fx");
});

test("getSettings migrates keys left in sync by old versions and wipes them there", async () => {
  const { stores, chrome } = makeChrome();
  stores.sync.settings = { targetLang: "RU", geminiApiKey: "OLD-KEY", theme: "light" };
  const s = loadStorage(chrome);

  const settings = await s.getSettings();

  assert.equal(settings.geminiApiKey, "OLD-KEY");
  assert.equal(settings.theme, "light");
  assert.equal(stores.local.secrets.geminiApiKey, "OLD-KEY");
  assert.equal("geminiApiKey" in stores.sync.settings, false, "ключ остался в sync");
});

test("round trip: saved settings come back whole, defaults fill the rest", async () => {
  const { chrome } = makeChrome();
  const s = loadStorage(chrome);

  await s.saveSettings({ targetLang: "DE", azureTranslatorKey: "az-1" });
  const back = await s.getSettings();

  assert.equal(back.targetLang, "DE");
  assert.equal(back.azureTranslatorKey, "az-1");
  assert.equal(back.geminiApiKey, "");
  assert.equal(back.ttsEnabled, true);
});
