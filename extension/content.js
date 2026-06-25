/* MangaStream content script
 * --------------------------
 * - Asks once whether to activate live translation on the current page.
 * - Pre-translates images BEFORE they scroll into view (IntersectionObserver).
 * - Sends images to the local backend as base64 (no file ever downloaded).
 * - Swaps the image in-place when the translation returns.
 * - Sleeps after N minutes of inactivity and politely asks again.
 */

(() => {
  "use strict";

  let isActive = false;
  let backendUrl = "http://127.0.0.1:8000";
  let inactivityLimitMs = 15 * 60 * 1000; // default 15 min
  let minWidth = 300;
  let minHeight = 400;
  let lookaheadPx = 2000;
  let concurrency = 2;

  let inactivityTimer = null;
  let observer = null;
  let inFlight = 0;
  const queue = [];

  // ----------------------------- Settings ------------------------------ //
  function loadSettings() {
    return new Promise((resolve) => {
      try {
        chrome.storage.local.get(
          ["backendUrl", "inactivityMinutes", "minWidth", "minHeight", "lookaheadPx", "concurrency"],
          (res) => {
            if (res.backendUrl) backendUrl = res.backendUrl;
            if (res.inactivityMinutes) inactivityLimitMs = res.inactivityMinutes * 60 * 1000;
            if (res.minWidth) minWidth = res.minWidth;
            if (res.minHeight) minHeight = res.minHeight;
            if (res.lookaheadPx) lookaheadPx = res.lookaheadPx;
            if (res.concurrency) concurrency = res.concurrency;
            resolve();
          }
        );
      } catch (e) {
        resolve();
      }
    });
  }

  // --------------------------- Activation UI --------------------------- //
  function showPrompt(message) {
    if (document.getElementById("ms-prompt")) return;
    const wrap = document.createElement("div");
    wrap.id = "ms-prompt";
    wrap.className = "ms-prompt";
    wrap.innerHTML = `
      <div class="ms-prompt-card">
        <div class="ms-prompt-logo">MangaStream</div>
        <p class="ms-prompt-text">${message}</p>
        <div class="ms-prompt-actions">
          <button id="ms-start" class="ms-btn ms-btn-go">Start Reading</button>
          <button id="ms-close" class="ms-btn ms-btn-no">Not Now</button>
        </div>
      </div>`;
    document.body.appendChild(wrap);

    document.getElementById("ms-start").addEventListener("click", () => {
      wrap.remove();
      activate();
    });
    document.getElementById("ms-close").addEventListener("click", () => wrap.remove());
  }

  function showToast(text, ms = 2500) {
    const t = document.createElement("div");
    t.className = "ms-toast";
    t.textContent = text;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms);
  }

  // ----------------------------- Activation ---------------------------- //
  function activate() {
    isActive = true;
    showToast("MangaStream active — translating as you read.");
    startObserving();
    resetInactivityTimer();
  }

  function deactivate(askAgain) {
    isActive = false;
    if (observer) observer.disconnect();
    if (askAgain) showPrompt("Are you still reading? Reactivate MangaStream?");
  }

  // ------------------------- Inactivity tracking ----------------------- //
  function resetInactivityTimer() {
    if (!isActive) return;
    clearTimeout(inactivityTimer);
    inactivityTimer = setTimeout(() => deactivate(true), inactivityLimitMs);
  }

  // --------------------------- Image scanning -------------------------- //
  function isCandidate(img) {
    const w = img.naturalWidth || img.width;
    const h = img.naturalHeight || img.height;
    return w >= minWidth || h >= minHeight;
  }

  function startObserving() {
    if (observer) observer.disconnect();
    observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!isActive) return;
          const img = entry.target;
          if (entry.isIntersecting && !img.dataset.msState) {
            img.dataset.msState = "queued";
            enqueue(img);
          }
        });
      },
      { rootMargin: `${lookaheadPx}px 0px ${lookaheadPx}px 0px` }
    );

    document.querySelectorAll("img").forEach((img) => {
      if (isCandidate(img)) observer.observe(img);
    });

    // Watch for lazily-added images (infinite scroll readers).
    const mo = new MutationObserver((mutations) => {
      if (!isActive) return;
      mutations.forEach((m) => {
        m.addedNodes.forEach((node) => {
          if (node.tagName === "IMG" && isCandidate(node)) observer.observe(node);
          else if (node.querySelectorAll) {
            node.querySelectorAll("img").forEach((img) => {
              if (isCandidate(img)) observer.observe(img);
            });
          }
        });
      });
    });
    mo.observe(document.body, { childList: true, subtree: true });
  }

  // ----------------------- Translation queue --------------------------- //
  function enqueue(img) {
    queue.push(img);
    pump();
  }

  function pump() {
    while (inFlight < concurrency && queue.length > 0) {
      const img = queue.shift();
      translateImage(img);
    }
  }

  function imageToBase64(img) {
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth || img.width;
    canvas.height = img.naturalHeight || img.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0);
    return canvas.toDataURL("image/jpeg", 0.92);
  }

  async function translateImage(img) {
    inFlight++;
    img.dataset.msState = "processing";
    const prevFilter = img.style.filter;
    img.style.filter = "blur(4px)";
    img.style.transition = "filter 0.3s ease";

    try {
      let base64;
      try {
        base64 = imageToBase64(img);
      } catch (e) {
        // Cross-origin canvas taint: fall back to sending the URL to the backend.
        base64 = null;
      }

      const body = base64 ? { image_data: base64 } : { image_url: img.src };
      const resp = await fetch(`${backendUrl}/translate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      if (!resp.ok) throw new Error(`Backend ${resp.status}`);
      const data = await resp.json();
      if (data.translated_image) {
        img.src = data.translated_image;
        img.removeAttribute("srcset"); // prevent the browser re-swapping the original
      }
      img.dataset.msState = "done";
    } catch (err) {
      console.warn("[MangaStream] translate failed:", err.message);
      img.dataset.msState = ""; // allow retry on next intersection
    } finally {
      img.style.filter = prevFilter || "none";
      inFlight--;
      pump();
    }
  }

  // ------------------------- Activity listeners ------------------------ //
  ["scroll", "mousemove", "keydown", "touchstart"].forEach((evt) =>
    window.addEventListener(evt, resetInactivityTimer, { passive: true })
  );

  // ------------------------ Popup message bridge ----------------------- //
  chrome.runtime.onMessage.addListener((req, sender, sendResponse) => {
    if (req.action === "activate") {
      activate();
      sendResponse({ ok: true });
    } else if (req.action === "deactivate") {
      deactivate(false);
      showToast("MangaStream paused.");
      sendResponse({ ok: true });
    } else if (req.action === "status") {
      sendResponse({ active: isActive });
    }
    return true;
  });

  // ------------------------------- Boot -------------------------------- //
  loadSettings().then(() => {
    // Slight delay so the page's own images finish laying out.
    setTimeout(
      () => showPrompt("MangaStream detected manga/manhua. Activate live translation?"),
      1200
    );
  });
})();
