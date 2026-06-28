/* MangaStream v2 — popup.js
 * Fixes:
 *   Issue 1:  Searchable model combobox (filter-as-you-type)
 *   Issue 3a: NIM validation with explicit 15s timeout
 *   Issue 3b: All three stage pickers populated on validate
 *   Issue 3c: Full model selection persisted to chrome.storage
 *   Issue 6:  Diagnostics log panel
 */

const $ = (id) => document.getElementById(id);

const STAGE_CATEGORY = {
  ocr:    "ocr",
  trans:  "translation",
  render: "image_gen",
};

const PRESETS = {
  free:    { ocr: { provider:"google",     model:"gemini-2.0-flash"                       }, trans: { provider:"openrouter", model:"google/gemini-2.0-flash-exp:free" }, render: { provider:"local",      model:"", enabled:false } },
  quality: { ocr: { provider:"google",     model:"gemini-2.5-pro"                         }, trans: { provider:"openrouter", model:"anthropic/claude-sonnet-4-6"        }, render: { provider:"nvidia",     model:"", enabled:true  } },
  fast:    { ocr: { provider:"google",     model:"gemini-2.0-flash"                       }, trans: { provider:"google",     model:"gemini-2.0-flash"                   }, render: { provider:"local",      model:"", enabled:false } },
  nim:     { ocr: { provider:"nvidia",     model:""                                       }, trans: { provider:"nvidia",     model:""                                   }, render: { provider:"nvidia",     model:"", enabled:true  } },
};

// modelCache[provider][category] = [{ id, name, pricing_input, ... }, ...]
const modelCache = { google: {}, openrouter: {}, nvidia: {} };

// ── Searchable model combobox ─────────────────────────────────────────────
// Each stage has: a text search input, a hidden value input, a dropdown div

function buildDropdownItems(stage, provider, filter = "") {
  const cat      = STAGE_CATEGORY[stage];
  const allForCat = modelCache[provider]?.[cat] || [];
  const fl        = filter.toLowerCase();
  return fl
    ? allForCat.filter(m =>
        m.name.toLowerCase().includes(fl) || m.id.toLowerCase().includes(fl)
      )
    : allForCat;
}

function renderDropdown(stage, provider, filter = "") {
  const dd    = $(`dropdown_${stage}`);
  const items = buildDropdownItems(stage, provider, filter);
  dd.innerHTML = "";

  if (!items.length) {
    dd.innerHTML = `<div class="dd-empty">${
      filter ? "No match" : "Validate key first"
    }</div>`;
    return;
  }

  items.slice(0, 60).forEach(m => {
    const row = document.createElement("div");
    row.className = "dd-item";
    const price = m.pricing_input > 0
      ? `<span class="dd-price">$${m.pricing_input.toFixed(2)}/M</span>`
      : `<span class="dd-price free">free</span>`;
    row.innerHTML = `<span class="dd-name">${m.name}</span>${price}`;
    row.title = m.id;
    row.addEventListener("mousedown", (e) => {
      e.preventDefault();
      selectModel(stage, m.id, m.name);
    });
    dd.appendChild(row);
  });

  if (items.length > 60) {
    const note = document.createElement("div");
    note.className = "dd-empty";
    note.textContent = `${items.length - 60} more — type to filter`;
    dd.appendChild(note);
  }
}

function selectModel(stage, id, name) {
  const searchEl = document.querySelector(`.model-search[data-stage="${stage}"]`);
  const valueEl  = $(`${stage}_model`);
  const dd       = $(`dropdown_${stage}`);
  if (searchEl) searchEl.value = name || id;
  if (valueEl)  valueEl.value  = id;
  if (dd)       dd.style.display = "none";
}

function getProviderForStage(stage) {
  const selId = stage === "trans" ? "trans_provider" : `${stage}_provider`;
  return $(selId)?.value || "google";
}

function initModelPickers() {
  document.querySelectorAll(".model-search").forEach(input => {
    const stage = input.dataset.stage;

    input.addEventListener("focus", () => {
      const provider = getProviderForStage(stage);
      const dd = $(`dropdown_${stage}`);
      renderDropdown(stage, provider, input.value);
      dd.style.display = "block";
    });

    input.addEventListener("input", () => {
      const provider = getProviderForStage(stage);
      renderDropdown(stage, provider, input.value);
      $(`dropdown_${stage}`).style.display = "block";
      $(`${stage}_model`).value = "";  // clear until user picks
    });

    input.addEventListener("blur", () => {
      setTimeout(() => { $(`dropdown_${stage}`).style.display = "none"; }, 150);
    });
  });

  // Re-render dropdown when provider select changes
  document.querySelectorAll(".provider-sel").forEach(sel => {
    sel.addEventListener("change", () => {
      // Figure out which stage this select controls
      const stage = sel.id.replace("_provider", "").replace("trans", "trans");
      const shortStage = sel.id === "trans_provider" ? "trans" : sel.id.replace("_provider","");
      const searchEl = document.querySelector(`.model-search[data-stage="${shortStage}"]`);
      if (searchEl) { searchEl.value = ""; }
      const valueEl = $(`${shortStage}_model`);
      if (valueEl) valueEl.value = "";
      renderDropdown(shortStage, sel.value, "");
    });
  });
}

// ── After validation: populate ALL stages for the provider ────────────────
function populateAllStages(provider, models) {
  const categories = ["ocr", "translation", "image_gen", "vision", "chat"];

  // Group by category
  const byCategory = {};
  for (const cat of categories) byCategory[cat] = [];
  for (const m of models) {
    for (const cat of (m.categories || [])) {
      if (byCategory[cat]) byCategory[cat].push(m);
    }
  }

  // Store in cache
  modelCache[provider] = byCategory;

  // Refresh any stage whose current provider matches
  const stageProviderMap = {
    ocr:    $("ocr_provider")?.value,
    trans:  $("trans_provider")?.value,
    render: $("render_provider")?.value,
  };
  for (const [stage, stageProv] of Object.entries(stageProviderMap)) {
    if (stageProv === provider) {
      const searchEl = document.querySelector(`.model-search[data-stage="${stage}"]`);
      renderDropdown(stage, provider, searchEl?.value || "");
    }
  }
}

// ── Key validation ────────────────────────────────────────────────────────
async function validateKey(provider) {
  const keyEl    = $(`key_${provider}`);
  const statusEl = $(`status_${provider}`);
  const apiKey   = keyEl?.value.trim();
  if (!apiKey) { statusEl.textContent = "⚠ Enter key first"; return; }

  statusEl.textContent = "Validating…";
  statusEl.style.color = "#9ca3af";

  try {
    const controller = new AbortController();
    // Issue 3a: NIM can be slow — 15s timeout
    const timer = setTimeout(() => controller.abort(), 15_000);

    const r = await fetch(`${backendBase()}/validate-key`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ provider, api_key: apiKey }),
      signal:  controller.signal,
    });
    clearTimeout(timer);

    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();

    if (!data.valid) {
      statusEl.textContent = "✗ Invalid key";
      statusEl.style.color = "#f87171";
      return;
    }

    const count = data.models?.length || 0;
    statusEl.textContent = `✓ ${count} models`;
    statusEl.style.color = "#34d399";

    populateAllStages(provider, data.models || []);

  } catch (e) {
    const msg = e.name === "AbortError" ? "Timeout (15s)" : `✗ ${e.message}`;
    statusEl.textContent = msg;
    statusEl.style.color = "#f87171";
  }
}

// ── Storage helpers ───────────────────────────────────────────────────────
function backendBase() {
  return ($("backendUrl")?.value.trim() || "http://localhost:8765").replace(/\/$/, "");
}

function loadSettings() {
  chrome.storage.local.get(null, (cfg) => {
    if (cfg.key_google)         $("key_google").value         = cfg.key_google;
    if (cfg.key_openrouter)     $("key_openrouter").value     = cfg.key_openrouter;
    if (cfg.key_nvidia)         $("key_nvidia").value         = cfg.key_nvidia;
    if (cfg.backendUrl)         $("backendUrl").value         = cfg.backendUrl;
    if (cfg.inactivityMinutes)  $("inactivityMinutes").value  = cfg.inactivityMinutes;

    const p = cfg.pipeline;
    if (p) {
      // Provider selects
      if (p.ocr?.provider)         setSelectVal("ocr_provider",    p.ocr.provider);
      if (p.translation?.provider) setSelectVal("trans_provider",  p.translation.provider);
      if (p.render?.provider)      setSelectVal("render_provider", p.render.provider);

      // Checkboxes
      if (typeof p.ocr?.enabled    === "boolean") $("ocr_enabled").checked    = p.ocr.enabled;
      if (typeof p.render?.enabled === "boolean") $("render_enabled").checked = p.render.enabled;

      // Issue 3c: restore model search text + hidden value
      const stages = [
        { stage:"ocr",    model: p.ocr?.model    || "" },
        { stage:"trans",  model: p.translation?.model || "" },
        { stage:"render", model: p.render?.model  || "" },
      ];
      for (const { stage, model } of stages) {
        if (model) {
          const searchEl = document.querySelector(`.model-search[data-stage="${stage}"]`);
          const valueEl  = $(`${stage}_model`);
          if (searchEl) searchEl.value = model;   // show id as fallback text
          if (valueEl)  valueEl.value  = model;
        }
      }
    }
  });
}

function setSelectVal(id, val) {
  const el = $(id);
  if (!el || !val) return;
  for (const opt of el.options) {
    if (opt.value === val) { opt.selected = true; break; }
  }
}

function buildPipelineConfig() {
  return {
    ocr: {
      enabled:  $("ocr_enabled")?.checked ?? true,
      provider: $("ocr_provider")?.value  || "google",
      model:    $("ocr_model")?.value     || "",
    },
    translation: {
      enabled:  true,
      provider: $("trans_provider")?.value || "openrouter",
      model:    $("trans_model")?.value    || "",
    },
    render: {
      enabled:  $("render_enabled")?.checked ?? false,
      provider: $("render_provider")?.value  || "local",
      model:    $("render_model")?.value     || "",
    },
  };
}

function saveSettings() {
  const cfg = {
    key_google:        $("key_google")?.value.trim()        || "",
    key_openrouter:    $("key_openrouter")?.value.trim()    || "",
    key_nvidia:        $("key_nvidia")?.value.trim()        || "",
    backendUrl:        $("backendUrl")?.value.trim()        || "http://localhost:8765",
    inactivityMinutes: parseInt($("inactivityMinutes")?.value) || 15,
    pipeline:          buildPipelineConfig(),
  };
  chrome.storage.local.set(cfg, () => {
    const msg = $("saveMsg");
    msg.textContent = "Saved ✓";
    setTimeout(() => { msg.textContent = ""; }, 2000);
  });
  pushConfigToBackend(cfg);
}

async function pushConfigToBackend(cfg) {
  try {
    await fetch(`${backendBase()}/config`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({
        api_keys: {
          google:     cfg.key_google,
          openrouter: cfg.key_openrouter,
          nvidia:     cfg.key_nvidia,
        },
        inactivity_timeout: (cfg.inactivityMinutes || 15) * 60,
        defaults: cfg.pipeline,
      }),
    });
  } catch {}
}

// ── Backend ping ──────────────────────────────────────────────────────────
async function pingBackend() {
  const dot = $("statusDot");
  try {
    const r = await fetch(`${backendBase()}/health`, {
      signal: AbortSignal.timeout(3000)
    });
    dot.className = r.ok ? "dot on" : "dot err";
    dot.title     = r.ok ? "Backend online" : "Backend error";
  } catch {
    dot.className = "dot off";
    dot.title     = "Backend offline";
  }
}

// ── Preset ────────────────────────────────────────────────────────────────
function applyPreset(name) {
  const p = PRESETS[name];
  if (!p) return;
  setSelectVal("ocr_provider",    p.ocr.provider);
  setSelectVal("trans_provider",  p.trans.provider);
  setSelectVal("render_provider", p.render.provider);
  $("ocr_enabled").checked    = true;
  $("render_enabled").checked = p.render.enabled;
  if (p.ocr.model)    selectModel("ocr",    p.ocr.model,    p.ocr.model);
  if (p.trans.model)  selectModel("trans",  p.trans.model,  p.trans.model);
  if (p.render.model) selectModel("render", p.render.model, p.render.model);
  $("saveMsg").textContent = `Preset "${name}" applied`;
  setTimeout(() => { $("saveMsg").textContent = ""; }, 1500);
}

// ── Toggle translation on active tab ─────────────────────────────────────
function toggleTranslation() {
  chrome.tabs.query({ active: true, currentWindow: true }, ([tab]) => {
    if (!tab) return;
    chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => window.dispatchEvent(new CustomEvent("mangastream:toggle")),
    });
    const btn = $("toggleBtn");
    const nowActive = btn.dataset.active === "1";
    btn.dataset.active = nowActive ? "0" : "1";
    btn.textContent    = nowActive ? "▶ Start Translation" : "⏹ Stop Translation";
    btn.classList.toggle("active", !nowActive);
  });
}

// ── Diagnostics log (Issue 6) ─────────────────────────────────────────────
function showLog() {
  const out = $("logOutput");
  const port = chrome.runtime.connect({ name: "mangastream" });
  port.postMessage({ type: "get_log" });
  port.onMessage.addListener(({ type, log }) => {
    if (type === "log_data") {
      out.textContent = log.map(e =>
        `[${e.level}] ${new Date(e.ts).toISOString().slice(11,23)} ${e.msg}`
      ).join("\n");
      out.style.display = "block";
      port.disconnect();
    }
  });
}

// ── Init ──────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  initModelPickers();
  loadSettings();
  pingBackend();
  setInterval(pingBackend, 8000);

  $("toggleBtn").addEventListener("click", toggleTranslation);
  $("testBtn").addEventListener("click",   pingBackend);
  $("saveBtn").addEventListener("click",   saveSettings);
  $("showLogBtn")?.addEventListener("click", showLog);

  document.querySelectorAll(".btn.validate").forEach(btn => {
    btn.addEventListener("click", () => validateKey(btn.dataset.provider));
  });
  document.querySelectorAll(".btn.preset").forEach(btn => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });
});
