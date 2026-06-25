# Configuration Guide

Everything is controlled by `backend/config.json`. You can edit it directly, or
let the extension popup write to it via the `/config` endpoint.

## Sections

### `api_keys`
Only fill in the providers you actually use. Blank keys are fine.

| Key | Where to get it |
| :--- | :--- |
| `google_ai_studio` | https://aistudio.google.com/app/apikey |
| `openrouter` | https://openrouter.ai/keys |
| `nvidia_nim` | https://build.nvidia.com (API key) |
| `openai_compatible` | Any OpenAI-style provider (OpenAI, Groq, local Ollama, …) |

### `routing`
Pick which provider handles each step.

| Field | Allowed values |
| :--- | :--- |
| `vision_and_ocr` | `google_ai_studio`, `nvidia_nim`, `openai_compatible` |
| `translation` | `google_ai_studio`, `openrouter`, `nvidia_nim`, `openai_compatible` |
| `cleaning` | `local_inpaint`, `nvidia_nim` |

### `models`
Override the model name used per provider.

| Field | Example |
| :--- | :--- |
| `google_vision_model` | `gemini-2.0-flash` |
| `google_translation_model` | `gemini-2.0-flash` |
| `openrouter_model` | `anthropic/claude-3.5-sonnet` |
| `openai_compatible_model` | `gpt-4o`, `llama3.1` (Ollama), … |

### `endpoints`
| Field | Example |
| :--- | :--- |
| `openai_compatible_base_url` | `https://api.openai.com/v1`, `http://localhost:11434/v1` |

### `typesetting`
| Field | Meaning |
| :--- | :--- |
| `font_file` | Path to a `.ttf` (relative to `backend/`) |
| `max_font_size` / `min_font_size` | Auto-fit range (px) |
| `text_color` | Hex color of the lettering |
| `line_spacing` | Multiplier for line height |

### `server`
| Field | Meaning |
| :--- | :--- |
| `host` / `port` | Bind address (use `0.0.0.0` to expose on your LAN) |

## Extension settings (chrome.storage)

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| Backend URL | `http://127.0.0.1:8000` | Where the backend runs |
| Inactivity timeout | `15` min | Auto-pause after no scrolling/mouse |
| `minWidth` / `minHeight` | `300` / `400` | Ignore images smaller than this |
| `lookaheadPx` | `2000` | How far ahead to pre-translate |
| `concurrency` | `2` | Parallel translations in flight |

## Tips

- **One key only?** Set both `vision_and_ocr` and `translation` to the same provider.
- **Privacy mode:** Use a local Ollama vision+text model via `openai_compatible` with `base_url = http://localhost:11434/v1` — nothing leaves your machine.
- **Rate limits (HTTP 429):** This means your provider quota is exhausted, not a bug. Switch providers in routing or wait for the quota to reset.
