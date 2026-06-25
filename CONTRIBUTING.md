# Contributing to MangaStream

Thanks for your interest! MangaStream is built to be easy to extend.

## Adding a new provider

Every provider is just a module in `backend/connectors/` exposing one or both of:

```python
def get_text_and_boxes(image, ...): -> {"texts": [...], "boxes": [[x,y,w,h], ...]}
def translate(texts, ...):          -> ["english", ...]   # same length/order
```

Steps:

1. Create `backend/connectors/yourprovider_api.py`.
2. Add a branch for it in `main._run_vision` / `_run_translation` / `_run_cleaning`.
3. Add its key/model fields to `config_manager.DEFAULT_CONFIG`.
4. Add it to the dropdowns in `extension/popup.html`.

Most HTTP providers are OpenAI-compatible — you may not need a new file at all;
just point `openai_compatible` at the base URL.

## Running tests

```bash
cd backend
python test_pipeline.py    # offline: cleaner + typesetter
python test_e2e_mock.py    # full pipeline with a mocked provider
```

## Style

- Python: standard library + `requests` + `Pillow`. Keep connectors dependency-light.
- Never write images to disk in the request path — everything stays in RAM.
- Fail soft: a provider error should surface a clear message, not crash the server.

## Pull requests

Keep PRs focused, describe what you changed, and include a screenshot/GIF if it
affects the reading experience.
