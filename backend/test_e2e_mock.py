"""
test_e2e_mock.py
----------------
Full pipeline integration test with a MOCKED vision/translation provider.

This proves the exact routing path used in production (main._run_vision ->
_run_translation -> _run_cleaning -> typesetter.draw_text) without depending on
any external API quota. We monkeypatch the openai_compatible connector so the
"model" returns a realistic OCR JSON and translations for our synthetic JP page.
"""

import base64
import io

from PIL import Image

import config_manager
from connectors import openai_compatible
import main


def fake_get_text_and_boxes(image, base_url, api_key, model):
    # Pretend the vision model found two Japanese bubbles with pixel boxes
    # matching the synthetic page created in /tmp/jp_page.png.
    return {
        "texts": ["こんにちは", "ありがとう"],
        "boxes": [[95, 95, 320, 210], [355, 575, 300, 215]],
    }


def fake_translate(texts, base_url, api_key, model):
    mapping = {"こんにちは": "Hello there!", "ありがとう": "Thank you so much!"}
    return [mapping.get(t, t) for t in texts]


def main_test():
    # Point routing at the openai_compatible provider, then monkeypatch it.
    cfg = config_manager.save_config(
        {
            "routing": {
                "vision_and_ocr": "openai_compatible",
                "translation": "openai_compatible",
                "cleaning": "local_inpaint",
            },
            "api_keys": {"openai_compatible": "test-key"},
        }
    )

    openai_compatible.get_text_and_boxes = fake_get_text_and_boxes
    openai_compatible.translate = fake_translate

    image = Image.open("/tmp/jp_page.png").convert("RGB")

    ocr = main._run_vision(image, cfg)
    assert ocr["texts"] == ["こんにちは", "ありがとう"], ocr
    translated = main._run_translation(ocr["texts"], cfg)
    assert translated == ["Hello there!", "Thank you so much!"], translated
    cleaned = main._run_cleaning(image, ocr["boxes"], cfg)
    final = main.typesetter.draw_text(cleaned, translated, ocr["boxes"], cfg)

    # encode in-memory (proves the response path)
    buf = io.BytesIO()
    final.save(buf, format="JPEG", quality=88)
    data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    assert data_url.startswith("data:image/jpeg;base64,")

    final.save("/home/ubuntu/MangaStream/docs/e2e_translated.png")
    image.save("/home/ubuntu/MangaStream/docs/e2e_input.png")
    print(f"E2E OK: {len(ocr['boxes'])} bubbles, output {len(buf.getvalue())//1024} KB")
    print("Saved docs/e2e_input.png and docs/e2e_translated.png")


if __name__ == "__main__":
    main_test()
