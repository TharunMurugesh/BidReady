"""Google AI Studio client with a configured Gemma-first, Gemini-fallback model order."""

import os

from . import config


class GoogleAIError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


_CLIENT = None
_ACTIVE_MODEL = None


def available():
    return bool(os.environ.get("GOOGLE_API_KEY", "").strip())


def primary_model():
    return os.environ.get("GEMMA_MODEL", "").strip() or "gemma-4-26b-a4b-it"


def fallback_model():
    return os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite"


def models():
    return list(dict.fromkeys((primary_model(), fallback_model())))


def _client():
    global _CLIENT
    if _CLIENT is None:
        from google import genai

        key = os.environ.get("GOOGLE_API_KEY", "").strip()
        if not key:
            raise GoogleAIError("GOOGLE_API_KEY is not set")
        _CLIENT = genai.Client(api_key=key)
    return _CLIENT


def generate(contents, config, validate=None):
    """Try Gemma, then Gemini; validation failures also trigger the fallback."""
    global _ACTIVE_MODEL
    import httpx
    from google.genai.errors import APIError

    if not available():
        raise GoogleAIError("GOOGLE_API_KEY is not set")

    client = _client()
    errors = []
    last_status = None
    model_order = models()
    if _ACTIVE_MODEL in model_order:
        model_order.remove(_ACTIVE_MODEL)
        model_order.insert(0, _ACTIVE_MODEL)
    for model_name in model_order:
        try:
            response = client.models.generate_content(model=model_name, contents=contents, config=config)
        except (APIError, httpx.HTTPError) as exc:
            status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            last_status = status if isinstance(status, int) else last_status
            errors.append(f"{model_name} ({status or type(exc).__name__})")
            continue
        if validate:
            try:
                response = validate(response)
            except GoogleAIError as exc:
                errors.append(f"{model_name} ({exc})")
                continue
        _ACTIVE_MODEL = model_name
        return response, model_name
    raise GoogleAIError("Google AI request failed for configured models: " + ", ".join(errors), last_status)
