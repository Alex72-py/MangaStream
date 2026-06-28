"""
server/main.py
--------------
MangaStream v2 — FastAPI + WebSocket server.

Fixes in this revision:
  - Issue 2: pong reply to ping keeps client heartbeat alive
  - Issue 6: per-request structured logging on server side
  - Issue 3a: validate-key endpoint returns error detail on timeout
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .providers import REGISTRY
from .providers.base import ModelCategory
from .session_manager import SessionManager
from .pipeline.engine import PipelineEngine

# ── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("mangastream")

# ── In-memory config ────────────────────────────────────────────────────────
_config: dict = {
    "api_keys": {"google": "", "openrouter": "", "nvidia": ""},
    "defaults": {
        "ocr":         {"provider": "google",     "model": "gemini-2.0-flash",                 "enabled": True},
        "translation": {"provider": "openrouter", "model": "google/gemini-2.0-flash-exp:free", "enabled": True},
        "render":      {"provider": "local",      "model": "",                                 "enabled": False},
    },
    "inactivity_timeout": 900,
}

session_mgr = SessionManager(inactivity_timeout=_config["inactivity_timeout"])

# ── Lifespan ────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    await session_mgr.start()
    logger.info("MangaStream v2 server started")
    yield
    await session_mgr.stop()
    logger.info("MangaStream v2 server stopped")

app = FastAPI(title="MangaStream", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── REST endpoints ─────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status":   "ok",
        "sessions": session_mgr.count,
        "version":  "2.0.0",
    }


@app.get("/config")
async def get_config():
    safe = json.loads(json.dumps(_config))
    for k in safe.get("api_keys", {}):
        v = safe["api_keys"][k]
        safe["api_keys"][k] = (v[:4] + "****") if v else ""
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
    logger.info("Config updated")
    return {"status": "ok"}


@app.post("/validate-key")
async def validate_key(body: dict):
    """
    Validate an API key and return the model catalogue.

    Body: {"provider": "...", "api_key": "...", "category": "ocr|translation|image_gen"}
    Fix 3a: wraps the provider call in asyncio.wait_for(timeout=20)
    so NIM never hangs the endpoint.
    """
    provider_name = body.get("provider", "")
    api_key       = body.get("api_key",   "")
    category_str  = body.get("category",  "")
    req_id        = str(uuid.uuid4())[:8]

    logger.info("[%s] validate-key provider=%s", req_id, provider_name)

    provider = REGISTRY.get(provider_name)
    if not provider:
        return JSONResponse(
            status_code=400,
            content={"valid": False, "error": f"Unknown provider: {provider_name}"},
        )

    try:
        valid, models = await asyncio.wait_for(
            provider.validate_key(api_key),
            timeout=20.0,   # hard cap — NIM can be slow
        )
    except asyncio.TimeoutError:
        logger.warning("[%s] validate-key timed out for %s", req_id, provider_name)
        return JSONResponse(
            status_code=200,
            content={
                "valid": False,
                "error": "Validation timed out (>20s). Check your API key and network.",
                "models": [],
            },
        )
    except Exception as exc:
        logger.error("[%s] validate-key error: %s", req_id, exc)
        return JSONResponse(
            status_code=200,
            content={"valid": False, "error": str(exc), "models": []},
        )

    if not valid:
        logger.info("[%s] validate-key: invalid key for %s", req_id, provider_name)
        return {"valid": False, "models": [], "error": "Invalid or rejected API key"}

    # Optionally filter
    if category_str:
        try:
            cat = ModelCategory(category_str)
            models = [m for m in models if m.supports(cat)]
        except ValueError:
            pass

    logger.info("[%s] validate-key OK: provider=%s models=%d", req_id, provider_name, len(models))
    return {
        "valid": True,
        "models": [
            {
                "id":              m.id,
                "name":            m.name,
                "categories":      [c.value for c in m.categories],
                "supports_vision": m.supports_vision,
                "context_length":  m.context_length,
                "pricing_input":   m.pricing_input,
                "pricing_output":  m.pricing_output,
                "free":            m.extra.get("free", False),
            }
            for m in models
        ],
    }


# ── WebSocket endpoint ──────────────────────────────────────────────────────

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = await session_mgr.create(session_id, websocket)
    logger.info("WS connected: %s", session_id)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            await session_mgr.heartbeat(session_id)
            cmd      = msg.get("cmd", "")
            image_id = msg.get("image_id") or str(uuid.uuid4())

            if cmd == "ping":
                # Issue 2 fix: respond to heartbeat pings
                await websocket.send_json({"type": "pong"})
                logger.debug("pong sent to %s", session_id)
                continue

            if cmd == "stop":
                logger.info("Stop requested by %s", session_id)
                break

            if cmd == "translate":
                image_b64 = msg.get("image", "")
                config    = msg.get("config", _config["defaults"])

                if not image_b64:
                    await websocket.send_json({
                        "type":     "error",
                        "image_id": image_id,
                        "message":  "No image provided",
                        "fallback": "skip",
                    })
                    continue

                if not await session_mgr.acquire_slot(session_id):
                    await websocket.send_json({
                        "type":     "error",
                        "image_id": image_id,
                        "message":  "Too many images in flight (max 3). Retry shortly.",
                        "fallback": "retry",
                    })
                    continue

                # Merge API keys: config-level keys override server defaults
                merged_keys = dict(_config["api_keys"])
                for k, v in msg.get("api_keys", {}).items():
                    if v:
                        merged_keys[k] = v

                logger.info(
                    "translate queued: session=%s image=%s ocr=%s trans=%s",
                    session_id, image_id,
                    config.get("ocr",  {}).get("provider", "?"),
                    config.get("translation", {}).get("provider", "?"),
                )

                asyncio.create_task(
                    _process_image(
                        websocket, session_id, image_id,
                        image_b64, config, merged_keys,
                    )
                )

    except WebSocketDisconnect:
        logger.info("WS disconnected: %s", session_id)
    except Exception as exc:
        logger.exception("WS error in session %s: %s", session_id, exc)
    finally:
        await session_mgr.destroy(session_id)


async def _process_image(
    websocket:  WebSocket,
    session_id: str,
    image_id:   str,
    image_b64:  str,
    config:     dict,
    api_keys:   dict,
) -> None:
    t_start = time.monotonic()
    try:
        await websocket.send_json({
            "type": "progress", "step": "ocr", "image_id": image_id
        })

        engine = PipelineEngine(api_keys=api_keys)
        result = await engine.run(image_b64, config, image_id=image_id)

        elapsed_ms = int((time.monotonic() - t_start) * 1000)

        if result.error:
            logger.error(
                "Pipeline error: session=%s image=%s err=%s elapsed=%dms",
                session_id, image_id, result.error, elapsed_ms,
            )
            await websocket.send_json({
                "type":     "error",
                "image_id": image_id,
                "message":  result.error,
                "fallback": "skip",
            })
            return

        logger.info(
            "Pipeline done: session=%s image=%s elapsed=%dms translations=%d",
            session_id, image_id, elapsed_ms, len(result.translations),
        )

        await websocket.send_json({
            "type": "progress", "step": "done", "image_id": image_id
        })
        await websocket.send_json({
            "type":           "result",
            "image_id":       image_id,
            "translations":   result.translations,
            "rendered_image": result.rendered_image,
            "latency_ms":     result.latency_ms,
        })

    except Exception as exc:
        logger.exception(
            "Unhandled pipeline error: session=%s image=%s: %s",
            session_id, image_id, exc,
        )
        try:
            await websocket.send_json({
                "type":     "error",
                "image_id": image_id,
                "message":  str(exc),
                "fallback": "abort",
            })
        except Exception:
            pass
    finally:
        await session_mgr.release_slot(session_id)
