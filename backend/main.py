"""
MangaStream Backend
-------------------
A lightweight, in-memory FastAPI orchestrator that turns a manga/manhua image
(Japanese or Chinese) into an English-typeset image. Nothing is ever written to
disk: every image lives only in RAM as a byte stream.

Pipeline:
    1. Vision / OCR  -> detect text + bounding boxes
    2. Translation   -> JA/ZH -> EN
    3. Cleaning      -> erase original text (AI inpaint or local fill)
    4. Typesetting   -> draw English text into the cleaned bubbles

Each step is routed to a provider chosen by the user in config.json.
"""

import base64
import io
import traceback

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from PIL import Image

import config_manager
from connectors import google_api, openrouter_api, nvidia_api, typesetter, openai_compatible

app = FastAPI(title="MangaStream Backend", version="1.0.0")

# Allow the browser extension (any origin) to call this local server.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------- Request models ----------------------------- #
class ImageRequest(BaseModel):
    image_data: str  # data URL or raw base64 string from the browser


class ConfigUpdate(BaseModel):
    config: dict


# ------------------------------- Helpers ---------------------------------- #
def _decode_base64_image(data: str) -> Image.Image:
    """Decode a data URL / base64 string into a PIL image held in RAM only."""
    if "," in data:
        data = data.split(",", 1)[1]
    image_bytes = base64.b64decode(data)
    return Image.open(io.BytesIO(image_bytes)).convert("RGB")


def _encode_base64_image(image: Image.Image, quality: int = 88) -> str:
    """Encode a PIL image back to a data URL string (no disk write)."""
    buffered = io.BytesIO()
    image.save(buffered, format="JPEG", quality=quality)
    encoded = base64.b64encode(buffered.getvalue()).decode("utf-8")
    return "data:image/jpeg;base64," + encoded


def _run_vision(image: Image.Image, config: dict):
    """Route the OCR / bounding-box step."""
    provider = config["routing"]["vision_and_ocr"]
    keys = config["api_keys"]
    models = config["models"]
    if provider == "google_ai_studio":
        return google_api.get_text_and_boxes(
            image, keys["google_ai_studio"], models["google_vision_model"]
        )
    if provider == "nvidia_nim":
        return nvidia_api.get_text_and_boxes(
            image, keys["nvidia_nim"], models["nvidia_vision_model"]
        )
    if provider == "openai_compatible":
        return openai_compatible.get_text_and_boxes(
            image,
            config.get("endpoints", {}).get("openai_compatible_base_url", ""),
            keys.get("openai_compatible", ""),
            models.get("openai_compatible_model", "gpt-4o-mini"),
        )
    raise ValueError(f"Unsupported vision provider: {provider}")


def _run_translation(texts, config: dict):
    """Route the translation step. Returns a list aligned with input texts."""
    if not texts:
        return []
    provider = config["routing"]["translation"]
    keys = config["api_keys"]
    models = config["models"]
    if provider == "google_ai_studio":
        return google_api.translate(
            texts, keys["google_ai_studio"], models["google_translation_model"]
        )
    if provider == "openrouter":
        return openrouter_api.translate(
            texts, keys["openrouter"], models["openrouter_model"]
        )
    if provider == "nvidia_nim":
        return nvidia_api.translate(
            texts, keys["nvidia_nim"], models.get("nvidia_translation_model", "meta/llama-3.1-70b-instruct")
        )
    if provider == "openai_compatible":
        return openai_compatible.translate(
            texts,
            config.get("endpoints", {}).get("openai_compatible_base_url", ""),
            keys.get("openai_compatible", ""),
            models.get("openai_compatible_model", "gpt-4o-mini"),
        )
    raise ValueError(f"Unsupported translation provider: {provider}")


def _run_cleaning(image: Image.Image, boxes, config: dict) -> Image.Image:
    """Route the text-removal step. Falls back to a local fill if no AI cleaner."""
    provider = config["routing"]["cleaning"]
    keys = config["api_keys"]
    if provider == "nvidia_nim":
        try:
            return nvidia_api.inpaint_image(image, boxes, keys["nvidia_nim"])
        except Exception as exc:  # noqa: BLE001 - never crash the pipeline on cleaning
            print(f"[cleaning] NVIDIA inpaint failed, falling back to local: {exc}")
            return typesetter.local_clean(image, boxes)
    # "local_inpaint", "none", or anything else -> local content-aware fill.
    return typesetter.local_clean(image, boxes)


# ------------------------------- Routes ----------------------------------- #
@app.get("/health")
async def health():
    """Cheap endpoint the extension pings to confirm the backend is alive."""
    return {"status": "ok", "service": "MangaStream", "version": "1.0.0"}


@app.get("/config")
async def get_config():
    """Return the current config with API keys masked."""
    config = config_manager.load_config()
    return config_manager.masked_config(config)


@app.post("/config")
async def update_config(update: ConfigUpdate):
    """Persist updated config (API keys, routing, models)."""
    try:
        merged = config_manager.save_config(update.config)
        return {"status": "success", "config": config_manager.masked_config(merged)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/translate")
async def translate_manga(request: ImageRequest):
    """Full in-memory translation pipeline for a single manga/manhua page."""
    try:
        config = config_manager.load_config()

        # 1. Decode into RAM (zero disk usage)
        image = _decode_base64_image(request.image_data)

        # 2. Vision / OCR
        ocr_data = _run_vision(image, config)
        texts = ocr_data.get("texts", [])
        boxes = ocr_data.get("boxes", [])

        # Nothing to translate -> return original untouched.
        if not texts:
            return {
                "status": "success",
                "translated_image": _encode_base64_image(image),
                "bubbles": 0,
                "note": "No text detected.",
            }

        # 3. Translation
        translated = _run_translation(texts, config)

        # 4. Cleaning (erase original text)
        cleaned = _run_cleaning(image, boxes, config)

        # 5. Typesetting (draw English text)
        final_image = typesetter.draw_text(cleaned, translated, boxes, config)

        # 6. Encode and return
        return {
            "status": "success",
            "translated_image": _encode_base64_image(final_image),
            "bubbles": len(boxes),
        }

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        print("Error processing image:", exc)
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(exc))


if __name__ == "__main__":
    import uvicorn

    import os

    cfg = config_manager.load_config()
    host = os.getenv("MS_HOST", cfg["server"]["host"])
    port = int(os.getenv("MS_PORT", cfg["server"]["port"]))
    uvicorn.run(app, host=host, port=port)
