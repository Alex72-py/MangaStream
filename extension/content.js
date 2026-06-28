/* MangaStream v2 — content script
 * - Manual activation per site (toggle from popup or window event)
 * - IntersectionObserver pre-fetches images before scroll
 * - Canvas overlay renders translated text boxes
 * - WebSocket comms via background.js
 */
(() => {
  "use strict";

  let isActive = false;
  let pipeline = null; // loaded from chrome.storage
  let apiKeys  = {};
  let observer = null;
  const processed = new WeakSet();
  const overlays   = new WeakMap(); // img -> canvas

  // ── Load config ────────────────────────────────────────────────────────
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

  // ── Toggle ─────────────────────────────────────────────────────────────
  window.addEventListener("mangastream:toggle", () => {
    isActive = !isActive;
    if (isActive) startObserver();
    else stopObserver();
  });

  // ── IntersectionObserver ───────────────────────────────────────────────
  function startObserver() {
    observer = new IntersectionObserver(onVisible, {
      rootMargin: "200px",
      threshold:  0.01,
    });
    document.querySelectorAll("img").forEach(img => observer.observe(img));
    // Watch for dynamically added images
    new MutationObserver((muts) => {
      muts.forEach(m => m.addedNodes.forEach(n => {
        if (n.tagName === "IMG") observer.observe(n);
        else n.querySelectorAll?.("img").forEach(i => observer.observe(i));
      }));
    }).observe(document.body, { childList: true, subtree: true });
  }

  function stopObserver() {
    observer?.disconnect();
    observer = null;
    // Remove overlays
    document.querySelectorAll("canvas.mangastream-overlay").forEach(c => c.remove());
  }

  // ── Process visible image ──────────────────────────────────────────────
  function onVisible(entries) {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const img = entry.target;
      if (processed.has(img) || img.width < 200 || img.height < 200) continue;
      processed.add(img);
      observer?.unobserve(img);
      processImage(img);
    }
  }

  function processImage(img) {
    // Convert img to base64 via canvas
    const cv = document.createElement("canvas");
    cv.width  = img.naturalWidth  || img.width;
    cv.height = img.naturalHeight || img.height;
    const ctx = cv.getContext("2d");
    try {
      ctx.drawImage(img, 0, 0);
    } catch (e) {
      return; // CORS-tainted image
    }
    const b64 = cv.toDataURL("image/png").split(",")[1];

    const imageId = "img-" + Math.random().toString(36).slice(2, 10);
    const port = chrome.runtime.connect({ name: "mangastream" });

    port.postMessage({
      type:     "translate",
      image_id: imageId,
      image:    b64,
      config:   pipeline || {},
      api_keys: apiKeys,
    });

    port.onMessage.addListener(({ msg }) => {
      if (msg.type === "result" && msg.image_id === imageId) {
        if (msg.rendered_image) {
          swapImage(img, msg.rendered_image);
        } else {
          drawOverlay(img, msg.translations || []);
        }
        port.disconnect();
      } else if (msg.type === "error" && msg.image_id === imageId) {
        console.warn("[MangaStream] translate error:", msg.message);
        port.disconnect();
      }
    });
  }

  // ── Swap image with rendered version ──────────────────────────────────
  function swapImage(img, b64) {
    img.src = "data:image/png;base64," + b64;
  }

  // ── Canvas overlay ─────────────────────────────────────────────────────
  function drawOverlay(img, translations) {
    if (!translations.length) return;

    // Remove existing overlay for this image
    overlays.get(img)?.remove();

    const canvas = document.createElement("canvas");
    canvas.className = "mangastream-overlay";
    canvas.width  = img.offsetWidth  || img.width;
    canvas.height = img.offsetHeight || img.height;

    // Position over the image
    const rect = img.getBoundingClientRect();
    const scX  = canvas.width  / (img.naturalWidth  || img.width);
    const scY  = canvas.height / (img.naturalHeight || img.height);

    Object.assign(canvas.style, {
      position:  "absolute",
      top:       img.offsetTop  + "px",
      left:      img.offsetLeft + "px",
      width:     img.offsetWidth  + "px",
      height:    img.offsetHeight + "px",
      pointerEvents: "none",
      zIndex:    "9999",
    });

    if (!img.parentElement.style.position || img.parentElement.style.position === "static") {
      img.parentElement.style.position = "relative";
    }
    img.parentElement.appendChild(canvas);
    overlays.set(img, canvas);

    const ctx = canvas.getContext("2d");

    for (const box of translations) {
      const x = box.x * scX;
      const y = box.y * scY;
      const w = box.width  * scX;
      const h = box.height * scY;
      const text = box.translated_text || box.text || "";
      if (!text) continue;

      // White fill to erase original text
      ctx.fillStyle = "rgba(255,255,255,0.92)";
      ctx.fillRect(x, y, w, h);

      // Auto-fit font
      let fontSize = Math.min(h * 0.7, w / Math.max(1, text.length) * 1.6, 18);
      fontSize = Math.max(fontSize, 8);
      ctx.font = `bold ${fontSize}px "Comic Sans MS", cursive, sans-serif`;
      ctx.fillStyle = box.color || "#000";
      ctx.textBaseline = "top";

      // Word-wrap
      const words = text.split(" ");
      let line = "";
      let lineY = y + 2;
      for (const word of words) {
        const test = line + (line ? " " : "") + word;
        if (ctx.measureText(test).width > w - 4 && line) {
          ctx.fillText(line, x + 2, lineY);
          lineY += fontSize + 2;
          line = word;
          if (lineY + fontSize > y + h) break;
        } else {
          line = test;
        }
      }
      if (line) ctx.fillText(line, x + 2, lineY);
    }
  }

  // Reposition overlays on resize/scroll
  window.addEventListener("resize", () => {
    document.querySelectorAll("canvas.mangastream-overlay").forEach(c => c.remove());
  });
})();
