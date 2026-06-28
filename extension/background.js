/* MangaStream v2 — background service worker
 * Fixes:
 *   - Issue 2: Heartbeat ping every 25s prevents idle WS closure
 *   - Issue 6: Structured client-side error logging
 *   - Exponential backoff on reconnect (1s → 2s → 4s → max 30s)
 */

const WS_URL_KEY = "mangastream_ws_url";
const DEFAULT_WS  = "ws://localhost:8765";
const PING_MS     = 25_000;  // keep-alive interval
const MAX_BACKOFF = 30_000;

let ws          = null;
let sessionId   = null;
let pingTimer   = null;
let backoff     = 1000;
let pendingCallbacks = {};   // image_id -> port
let clientLog   = [];        // circular log for issue-6 diagnostics

function log(level, msg, extra = {}) {
  const entry = { ts: Date.now(), level, msg, ...extra };
  clientLog.push(entry);
  if (clientLog.length > 200) clientLog.shift();
  if (level === "error") console.error("[MangaStream]", msg, extra);
  else console.log("[MangaStream]", msg, extra);
}

// ── Session ID ─────────────────────────────────────────────────
function genSessionId() {
  return "tab-" + crypto.randomUUID().slice(0, 8);
}

async function getWsUrl() {
  return new Promise(resolve =>
    chrome.storage.local.get([WS_URL_KEY], r =>
      resolve((r[WS_URL_KEY] || DEFAULT_WS).replace(/\/$/, ""))
    )
  );
}

// ── Heartbeat ──────────────────────────────────────────────────
function startPing() {
  stopPing();
  pingTimer = setInterval(() => {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ cmd: "ping" }));
      log("debug", "ping sent");
    }
  }, PING_MS);
}
function stopPing() {
  if (pingTimer) { clearInterval(pingTimer); pingTimer = null; }
}

// ── Connect / Reconnect ────────────────────────────────────────
async function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;

  const base = await getWsUrl();
  sessionId = genSessionId();
  const url = `${base}/ws/${sessionId}`;
  log("info", "connecting", { url, sessionId });

  try {
    ws = new WebSocket(url);
  } catch (e) {
    log("error", "WebSocket constructor failed", { err: e.message });
    scheduleReconnect();

// ── fetch_image: CORS bypass for tainted canvas (Issue 5) ─────
// Content script calls chrome.runtime.sendMessage({type:"fetch_image", url})
// We fetch the URL from the background context (no CORS restriction)
// and return base64.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "fetch_image") return false;
  const url = msg.url;
  if (!url) { sendResponse({ b64: null }); return false; }

  fetch(url, { mode: "cors", credentials: "omit" })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then(blob => new Promise((res, rej) => {
      const reader = new FileReader();
      reader.onload  = () => res(reader.result.split(",")[1]);
      reader.onerror = rej;
      reader.readAsDataURL(blob);
    }))
    .then(b64 => sendResponse({ b64 }))
    .catch(e => {
      log("error", "fetch_image failed", { url, err: e.message });
      sendResponse({ b64: null });
    });

  return true;  // keep message channel open for async response
});
    return;
  }

  ws.onopen = () => {
    log("info", "WS open", { sessionId });
    backoff = 1000;   // reset on success
    startPing();
    broadcastStatus("connected");
  };

  ws.onmessage = (evt) => {
    let msg;
    try { msg = JSON.parse(evt.data); } catch { return; }

    log("debug", "ws message", { type: msg.type, image_id: msg.image_id });

    if (msg.type === "pong") return;  // heartbeat reply

    const port = pendingCallbacks[msg.image_id];
    if (port) {
      try { port.postMessage({ type: "ws_message", msg }); } catch { /* port closed */ }
      if (msg.type === "result" || msg.type === "error") {
        delete pendingCallbacks[msg.image_id];
      }
    }
  };

  ws.onclose = (evt) => {
    log("warn", "WS closed", { code: evt.code, reason: evt.reason, wasClean: evt.wasClean });
    stopPing();
    broadcastStatus("disconnected");
    // Notify all pending callbacks so content scripts don't hang
    for (const [id, port] of Object.entries(pendingCallbacks)) {
      try {
        port.postMessage({ type: "ws_message", msg: {
          type: "error", image_id: id,
          message: `WebSocket closed (code=${evt.code})`, fallback: "retry"
        }});
      } catch {}
    }
    pendingCallbacks = {};
    scheduleReconnect();

// ── fetch_image: CORS bypass for tainted canvas (Issue 5) ─────
// Content script calls chrome.runtime.sendMessage({type:"fetch_image", url})
// We fetch the URL from the background context (no CORS restriction)
// and return base64.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "fetch_image") return false;
  const url = msg.url;
  if (!url) { sendResponse({ b64: null }); return false; }

  fetch(url, { mode: "cors", credentials: "omit" })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then(blob => new Promise((res, rej) => {
      const reader = new FileReader();
      reader.onload  = () => res(reader.result.split(",")[1]);
      reader.onerror = rej;
      reader.readAsDataURL(blob);
    }))
    .then(b64 => sendResponse({ b64 }))
    .catch(e => {
      log("error", "fetch_image failed", { url, err: e.message });
      sendResponse({ b64: null });
    });

  return true;  // keep message channel open for async response
});
  };

  ws.onerror = (evt) => {
    log("error", "WS error", { sessionId });
    // onclose fires after onerror; reconnect handled there
  };
}

function scheduleReconnect() {
  log("info", "reconnect scheduled", { backoff });
  setTimeout(() => connect(), backoff);
  backoff = Math.min(backoff * 2, MAX_BACKOFF);
}

function broadcastStatus(status) {
  chrome.runtime.sendMessage({ type: "ws_status", status }).catch(() => {});
}

// ── Port message handler ───────────────────────────────────────
chrome.runtime.onConnect.addListener((port) => {
  port.onMessage.addListener(async (msg) => {

    if (msg.type === "translate") {
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        await connect();

// ── fetch_image: CORS bypass for tainted canvas (Issue 5) ─────
// Content script calls chrome.runtime.sendMessage({type:"fetch_image", url})
// We fetch the URL from the background context (no CORS restriction)
// and return base64.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "fetch_image") return false;
  const url = msg.url;
  if (!url) { sendResponse({ b64: null }); return false; }

  fetch(url, { mode: "cors", credentials: "omit" })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then(blob => new Promise((res, rej) => {
      const reader = new FileReader();
      reader.onload  = () => res(reader.result.split(",")[1]);
      reader.onerror = rej;
      reader.readAsDataURL(blob);
    }))
    .then(b64 => sendResponse({ b64 }))
    .catch(e => {
      log("error", "fetch_image failed", { url, err: e.message });
      sendResponse({ b64: null });
    });

  return true;  // keep message channel open for async response
});
        // If still not open after connect attempt, queue a retry message
        if (!ws || ws.readyState !== WebSocket.OPEN) {
          try {
            port.postMessage({ type: "ws_message", msg: {
              type: "error", image_id: msg.image_id,
              message: "Backend not reachable", fallback: "retry"
            }});
          } catch {}
          return;
        }
      }

      pendingCallbacks[msg.image_id] = port;
      log("info", "translate request queued", { image_id: msg.image_id });

      try {
        ws.send(JSON.stringify({
          cmd:        "translate",
          session_id: sessionId,
          image_id:   msg.image_id,
          image:      msg.image,
          config:     msg.config,
          api_keys:   msg.api_keys || {},
        }));
      } catch (e) {
        log("error", "ws.send failed", { err: e.message });
        delete pendingCallbacks[msg.image_id];
        try {
          port.postMessage({ type: "ws_message", msg: {
            type: "error", image_id: msg.image_id,
            message: e.message, fallback: "retry"
          }});
        } catch {}
      }

    } else if (msg.type === "ping") {
      port.postMessage({
        type: "status",
        connected: ws?.readyState === WebSocket.OPEN,
        sessionId,
      });

    } else if (msg.type === "get_log") {
      // Issue 6: expose client log to popup for diagnostics
      port.postMessage({ type: "log_data", log: clientLog.slice(-50) });
    }
  });

  port.onDisconnect.addListener(() => {
    // Clean up any callbacks registered by this port
    for (const [id, p] of Object.entries(pendingCallbacks)) {
      if (p === port) delete pendingCallbacks[id];
    }
  });
});

connect();

// ── fetch_image: CORS bypass for tainted canvas (Issue 5) ─────
// Content script calls chrome.runtime.sendMessage({type:"fetch_image", url})
// We fetch the URL from the background context (no CORS restriction)
// and return base64.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type !== "fetch_image") return false;
  const url = msg.url;
  if (!url) { sendResponse({ b64: null }); return false; }

  fetch(url, { mode: "cors", credentials: "omit" })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then(blob => new Promise((res, rej) => {
      const reader = new FileReader();
      reader.onload  = () => res(reader.result.split(",")[1]);
      reader.onerror = rej;
      reader.readAsDataURL(blob);
    }))
    .then(b64 => sendResponse({ b64 }))
    .catch(e => {
      log("error", "fetch_image failed", { url, err: e.message });
      sendResponse({ b64: null });
    });

  return true;  // keep message channel open for async response
});
