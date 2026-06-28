"""
server/main.py
--------------
MangaStream v2 — FastAPI + WebSocket server.

WebSocket endpoint: ws://localhost:8765/ws/{session_id}

REST endpoints:
  GET  /health              -> {"status": "ok", "sessions": N}
  POST /validate-key        -> validate API key + return model list
  GET  /config              -> get current server config
  POST /config              -> update API keys / defaults
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .providers import REGISTRY
from .providers.base import ModelCategory
from .session_manager import SessionManager
from .pipeline.engine import PipelineEngine

# ------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("mangastream")

# In-memory config (persisted to config.json on disk per Pydantic settings)
_config: dict = {
    "api_keys": {"google": "", "openrouter": "", "nvidia": ""},
    "defaults": {
        "ocr":         {"provider": "google",      "model": "gemini-2.0-flash"},
        "translation": {"provider": "openrouter",  "model": "google/gemini-2.0-flash-exp:free"},
        "render":      {"provider": "nvidia",      "model": "", "enabled": False},
    },
    "inactivity_timeout": 900,
}

session_mgr = SessionManager(inactivity_timeout=_config["inactivity_timeout"])

# ------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    await session_mgr.start()
    yield
    await session_mgr.stop()

app = FastAPI(title="MangaStream", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------
# REST Routes
# ------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "sessions": session_mgr.count}


@app.get("/config")
async def get_config():
    # Never expose raw API keys over the wire
    safe = json.loads(json.dumps(_config))
    for k in safe.get("api_keys", {}):
        v = safe["api_keys"][k]
        safe["api_keys"][k] = v[:4] + "****" if v else ""
    return safe


@app.post("/config")
async def set_config(body: dict):
    for key, value in body.get("api_keys", {}).items():
        if key in _config["api_keys"] and value:
            _config["api_keys"][key] = value
    if "inactivity_timeout" in body:
        _config["inactivity_timeout"] = int(body["inactivity_timeout"])
        session_mgr.timeout = float(_config["inactivity_timeout"])
    if "defaults" in body:
        _config["defaults"].update(body["defaults"])
    return {"status": "ok"}


@app.post("/validate-key")
async def validate_key(body: dict):
    """
    Validate an API key and return available models, filtered by category.

    Body: {"provider": "google"|"openrouter"|"nvidia", "api_key": "..."}
    Optional: "category": "ocr"|"translation"|"render"|"image_gen"
    """
    provider_name = body.get("provider", "")
    api_key = body.get("api_key", "")
    category_str = body.get("category", "")

    provider = REGISTRY.get(provider_name)
    if not provider:
        return JSONResponse(
            status_code=400,
            content={"valid": False, "error": f"Unknown provider: {provider_name}"},
        )

    valid, models = await provider.validate_key(api_key)
    if not valid:
        return {"valid": False, "models": []}

    # Optionally filter by category
    if category_str:
        try:
            cat = ModelCategory(category_str)
            models = [m for m in models if m.supports(cat)]
        except ValueError:
            pass  # unknown category -> return all

    return {
        "valid": True,
        "models": [
            {
                "id": m.id,
                "name": m.name,
                "categories": [c.value for c in m.categories],
                "supports_vision": m.supports_vision,
                "context_length": m.context_length,
                "pricing_input": m.pricing_input,
                "pricing_output": m.pricing_output,
            }
            for m in models
        ],
    }


# ------------------------------------------------------------------
# WebSocket Handler
# ------------------------------------------------------------------

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = await session_mgr.create(session_id, websocket)
    logger.info("WS connected: %s", session_id)

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            await session_mgr.heartbeat(session_id)

            cmd = msg.get("cmd", "")
            image_id = msg.get("image_id") or str(uuid.uuid4())

            if cmd == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if cmd == "translate":
                image_b64 = msg.get("image", "")
                config = msg.get("config", _config["defaults"])

                if not image_b64:
                    await websocket.send_json(
                        {"type": "error", "image_id": image_id, "message": "No image provided"}
                    )
                    continue

                # Respect in-flight limit
                if not await session_mgr.acquire_slot(session_id):
                    await websocket.send_json(
                        {
                            "type": "error",
                            "image_id": image_id,
                            "message": "Too many images in flight (max 3). Retry shortly.",
                            "fallback": "retry",
                        }
                    )
                    continue

                # Merge session API keys with defaults (client-sent keys take precedence)
                merged_keys = dict(_config["api_keys"])
                for k, v in msg.get("api_keys", {}).items():
                    if v:
                        merged_keys[k] = v

                asyncio.create_task(
                    _process_image(
                        websocket,
                        session_id,
                        image_id,
                        image_b64,
                        config,
                        merged_keys,
                    )
                )

            elif cmd == "stop":
                break

    except WebSocketDisconnect:
        logger.info("WS disconnected: %s", session_id)
    except Exception as exc:
        logger.exception("WS error in session %s: %s", session_id, exc)
    finally:
        await session_mgr.destroy(session_id)


async def _process_image(
    websocket: WebSocket,
    session_id: str,
    image_id: str,
    image_b64: str,
    config: dict,
    api_keys: dict,
) -> None:
    """Run the pipeline for one image and stream progress to the client."""
    try:
        # Progress: started
        await websocket.send_json(
            {"type": "progress", "step": "ocr", "image_id": image_id}
        )

        engine = PipelineEngine(api_keys=api_keys)
        result = await engine.run(image_b64, config, image_id=image_id)

        if result.error:
            await websocket.send_json(
                {
                    "type": "error",
                    "image_id": image_id,
                    "message": result.error,
                    "fallback": "skip",
                }
            )
            return

        await websocket.send_json(
            {"type": "progress", "step": "done", "image_id": image_id}
        )
        await websocket.send_json(
            {
                "type": "result",
                "image_id": image_id,
                "translations": result.translations,
                "rendered_image": result.rendered_image,
                "latency_ms": result.latency_ms,
            }
        )
    except Exception as exc:
        logger.exception("Pipeline error for image %s: %s", image_id, exc)
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "image_id": image_id,
                    "message": str(exc),
                    "fallback": "abort",
                }
            )
        except Exception:
            pass
    finally:
        await session_mgr.release_slot(session_id)
