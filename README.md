# MangaStream

**Live, in-memory Japanese / Chinese → English translation for manga & manhua — right inside your browser.**

MangaStream reads the comic images on any website, translates the speech bubbles, erases the original text, and re-letters the page in English **without ever downloading the images to your device**. It works on **Desktop Chrome** and on **Android** via **Kiwi Browser**, and it is fully *Bring Your Own Model* (BYOM): plug in **Google AI Studio**, **OpenRouter**, **NVIDIA NIM**, or any OpenAI-compatible endpoint — use one, or mix and match per task.

<p align="center">
  <img src="docs/e2e_input.png" width="320" alt="Original Japanese page"/>
  &nbsp;&nbsp;➜&nbsp;&nbsp;
  <img src="docs/e2e_translated.png" width="320" alt="Translated English page"/>
</p>

---

## Highlights

- **Live, zero-friction reading.** Activate once per page, then just scroll. Pages are pre-translated *before* they reach the screen using an `IntersectionObserver` that looks ahead.
- **Nothing touches disk.** Every image is processed in RAM as a byte stream and swapped in place. No files are saved on your phone or PC.
- **Japanese *and* Chinese.** Source language is auto-detected, so manga and manhua both work.
- **Bring Your Own Model.** Choose a provider per pipeline step. Have only one API key? Run the whole thing on it. Have three? Split the work.
- **Credit-safe.** Translation auto-sleeps after a configurable inactivity timeout (default 15 min) and politely asks before resuming.
- **Faithful typesetting.** English text is word-wrapped, auto-sized, and centered inside each bubble with a manga lettering font.

---

## How it works

```
Browser extension                         Local backend (FastAPI)
─────────────────                         ───────────────────────
 scroll detected ─► grab image (base64) ─►  /translate
                                             │
                                             ├─ 1. Vision / OCR   → text + [x,y,w,h] boxes
                                             ├─ 2. Translation    → JA/ZH → EN
                                             ├─ 3. Cleaning       → erase original text
                                             └─ 4. Typesetting    → draw EN into bubbles
                                             │
 swap image in place ◄── translated image ◄──┘   (all in RAM, no disk)
```

Each step is routed to a provider you choose in the settings:

| Step | Built-in providers |
| :--- | :--- |
| **Vision / OCR** | Google AI Studio (Gemini), NVIDIA NIM, any OpenAI-compatible vision model |
| **Translation** | Google AI Studio, OpenRouter, NVIDIA NIM, any OpenAI-compatible model |
| **Cleaning** | Local content-aware fill (fast, free) or NVIDIA NIM inpainting |
| **Typesetting** | Built-in (local, no AI) |

---

## Quick start

### 1. Run the backend

**Option A — Docker (recommended):**

```bash
git clone https://github.com/Alex72-py/aria-termux.git mangastream
cd mangastream
docker compose up --build
```

**Option B — Python:**

```bash
cd backend
pip install -r requirements.txt
python main.py
```

The backend listens on `http://127.0.0.1:8000`. Confirm it is alive:

```bash
curl http://127.0.0.1:8000/health
# {"status":"ok","service":"MangaStream","version":"1.0.0"}
```

### 2. Install the extension

**Desktop Chrome / Edge / Brave**

1. Go to `chrome://extensions`.
2. Enable **Developer mode** (top-right).
3. Click **Load unpacked** and select the `extension/` folder.

**Android (Kiwi Browser)**

1. Install **Kiwi Browser** from the Play Store.
2. Zip the `extension/` folder (or clone the repo onto the phone).
3. Open Kiwi → menu → **Extensions** → **+ (from .zip / load)** and pick the folder/zip.

> On Android, point the extension's **Backend URL** at the machine running the
> backend (e.g. `http://<your-pc-lan-ip>:8000`) or run the backend on the phone
> itself with Termux.

### 3. Configure your model(s)

Click the MangaStream icon → **Providers & Routing**:

1. Paste whatever API key(s) you have (Google / OpenRouter / NVIDIA).
2. Pick which provider handles **Vision/OCR**, **Translation**, and **Cleaning**.
3. **Save Settings** (keys are stored on the backend, never in the page).

### 4. Read

Open a manga/manhua page. A prompt appears: **Start Reading**. That's it — scroll and the pages translate themselves.

---

## Bring Your Own Model (BYOM)

You are never locked into a provider. Three ways to set up:

| Recipe | Vision/OCR | Translation | Cleaning |
| :--- | :--- | :--- | :--- |
| **100% free, one key** | Google AI Studio | Google AI Studio | Local fill |
| **Best translation** | Google AI Studio | OpenRouter (Claude/Llama/…) | Local fill |
| **Premium visuals** | Google AI Studio | OpenRouter | NVIDIA NIM inpaint |

Any provider can also be a generic **OpenAI-compatible** endpoint (OpenAI, Groq, a local Ollama server, etc.) — just set the base URL, model name, and key. If a provider errors or times out, cleaning automatically falls back to the local filler so a page never fails to render.

See [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) for every option.

---

## Configuration file

`backend/config.json` is the single source of truth (the extension writes to it via `/config`):

```json
{
  "api_keys": { "google_ai_studio": "", "openrouter": "", "nvidia_nim": "" },
  "routing": {
    "vision_and_ocr": "google_ai_studio",
    "translation": "google_ai_studio",
    "cleaning": "local_inpaint"
  },
  "models": {
    "google_vision_model": "gemini-2.0-flash",
    "openrouter_model": "anthropic/claude-3.5-sonnet"
  }
}
```

---

## Fonts

A generic placeholder font ships in `backend/fonts/comic.ttf` so it works immediately. For an authentic look, drop a comic-lettering font you are licensed to use into that folder. See [`backend/fonts/README.md`](backend/fonts/README.md).

---

## Project structure

```
mangastream/
├── backend/
│   ├── main.py              # FastAPI orchestrator (in-memory pipeline)
│   ├── config_manager.py    # BYOM config load/save
│   ├── config.json          # User settings & keys
│   ├── connectors/
│   │   ├── google_api.py        # Gemini OCR + translation
│   │   ├── openrouter_api.py    # OpenRouter translation
│   │   ├── nvidia_api.py        # NVIDIA NIM (inpaint + optional vision/translate)
│   │   ├── openai_compatible.py # Universal OpenAI-style connector
│   │   └── typesetter.py        # Local cleaning + EN typesetting
│   ├── fonts/
│   ├── Dockerfile
│   └── requirements.txt
├── extension/
│   ├── manifest.json        # Manifest V3
│   ├── content.js           # Smart auto-scroll + activation + inactivity
│   ├── popup.html/.js/.css  # Settings UI
│   └── background.js
├── docker-compose.yml
└── docs/
```

---

## Tech & API reference

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/health` | GET | Liveness check (extension status dot) |
| `/config` | GET | Current config with API keys masked |
| `/config` | POST | Update keys / routing / models |
| `/translate` | POST | `{ "image_data": "<base64>" }` → translated image |

---

## Disclaimer

MangaStream is a translation tool. Respect copyright and the terms of service of the sites you use it on, and only translate content you are legally allowed to access. The project bundles no proprietary fonts or models.

## License

[MIT](LICENSE).
