/* MangaStream v2 — background service worker
 * Manages a single WebSocket connection per browser session.
 * Relays messages between content scripts and the Termux server.
 */

const WS_URL_KEY = "mangastream_ws_url";
const DEFAULT_WS = "ws://localhost:8765";

let ws = null;
let sessionId = null;
let pendingCallbacks = {}; // image_id -> port

// ── Connect / Reconnect ────────────────────────────────────────────────────
function genSessionId() {
  return "tab-" + Math.random().toString(36).slice(2, 10);
}

async function getWsUrl() {
  return new Promise(resolve => {
    chrome.storage.local.get([WS_URL_KEY], res =>
      resolve(res[WS_URL_KEY] || DEFAULT_WS)
    );
  });
}

async function connect() {
  if (ws && ws.readyState === WebSocket.OPEN) return;
  const url = await getWsUrl();
  sessionId = genSessionId();
  ws = new WebSocket(`${url}/ws/${sessionId}`);

  ws.onopen = () => {
    console.log("[MangaStream] WS connected:", sessionId);
    broadcastStatus("connected");
  };

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    const cb = pendingCallbacks[msg.image_id];
    if (cb) {
      cb.postMessage({ type: "ws_message", msg });
      if (msg.type === "result" || msg.type === "error") {
        delete pendingCallbacks[msg.image_id];
      }
    }
  };

  ws.onclose = () => {
    broadcastStatus("disconnected");
    setTimeout(connect, 3000);
  };

  ws.onerror = (err) => {
    console.warn("[MangaStream] WS error", err);
  };
}

function broadcastStatus(status) {
  chrome.runtime.sendMessage({ type: "ws_status", status }).catch(() => {});
}

// ── Message handler (from popup or content scripts) ────────────────────────
chrome.runtime.onConnect.addListener((port) => {
  port.onMessage.addListener(async (msg) => {
    if (msg.type === "translate") {
      if (!ws || ws.readyState !== WebSocket.OPEN) await connect();
      pendingCallbacks[msg.image_id] = port;
      ws.send(JSON.stringify({
        cmd: "translate",
        session_id: sessionId,
        image_id: msg.image_id,
        image: msg.image,
        config: msg.config,
        api_keys: msg.api_keys || {},
      }));
    } else if (msg.type === "ping") {
      port.postMessage({ type: "status", connected: ws?.readyState === WebSocket.OPEN });
    }
  });
});

// Start on install / browser launch
connect();
