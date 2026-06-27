"""
config_manager.py
-----------------
Loads, validates, and saves the MangaStream configuration (config.json).
This is the brain of the "Bring Your Own Model" (BYOM) system: users plug in
whatever API keys they have and choose which provider handles each pipeline step.
"""

import json
import os
import threading

_CONFIG_LOCK = threading.Lock()

# Resolve config.json relative to this file so the server works from any CWD.
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_BASE_DIR, "config.json")

DEFAULT_CONFIG = {
    "api_keys": {
        "google_ai_studio": "",
        "openrouter": "",
        "nvidia_nim": "",
        "openai_compatible": "",
    },
    "routing": {
        "vision_and_ocr": "google_ai_studio",
        "translation": "google_ai_studio",
        "cleaning": "local_inpaint",
    },
    "models": {
        "google_vision_model": "gemini-2.0-flash",
        "google_translation_model": "gemini-2.0-flash",
        "openrouter_model": "anthropic/claude-3.5-sonnet",
        "nvidia_vision_model": "nv-stable-diffusion-inpainting",
        "nvidia_translation_model": "meta/llama-3.1-405b-instruct",
        "openai_compatible_model": "gpt-4o-mini",
    },
    "endpoints": {
        "openai_compatible_base_url": "https://api.openai.com/v1",
    },
    "typesetting": {
        "font_file": "fonts/comic.ttf",
        "max_font_size": 32,
        "min_font_size": 10,
        "text_color": "#000000",
        "line_spacing": 1.1,
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8000,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning a new dict."""
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> dict:
    """Load config.json, falling back to and back-filling defaults for missing keys."""
    with _CONFIG_LOCK:
        if not os.path.exists(CONFIG_PATH):
            _write_unlocked(DEFAULT_CONFIG)
            return json.loads(json.dumps(DEFAULT_CONFIG))
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_config = json.load(f)
        except (json.JSONDecodeError, OSError):
            # Corrupt config: do not crash, fall back to defaults.
            return json.loads(json.dumps(DEFAULT_CONFIG))
        # Back-fill any missing keys so older config files keep working.
        return _deep_merge(DEFAULT_CONFIG, user_config)


def save_config(new_config: dict) -> dict:
    """Merge new_config over the existing config and persist it."""
    with _CONFIG_LOCK:
        current = DEFAULT_CONFIG
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    current = json.load(f)
            except (json.JSONDecodeError, OSError):
                current = DEFAULT_CONFIG
        merged = _deep_merge(_deep_merge(DEFAULT_CONFIG, current), new_config)
        _write_unlocked(merged)
        return merged


def _write_unlocked(config: dict) -> None:
    """Write config to disk. Caller must already hold the lock."""
    tmp_path = CONFIG_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, CONFIG_PATH)


def get_font_path(config: dict) -> str:
    """Resolve the configured font file to an absolute path."""
    font_file = config.get("typesetting", {}).get("font_file", "fonts/comic.ttf")
    if os.path.isabs(font_file):
        return font_file
    return os.path.join(_BASE_DIR, font_file)


# Public masking helper so we never leak full API keys back to the frontend.
def masked_config(config: dict) -> dict:
    """Return a copy of the config with API keys masked for safe display."""
    safe = json.loads(json.dumps(config))
    for provider, key in safe.get("api_keys", {}).items():
        if key:
            safe["api_keys"][provider] = key[:4] + "..." + key[-4:] if len(key) > 8 else "****"
    return safe
