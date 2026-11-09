from types import SimpleNamespace

import httpx
import pytest

from backend import assistant, google_ai


class FakeModels:
    def __init__(self):
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append((model, contents, config))
        if model == "gemma-test":
            raise httpx.ConnectError("model endpoint unavailable", request=httpx.Request("POST", "https://example.test"))
        return "gemini response"


def test_primary_model_failure_uses_gemini_fallback(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GEMMA_MODEL", "gemma-test")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    monkeypatch.setattr(google_ai, "_ACTIVE_MODEL", None)
    fake = SimpleNamespace(models=FakeModels())
    monkeypatch.setattr(google_ai, "_client", lambda: fake)

    response, used_model = google_ai.generate("hello", {})

    assert response == "gemini response"
    assert used_model == "gemini-test"
    assert [call[0] for call in fake.models.calls] == ["gemma-test", "gemini-test"]


def test_invalid_primary_response_uses_gemini_fallback(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GEMMA_MODEL", "gemma-test")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    monkeypatch.setattr(google_ai, "_ACTIVE_MODEL", None)
    calls = []

    class Models:
        def generate_content(self, *, model, contents, config):
            calls.append(model)
            return model

    monkeypatch.setattr(google_ai, "_client", lambda: SimpleNamespace(models=Models()))

    def validate(model):
        if model == "gemma-test":
            raise google_ai.GoogleAIError("invalid output")
        return "valid output"

    response, used_model = google_ai.generate(
        "hello",
        {},
        validate=validate,
    )

    assert response == "valid output" and used_model == "gemini-test"
    assert calls == ["gemma-test", "gemini-test"]


def test_generation_requires_google_api_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(google_ai.GoogleAIError, match="GOOGLE_API_KEY is not set"):
        google_ai.generate("hello", {})


def test_default_models_are_available_google_model_ids(monkeypatch):
    monkeypatch.delenv("GEMMA_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    assert google_ai.primary_model() == "gemma-4-26b-a4b-it"
    assert google_ai.fallback_model() == "gemini-3.1-flash-lite"


def test_assistant_generator_maps_function_calls_and_results(monkeypatch):
    call = SimpleNamespace(name="search_library", args={"query": "laptop"})
    part = SimpleNamespace(text=None, function_call=call)
    response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])
    recorded = {}

    def generate(contents, config, validate):
        recorded.update(contents=contents, config=config)
        return validate(response), "gemini-test"

    monkeypatch.setattr(google_ai, "generate", generate)
    messages = [
        {"role": "user", "content": "find laptops"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "call-1", "name": "search_library", "input": {"query": "laptop"}},
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "call-1", "content": "{\"bids\": []}"},
        ]},
    ]

    result = assistant._generate("system prompt", assistant.GUEST_TOOLS, messages)

    assert result.stop_reason == "tool_use"
    assert result.content[0].name == "search_library"
    assert result.model == "gemini-test"
    assert recorded["contents"][1]["parts"][0]["function_call"]["name"] == "search_library"
    function_response = recorded["contents"][2]["parts"][0]["function_response"]
    assert function_response["name"] == "search_library"
    assert len(recorded["config"].tools[0].function_declarations) == len(assistant.GUEST_TOOLS)
