/* MangaStream popup logic
 * - Loads/saves local settings (chrome.storage)
 * - Syncs API keys/routing/models to the backend (/config)
 * - Starts/stops live translation on the active tab
 * - Pings /health to show backend status
 */

const $ = (id) => document.getElementById(id);

const els = {
  toggleBtn: $("toggleBtn"),
  testBtn: $("testBtn"),
  saveCfg: $("saveCfg"),
  statusDot: $("statusDot"),
  saveMsg: $("saveMsg"),
  backendUrl: $("backendUrl"),
  inactivityMinutes: $("inactivityMinutes"),
  key_google: $("key_google"),
  key_openrouter: $("key_openrouter"),
  key_nvidia: $("key_nvidia"),
  route_vision: $("route_vision"),
  route_translation: $("route_translation"),
  route_cleaning: $("route_cleaning"),
  model_openrouter: $("model_openrouter"),
  model_google: $("model_google"),
  model_nvidia_vision: $("model_nvidia_vision"),
  model_nvidia_translation: $("model_nvidia_translation"),
};

let active = false;

function getBackend() {
  return (els.backendUrl.value || "http://127.0.0.1:8000").replace(/\/+$/, "");
}

function setMsg(text, ok) {
  els.saveMsg.textContent = text;
  els.saveMsg.className = "msg " + (ok ? "ok" : "err");
}

// ----------------------------- Load state ----------------------------- //
function loadLocal() {
  chrome.storage.local.get(
    ["backendUrl", "inactivityMinutes", "routing", "models"],
    (res) => {
      els.backendUrl.value = res.backendUrl || "http://127.0.0.1:8000";
      els.inactivityMinutes.value = res.inactivityMinutes || 15;
      if (res.routing) {
        els.route_vision.value = res.routing.vision_and_ocr || "google_ai_studio";
        els.route_translation.value = res.routing.translation || "google_ai_studio";
        els.route_cleaning.value = res.routing.cleaning || "local_inpaint";
      }
      if (res.models) {
        els.model_openrouter.value = res.models.openrouter_model || "";
        els.model_google.value = res.models.google_vision_model || "";
        els.model_nvidia_vision.value = res.models.nvidia_vision_model || "";
        els.model_nvidia_translation.value = res.models.nvidia_translation_model || "";
      }
    }
  );
}

// ------------------------------ Health -------------------------------- //
async function checkHealth() {
  try {
    const r = await fetch(`${getBackend()}/health`, { cache: "no-store" });
    els.statusDot.className = "status-dot " + (r.ok ? "on" : "off");
    return r.ok;
  } catch {
    els.statusDot.className = "status-dot off";
    return false;
  }
}

// ------------------------------ Save cfg ------------------------------ //
async function saveSettings() {
  // 1. Persist UI-side settings locally (used by content.js).
  const localCfg = {
    backendUrl: getBackend(),
    inactivityMinutes: Number(els.inactivityMinutes.value) || 15,
    routing: {
      vision_and_ocr: els.route_vision.value,
      translation: els.route_translation.value,
      cleaning: els.route_cleaning.value,
    },
    models: {
      openrouter_model: els.model_openrouter.value,
      google_vision_model: els.model_google.value,
      google_translation_model: els.model_google.value,
      nvidia_vision_model: els.model_nvidia_vision.value,
      nvidia_translation_model: els.model_nvidia_translation.value,
    },
  };
  chrome.storage.local.set(localCfg);

  // 2. Push secrets + routing to the backend config.
  const backendCfg = { routing: localCfg.routing, models: localCfg.models, api_keys: {} };
  if (els.key_google.value) backendCfg.api_keys.google_ai_studio = els.key_google.value;
  if (els.key_openrouter.value) backendCfg.api_keys.openrouter = els.key_openrouter.value;
  if (els.key_nvidia.value) backendCfg.api_keys.nvidia_nim = els.key_nvidia.value;

  try {
    const r = await fetch(`${getBackend()}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config: backendCfg }),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    setMsg("Saved. Keys stored on the backend.", true);
    // Clear key fields so they aren't shown again (backend masks them).
    els.key_google.value = els.key_openrouter.value = els.key_nvidia.value = "";
  } catch (e) {
    setMsg(`Saved locally, but backend not reachable (${e.message}).`, false);
  }
}

// --------------------------- Activation ------------------------------- //
async function sendToTab(action) {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;
  try {
    await chrome.tabs.sendMessage(tab.id, { action });
  } catch {
    // Content script may not be injected on this page (e.g., chrome:// pages).
    setMsg("Open a manga/manhua web page first.", false);
  }
}

function toggleActive() {
  active = !active;
  els.toggleBtn.textContent = active ? "Pause" : "Start Reading";
  sendToTab(active ? "activate" : "deactivate");
}

// ------------------------------ Wire up ------------------------------- //
els.saveCfg.addEventListener("click", saveSettings);
els.testBtn.addEventListener("click", async () => {
  const ok = await checkHealth();
  setMsg(ok ? "Backend is online." : "Backend offline. Start it with: python main.py", ok);
});
els.toggleBtn.addEventListener("click", toggleActive);

loadLocal();
checkHealth();
setInterval(checkHealth, 5000);
