# MangaStream v2

> Live, in-memory JA/ZH → EN manga & manhua translator.  
> Runs on Termux (Python) + Chrome/Kiwi Browser (extension).  
> Bring your own model: Google AI Studio, OpenRouter, NVIDIA NIM.

---

## Architecture

```
┌──────────────────┐     WebSocket      ┌────────────────────────────────┐
│  Browser         │◄──────────────────►│  Termux Server (Python)        │
│  Extension       │   JSON + base64    │  - FastAPI + WebSocket          │
│  (Vanilla JS)    │                    │  - SessionManager               │
└──────────────────┘                    │  - PipelineEngine               │
                                        │  - GoogleAIStudio / OpenRouter  │
                                        │  - NVIDIA NIM (all models)      │
                                        │  - LocalOverlay (PIL fallback)  │
                                        └────────────────────────────────┘
```

### Pipeline Stages

| Stage | Required | Default Provider | Fallback |
|-------|----------|-----------------|---------|
| OCR | No | Google (Gemini Flash) | Skip → vision-direct |
| Translation | **YES** | OpenRouter | None (fails gracefully) |
| Render | No | Local PIL overlay | Always available |

All three providers (Google, OpenRouter, NVIDIA NIM) support every applicable stage.

---

## Quick Start

### 1. Termux — install & run

```bash
pkg install python python-pip
cd MangaStream/server
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8765
```

### 2. Extension — load in Chrome / Kiwi

1. Open `chrome://extensions` → Enable Developer Mode
2. Load unpacked → select the `extension/` folder
3. Click the MangaStream icon → enter API keys → click Validate

---

## File Structure

```
MangaStream/
├── server/
│   ├── main.py                  # FastAPI app + WebSocket /ws/{session_id}
│   ├── config.py                # Pydantic settings
│   ├── session_manager.py       # Session lifecycle + inactivity cleanup
│   ├── requirements.txt
│   ├── providers/
│   │   ├── base.py              # Provider ABC + ModelInfo + ModelCategory
│   │   ├── google_ai_studio.py  # Gemini adapter (OCR + Translation)
│   │   ├── openrouter.py        # OpenRouter adapter (OCR + Translation)
│   │   └── nvidia_nim.py        # NIM adapter (OCR + Translation + Render)
│   ├── pipeline/
│   │   ├── engine.py            # PipelineEngine: OCR → Translation → Render
│   │   └── local_overlay.py     # PIL-based canvas overlay (no network)
│   └── utils/
│       └── image.py             # Base64 encode/decode, RAM-only
├── extension/
│   ├── manifest.json            # MV3
│   ├── background.js            # WS client + session management
│   ├── content.js               # IntersectionObserver + canvas overlay
│   ├── content.css
│   └── popup/
│       ├── popup.html           # API keys + pipeline builder + presets
│       ├── popup.js             # Validate → discover models → save config
│       └── popup.css
├── backend/                     # Legacy v1 (kept for reference)
└── docs/
```

---

## WebSocket Protocol

### Client → Server
```json
{
  "cmd": "translate",
  "session_id": "tab-abc123",
  "image_id": "img-xyz",
  "image": "<base64 PNG>",
  "config": {
    "ocr":         {"provider": "google",     "model": "gemini-2.0-flash", "enabled": true},
    "translation": {"provider": "openrouter", "model": "google/gemini-2.0-flash-exp:free", "enabled": true},
    "render":      {"provider": "nvidia",     "model": "",                 "enabled": false}
  }
}
```

### Server → Client
```json
// Progress
{"type": "progress", "step": "ocr|translate|render|done", "image_id": "..."}

// Result
{"type": "result", "image_id": "...", "translations": [...], "rendered_image": "<b64>|null", "latency_ms": {...}}

// Error
{"type": "error", "image_id": "...", "message": "...", "fallback": "retry|skip|abort"}
```

---

## NVIDIA NIM — Full Model Support

Unlike v1, NVIDIA NIM is a **first-class required provider** in v2.

- **OCR**: vision-capable NIM models (LLaVA, InternVL, etc.)
- **Translation**: LLM NIM models (Llama, Mistral, Nemotron, Qwen, etc.)
- **Render**: Diffusion / image-gen NIM models (SDXL, FLUX, etc.)

After entering your `nvapi-` key and clicking Validate, the full NIM catalogue
is fetched and models are categorised automatically by stage.

---

## Presets

| Preset | OCR | Translation | Render |
|--------|-----|------------|--------|
| Free Tier | Gemini Flash | Gemini Flash (free) | Local overlay |
| Quality | Gemini Pro | Claude Sonnet | NVIDIA NIM |
| Fast | Gemini Flash | Gemini Flash | Local overlay |
| NVIDIA NIM | NIM vision | NIM LLM | NIM diffusion |

---

## Key Constraints

- **No disk storage** — all images live in `io.BytesIO`, never `open()`
- **RAM guard** — max 3 concurrent images per session (Termux-safe)
- **15-min timeout** — sessions auto-destroyed after inactivity
- **Tab-bound** — tab close = WS disconnect = session cleanup
- **Graceful fallback** — OCR failure → vision-direct mode; render failure → local overlay

---

## License
MIT
