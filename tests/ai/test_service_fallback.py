from __future__ import annotations

import logging

import pytest
from loguru import logger as loguru_logger

from GameSentenceMiner.ai.contracts import AIError, AIResponse
from GameSentenceMiner.ai.service import AIService, snapshot_config
from GameSentenceMiner.util.config.configuration import (
    AI_GEMINI,
    AI_GROQ,
    AI_LM_STUDIO,
    AI_OLLAMA,
    AI_OPENAI,
    Ai,
    General,
)


class _StubRegistry:
    def __init__(self, client):
        self._client = client

    def get_client(self, _config):
        return self._client


class _FailoverClient:
    def __init__(self, primary_model: str, backup_model: str):
        self.primary_model = primary_model
        self.backup_model = backup_model
        self.models_seen: list[str] = []

    def generate(self, request):
        self.models_seen.append(request.model)
        if request.model == self.primary_model:
            raise AIError("Processing failed: 429 RESOURCE_EXHAUSTED", transient=True)
        if request.model == self.backup_model:
            return AIResponse(
                provider=request.provider,
                model=request.model,
                text='{"output":"ok"}',
                raw_text='{"output":"ok"}',
                latency_ms=5,
            )
        raise AIError("Unexpected model", transient=False)


class _AlwaysFailClient:
    def __init__(self, primary_model: str, backup_model: str):
        self.primary_model = primary_model
        self.backup_model = backup_model
        self.models_seen: list[str] = []

    def generate(self, request):
        self.models_seen.append(request.model)
        if request.model == self.primary_model:
            raise AIError("Primary failed", transient=True)
        if request.model == self.backup_model:
            raise AIError("Backup failed", transient=True)
        raise AIError("Unexpected model", transient=False)


def _build_service(ai_config: Ai, client) -> AIService:
    snapshot = snapshot_config(ai_config, General())
    return AIService(
        config_snapshot=snapshot,
        logger=logging.getLogger("test.ai.service"),
        registry=_StubRegistry(client),
    )


def _build_ai_config(provider: str, primary_model: str, backup_model: str) -> Ai:
    if provider == AI_GEMINI:
        return Ai(
            provider=provider,
            gemini_model=primary_model,
            gemini_backup_model=backup_model,
            gemini_api_key="test-key",
        )
    if provider == AI_GROQ:
        return Ai(
            provider=provider,
            groq_model=primary_model,
            groq_backup_model=backup_model,
            groq_api_key="test-key",
        )
    if provider == AI_OPENAI:
        return Ai(
            provider=provider,
            open_ai_url="https://api.example.com/v1",
            open_ai_model=primary_model,
            open_ai_backup_model=backup_model,
            open_ai_api_key="test-key",
        )
    if provider == AI_OLLAMA:
        return Ai(
            provider=provider,
            ollama_url="http://localhost:11434",
            ollama_model=primary_model,
            ollama_backup_model=backup_model,
        )
    if provider == AI_LM_STUDIO:
        return Ai(
            provider=provider,
            lm_studio_url="http://localhost:1234/v1",
            lm_studio_model=primary_model,
            lm_studio_backup_model=backup_model,
            lm_studio_api_key="lm-studio",
        )
    raise AssertionError(f"Unsupported provider in test: {provider}")


@pytest.mark.parametrize(
    ("provider", "primary_model", "backup_model"),
    [
        (AI_GEMINI, "gemini-3.5-flash-lite", "gemma-4-31b-it"),
        (AI_GROQ, "llama-3.1-8b-instant", "qwen/qwen3-32b"),
        (AI_OPENAI, "gpt-4o-mini", "gpt-4.1-mini"),
        (AI_OLLAMA, "llama3", "qwen2.5"),
        (AI_LM_STUDIO, "mistral-small", "qwen2.5"),
    ],
)
def test_execute_request_retries_with_backup_model_on_primary_failure(
    provider: str, primary_model: str, backup_model: str
):
    client = _FailoverClient(primary_model=primary_model, backup_model=backup_model)
    ai_config = _build_ai_config(provider, primary_model, backup_model)
    service = _build_service(ai_config, client)

    request = service._make_request(prompt='{"output":"hello"}', request_kind="raw")
    response = service._execute_request(request)

    assert response.text == "ok"
    assert response.model == backup_model
    assert client.models_seen == [primary_model, backup_model]


@pytest.mark.parametrize(
    ("provider", "primary_model", "backup_model"),
    [
        (AI_GEMINI, "gemini-3.5-flash-lite", "gemma-4-31b-it"),
        (AI_GROQ, "llama-3.1-8b-instant", "qwen/qwen3-32b"),
        (AI_OPENAI, "gpt-4o-mini", "gpt-4.1-mini"),
        (AI_OLLAMA, "llama3", "qwen2.5"),
        (AI_LM_STUDIO, "mistral-small", "qwen2.5"),
    ],
)
def test_execute_request_raises_primary_error_when_backup_also_fails(
    provider: str, primary_model: str, backup_model: str
):
    client = _AlwaysFailClient(primary_model=primary_model, backup_model=backup_model)
    ai_config = _build_ai_config(provider, primary_model, backup_model)
    service = _build_service(ai_config, client)

    request = service._make_request(prompt='{"output":"hello"}', request_kind="raw")
    with pytest.raises(AIError, match="Primary failed"):
        service._execute_request(request)

    assert client.models_seen == [primary_model, backup_model]


@pytest.mark.parametrize("saved", [{}, {"gemini_model": "gemini-2.5-flash", "gemini_backup_model": "gemini-2.0-flash"}])
def test_gemini_defaults_and_migrated_models_retry_with_gemma_4(saved):
    cfg = Ai.from_dict({"gemini_api_key": "test-key", **saved})
    client = _FailoverClient("gemini-3.5-flash-lite", "gemma-4-31b-it")
    service = _build_service(cfg, client)

    response = service._execute_request(service._make_request(prompt="hello", request_kind="raw"))

    assert response.text == "ok"
    assert client.models_seen == ["gemini-3.5-flash-lite", "gemma-4-31b-it"]


class _RecordingClient:
    def __init__(self, failing: set[str] = frozenset()):
        self.failing = failing
        self.requests = []

    def generate(self, request):
        self.requests.append(request)
        if request.model in self.failing:
            raise AIError(f"{request.model} failed", transient=True)
        return AIResponse(request.provider, request.model, "ok", "ok", 1)


def _study_service(client, study_model="deepseek/deepseek-v4-pro:thinking"):
    cfg = _build_ai_config(AI_OPENAI, "deepseek/deepseek-v4-pro", "deepseek/deepseek-v4-flash")
    cfg.study_model = study_model
    service = _build_service(cfg, client)
    service._ensure_connectivity = lambda: True
    return service


def test_study_requests_use_the_study_model_and_translations_do_not():
    client = _RecordingClient()
    service = _study_service(client)
    service.generate_raw_prompt("p", request_kind="session_review_grade", max_tokens=2048)
    service.generate_raw_prompt("p", request_kind="overlay_translation")
    line = type("Line", (), {"text": "例", "index": 0, "id": "1", "time": None, "scene": ""})()
    service.analyze([line], "例", line, "Game", mode="grammar")
    grade, translation, analysis = client.requests
    assert grade.model == analysis.model == "deepseek/deepseek-v4-pro:thinking"
    assert grade.max_tokens >= 16384
    assert translation.model == "deepseek/deepseek-v4-pro"
    assert translation.max_tokens == 4096


def test_failed_study_model_retries_on_the_regular_model():
    client = _RecordingClient(failing={"deepseek/deepseek-v4-pro:thinking"})
    service = _study_service(client)
    assert service.generate_raw_prompt("p", request_kind="session_review_quiz") == "ok"
    assert [r.model for r in client.requests] == ["deepseek/deepseek-v4-pro:thinking", "deepseek/deepseek-v4-pro"]


def test_empty_study_model_keeps_the_regular_model():
    client = _RecordingClient()
    _study_service(client, study_model="").generate_raw_prompt("p", request_kind="session_review_quiz")
    assert client.requests[0].model == "deepseek/deepseek-v4-pro"


def test_openai_client_strips_inline_thinking_and_raises_on_empty_answer():
    from types import SimpleNamespace

    from GameSentenceMiner.ai.contracts import AIRequest
    from GameSentenceMiner.ai.providers.openai_client import OpenAIClient

    def reply(content, finish="stop"):
        choice = SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)
        return SimpleNamespace(choices=[choice], usage=None)

    client = OpenAIClient("http://localhost:1/v1", "k", logging.getLogger("test"))
    request = AIRequest(AI_OPENAI, "m", "p", 0.3, 0.9, 100)
    client.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: reply("<think>hmm</think>\n答え")))
    )
    assert client.generate(request).text == "答え"
    client.client.chat.completions.create = lambda **_: reply(None, "length")
    with pytest.raises(AIError, match="finish_reason=length"):
        client.generate(request)


def test_failed_fallback_logs_model_names_and_error_with_production_logger():
    primary_model, backup_model = "gemini-3.5-flash-lite", "gemma-4-31b-it"
    service = _build_service(
        _build_ai_config(AI_GEMINI, primary_model, backup_model),
        _AlwaysFailClient(primary_model, backup_model),
    )
    service.logger = loguru_logger.bind(fallback_logging_test=True)
    messages = []
    handler = loguru_logger.add(
        lambda message: messages.append(message.record["message"]),
        filter=lambda record: record["extra"].get("fallback_logging_test", False),
    )
    try:
        with pytest.raises(AIError, match="Primary failed"):
            service._execute_request(service._make_request(prompt="hello", request_kind="raw"))
    finally:
        loguru_logger.remove(handler)

    assert messages == [
        f"Primary AI model failed ({primary_model}). Retrying with backup model '{backup_model}'.",
        f"Backup AI model '{backup_model}' also failed after primary model '{primary_model}': Backup failed",
    ]
