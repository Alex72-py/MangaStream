/* MangaStream v2 — content script
 * Fixes:
 *   - Issue 5: CORS/taint bypass — background fetches image data,
 *     no canvas.toDataURL on cross-origin images
 *   - Issue 2: Per-image 60s timeout prevents queue stalls
 */
(() => {
  "use strict";

  let isActive  = false;
  let pipeline  = null;
  let apiKeys   = {};
  let observer  = null;
  const processed = new WeakSet();
  const overlays   = new WeakMap(); // img -> canvas

  // ── Config ───────────────────────────────────────────────────
  function loadConfig() {
    chrome.storage.local.get(null, (cfg) => {
      pipeline = cfg.pipeline || null;
      apiKeys  = {
        google:     cfg.key_google     || "",
        openrouter: cfg.key_openrouter || "",
        nvidia:     cfg.key_nvidia     || "",
      };
    });
  }
  loadConfig();
  chrome.storage.onChanged.addListener(loadConfig);

  // ── Toggle ──────────────────────────────────────────────────
  window.addEventListener("mangastream:toggle", () => {
    isActive = !isActive;
    if (isActive) startObserver();
    else stopObserver();
  });

  // ── IntersectionObserver ────────────────────────────────────
  function startObserver() {
    observer = new IntersectionObserver(onVisible, {
      rootMargin: "300px",
      threshold:  0.01,
    });
    document.querySelectorAll("img").forEach(img => observer.observe(img));

    const mutObs = new MutationObserver((muts) => {
      muts.forEach(m => m.addedNodes.forEach(n => {
        if (n.tagName === "IMG") observer.observe(n);
        else n.querySelectorAll?.("img").forEach(i => observer.observe(i));
      }));
    });
    mutObs.observe(document.body, { childList: true, subtree: true });
  }

  function stopObserver() {
    observer?.disconnect();
    observer = null;
    document.querySelectorAll("canvas.mangastream-overlay").forEach(c => c.remove());
  }

  // ── Visible entry ────────────────────────────────────────────
  function onVisible(entries) {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const img = entry.target;
      if (processed.has(img) || img.width < 150 || img.height < 150) continue;
      processed.add(img);
      observer?.unobserve(img);
      processImage(img);
    }
  }

  // ── Image → base64 (CORS-safe via background fetch) ─────────
  async function getImageBase64(img) {
    // Strategy 1: try canvas (works for same-origin)
    const cv = document.createElement("canvas");
    cv.width  = img.naturalWidth  || img.width;
    cv.height = img.naturalHeight || img.height;
    const ctx = cv.getContext("2d");
    try {
      ctx.drawImage(img, 0, 0);
      return cv.toDataURL("image/png").split(",")[1];
    } catch (_) {
      // Tainted canvas (cross-origin) — fall through to background fetch
    }

    // Strategy 2: ask background to fetch the image bytes
    const src = img.currentSrc || img.src;
    if (!src || src.startsWith("data:")) return null;

    return new Promise((resolve) => {
      chrome.runtime.sendMessage(
        { type: "fetch_image", url: src },
        (response) => {
          if (chrome.runtime.lastError || !response?.b64) {
            resolve(null);
          } else {
            resolve(response.b64);
          }
        }
      );
    });
  }

  // ── Process image ────────────────────────────────────────────
  async function processImage(img) {
    let b64;
    try {
      b64 = await getImageBase64(img);
    } catch (e) {
      console.warn("[MangaStream] image capture failed:", e);
      return;
    }
    if (!b64) {
      console.warn("[MangaStream] could not get base64 for", img.src);
      return;
    }

    const imageId = "img-" + Math.random().toString(36).slice(2, 10);
    const port = chrome.runtime.connect({ name: "mangastream" });

    // Issue 2 fix: 60s timeout per image so queue never stalls
    const timeout = setTimeout(() => {
      console.warn("[MangaStream] timeout for", imageId);
      try { port.disconnect(); } catch {}
    }, 60_000);

    port.postMessage({
      type:     "translate",
      image_id: imageId,
      image:    b64,
      config:   pipeline || {},
      api_keys: apiKeys,
    });

    port.onMessage.addListener(({ msg }) => {
      if (!msg || msg.image_id !== imageId) return;
      clearTimeout(timeout);

      if (msg.type === "result") {
        if (msg.rendered_image) {
          swapImage(img, msg.rendered_image);
        } else {
          drawOverlay(img, msg.translations || []);
        }
        port.disconnect();
      } else if (msg.type === "error") {
        console.warn("[MangaStream] error:", msg.message, "fallback:", msg.fallback);
        port.disconnect();
      }
    });

    port.onDisconnect.addListener(() => clearTimeout(timeout));
  }

  // ── Swap image with AI-rendered version ──────────────────────
  function swapImage(img, b64) {
    img.src = "data:image/png;base64," + b64;
  }

  // ── Canvas text overlay ──────────────────────────────────────
  function drawOverlay(img, translations) {
    if (!translations.length) return;

    overlays.get(img)?.remove();

    const canvas = document.createElement("canvas");
    canvas.className = "mangastream-overlay";

    const natW = img.naturalWidth  || img.offsetWidth;
    const natH = img.naturalHeight || img.offsetHeight;
    canvas.width  = natW;
    canvas.height = natH;

    const scX = natW  / (img.naturalWidth  || natW);
    const scY = natH  / (img.naturalHeight || natH);

    Object.assign(canvas.style, {
      position:      "absolute",
      top:           img.offsetTop  + "px",
      left:          img.offsetLeft + "px",
      width:         img.offsetWidth  + "px",
      height:        img.offsetHeight + "px",
      pointerEvents: "none",
      zIndex:        "9999",
    });

    const parent = img.parentElement;
    if (!parent) return;
    if (getComputedStyle(parent).position === "static") {
      parent.style.position = "relative";
    }
    parent.appendChild(canvas);
    overlays.set(img, canvas);

    const ctx = canvas.getContext("2d");
    for (const box of translations) {
      const x = (box.x || 0) * scX;
      const y = (box.y || 0) * scY;
      const w = (box.width  || 80) * scX;
      const h = (box.height || 20) * scY;
      const text = box.translated_text || box.text || "";
      if (!text) continue;

      ctx.fillStyle = "rgba(255,255,255,0.93)";
      ctx.fillRect(x, y, w, h);

      let fontSize = Math.min(h * 0.65, w / Math.max(text.length * 0.55, 1), 18);
      fontSize = Math.max(Math.floor(fontSize), 7);
      ctx.font = `bold ${fontSize}px "Comic Sans MS", cursive, sans-serif`;
      ctx.fillStyle = box.color || "#111";
      ctx.textBaseline = "top";

      const words = text.split(" ");
      let line = "";
      let lineY = y + 2;
      for (const word of words) {
        const test = line ? line + " " + word : word;
        if (ctx.measureText(test).width > w - 4 && line) {
          ctx.fillText(line, x + 2, lineY);
          lineY += fontSize + 2;
          line = word;
          if (lineY + fontSize > y + h) break;
        } else {
          line = test;
        }
      }
      if (line && lineY + fontSize <= y + h) ctx.fillText(line, x + 2, lineY);
    }
  }

  window.addEventListener("resize", () => {
    document.querySelectorAll("canvas.mangastream-overlay").forEach(c => c.remove());
  });
})();
