/* MangaStream background service worker
 * Sets sensible defaults on install. Most logic lives in content.js/popup.js.
 */

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.get(null, (res) => {
    const defaults = {
      backendUrl: "http://127.0.0.1:8000",
      inactivityMinutes: 15,
      minWidth: 300,
      minHeight: 400,
      lookaheadPx: 2000,
      concurrency: 2,
    };
    const toSet = {};
    for (const [k, v] of Object.entries(defaults)) {
      if (res[k] === undefined) toSet[k] = v;
    }
    if (Object.keys(toSet).length) chrome.storage.local.set(toSet);
  });
});
