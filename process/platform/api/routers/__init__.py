"""Per-board route registration for the v2 API.

Each module exposes `register(app)`. Extracted from create_app in Arc B1;
handlers are copied verbatim and keep closing over `app`, so the generated
OpenAPI document is unchanged (pinned by
tests/platform/test_api_surface_contract.py).
"""
