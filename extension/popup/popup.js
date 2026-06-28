/* MangaStream v2 — popup.js
 * Provider validation → model discovery → config save → pipeline presets
 */

const $ = (id) => document.getElementById(id);
const PRESETS = {
  free: {
    ocr:   { provider: "google",     model: "gemini-2.0-flash",                  enabled: true },
    trans: { provider: "openrouter", model: "google/gemini-2.0-flash-exp:free",  enabled: true },
    render:{ provider: "local",      model: "",                                   enabled: false },
  },
  quality: {
    ocr:   { provider: "google",     model: "gemini-2.5-pro",                    enabled: true },
    trans: { provider: "openrouter", model: "anthropic/claude-sonnet-4-6",        enabled: true },
    render:{ provider: "nvidia",     model: "",                                   enabled: true },
  },
  fast: {
    ocr:   { provider: "google",     model: "gemini-2.0-flash",                  enabled: true },
    trans: { provider: "google",     model: "gemini-2.0-flash",                  enabled: true },
    render:{ provider: "local",      model: "",                                   enabled: false },
  },
  nim: {
    ocr:   { provider: "nvidia",     model: "",                                   enabled: true },
    trans: { provider: "nvidia",     model: "",                                   enabled: true },
    render:{ provider: "nvidia",     model: "",                                   enabled: true },
  },
};

// Discovered models per provider, keyed by stage category
const modelCache = { google: {}, openrouter: {}, nvidia: {} };

// ── Storage helpers ────────────────────────────────────────────────────────
function loadSettings() {
  chrome.storage.local.get(null, (cfg) => {
    if (cfg.key_google)     $("key_google").value     = cfg.key_google;
    if (cfg.key_openrouter) $("key_openrouter").value = cfg.key_openrouter;
    if (cfg.key_nvidia)     $("key_nvidia").value     = cfg.key_nvidia;
    if (cfg.backendUrl)     $("backendUrl").value      = cfg.backendUrl;
    if (cfg.inactivityMinutes) $("inactivityMinutes").value = cfg.inactivityMinutes;

    if (cfg.pipeline) {
      const p = cfg.pipeline;
      $("ocr_enabled").checked  = p.ocr?.enabled  ?? true;
      $("render_enabled").checked = p.render?.enabled ?? false;
      setSelect("ocr_provider",   p.ocr?.provider);
      setSelect("trans_provider", p.translation?.provider);
      setSelect("render_provider",p.render?.provider);
    }
  });
}

function setSelect(id, val) {
  const el = $(id);
  if (!el || !val) return;
  [...el.options].forEach(o => { if (o.value === val) o.selected = true; });
}

function saveSettings() {
  const cfg = {
    key_google:         $("key_google").value.trim(),
    key_openrouter:     $("key_openrouter").value.trim(),
    key_nvidia:         $("key_nvidia").value.trim(),
    backendUrl:         $("backendUrl").value.trim(),
    inactivityMinutes:  parseInt($("inactivityMinutes").value) || 15,
    pipeline: buildPipelineConfig(),
  };
  chrome.storage.local.set(cfg, () => {
    $("saveMsg").textContent = "Saved ✓";
    setTimeout(() => { $("saveMsg").textContent = ""; }, 2000);
  });
  // Sync to backend
  pushConfigToBackend(cfg);
}

function buildPipelineConfig() {
  return {
    ocr: {
      enabled:  $("ocr_enabled").checked,
      provider: $("ocr_provider").value,
      model:    $("ocr_model").value,
    },
    translation: {
      enabled:  true,
      provider: $("trans_provider").value,
      model:    $("trans_model").value,
    },
    render: {
      enabled:  $("render_enabled").checked,
      provider: $("render_provider").value,
      model:    $("render_model").value,
    },
  };
}

// ── Backend API helpers ────────────────────────────────────────────────────
function backendBase() {
  return ($("backendUrl").value.trim() || "http://localhost:8765").replace(/\/$/, "");
}

async function pingBackend() {
  try {
    const r = await fetch(`${backendBase()}/health`, { signal: AbortSignal.timeout(3000) });
    const dot = $("statusDot");
    if (r.ok) {
      dot.className = "dot on"; dot.title = "Backend online";
    } else {
      dot.className = "dot off"; dot.title = "Backend error";
    }
  } catch {
    $("statusDot").className = "dot off";
    $("statusDot").title = "Backend offline";
  }
}

async function pushConfigToBackend(cfg) {
  try {
    await fetch(`${backendBase()}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        api_keys: {
          google:     cfg.key_google,
          openrouter: cfg.key_openrouter,
          nvidia:     cfg.key_nvidia,
        },
        inactivity_timeout: (cfg.inactivityMinutes || 15) * 60,
        defaults: cfg.pipeline,
      }),
    });
  } catch (e) {
    console.warn("[MangaStream] pushConfigToBackend:", e);
  }
}

// ── Key validation + model discovery ──────────────────────────────────────
async function validateKey(provider) {
  const keyEl = $(`key_${provider}`);
  const statusEl = $(`status_${provider}`);
  const apiKey = keyEl.value.trim();
  if (!apiKey) { statusEl.textContent = "⚠ Enter a key first"; return; }

  statusEl.textContent = "Validating…";
  try {
    const r = await fetch(`${backendBase()}/validate-key`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, api_key: apiKey }),
    });
    const data = await r.json();
    if (!data.valid) {
      statusEl.textContent = "✗ Invalid key";
      return;
    }
    statusEl.textContent = `✓ ${data.models.length} models`;
    populateModelDropdowns(provider, data.models);
  } catch (e) {
    statusEl.textContent = "✗ Backend unreachable";
  }
}

function populateModelDropdowns(provider, models) {
  const stageMap = {
    ocr:         { selectId: "ocr_model",    providerSelectId: "ocr_provider",   category: "ocr" },
    translation: { selectId: "trans_model",  providerSelectId: "trans_provider", category: "translation" },
    render:      { selectId: "render_model", providerSelectId: "render_provider",category: "image_gen" },
  };

  for (const [stage, { selectId, providerSelectId, category }] of Object.entries(stageMap)) {
    const providerSelect = $(providerSelectId);
    if (!providerSelect || providerSelect.value !== provider) continue;

    const filtered = models.filter(m => m.categories.includes(category));
    if (!filtered.length) continue;

    const sel = $(selectId);
    sel.innerHTML = "";
    filtered.forEach(m => {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = `${m.name}${m.pricing_input > 0 ? ` ($${m.pricing_input.toFixed(2)}/M)` : " (free?)"}`;
      sel.appendChild(opt);
    });
  }
}

// ── Presets ────────────────────────────────────────────────────────────────
function applyPreset(name) {
  const p = PRESETS[name];
  if (!p) return;
  setSelect("ocr_provider",    p.ocr.provider);
  setSelect("trans_provider",  p.trans.provider);
  setSelect("render_provider", p.render.provider);
  $("ocr_enabled").checked    = p.ocr.enabled;
  $("render_enabled").checked = p.render.enabled;
  $("saveMsg").textContent = `Preset "${name}" applied`;
  setTimeout(() => { $("saveMsg").textContent = ""; }, 1500);
}

// ── Toggle active tab ──────────────────────────────────────────────────────
function toggleTranslation() {
  chrome.tabs.query({ active: true, currentWindow: true }, ([tab]) => {
    if (!tab) return;
    chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        window.dispatchEvent(new CustomEvent("mangastream:toggle"));
      },
    });
    const btn = $("toggleBtn");
    const active = btn.textContent.includes("Stop");
    btn.textContent = active ? "▶ Start Translation" : "⏹ Stop Translation";
    btn.classList.toggle("active", !active);
  });
}

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  loadSettings();
  pingBackend();
  setInterval(pingBackend, 5000);

  $("toggleBtn").addEventListener("click", toggleTranslation);
  $("testBtn").addEventListener("click", pingBackend);
  $("saveBtn").addEventListener("click", saveSettings);

  document.querySelectorAll(".btn.validate").forEach(btn => {
    btn.addEventListener("click", () => validateKey(btn.dataset.provider));
  });

  document.querySelectorAll(".btn.preset").forEach(btn => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });

  // Re-populate model dropdowns when provider select changes
  ["ocr_provider", "trans_provider", "render_provider"].forEach(id => {
    $(id)?.addEventListener("change", () => {
      // Clear model dropdown on provider switch
      const modelId = id.replace("_provider", "_model");
      const sel = $(modelId);
      if (sel) sel.innerHTML = '<option value="">— validate key first —</option>';
    });
  });
});
