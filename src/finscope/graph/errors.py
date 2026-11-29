"""Stable, credential-safe errors for optional LLM workflows."""


class LLMWorkflowError(RuntimeError):
    """Base error that callers may safely use to trigger offline fallback."""


class LLMUnavailableError(LLMWorkflowError):
    """Raised when the optional LLM runtime is not configured or installed."""


class LLMRequestError(LLMWorkflowError):
    """Raised when a model request fails without exposing provider details."""


class LLMOutputError(LLMWorkflowError):
    """Raised when model output violates the structured evidence contract."""
