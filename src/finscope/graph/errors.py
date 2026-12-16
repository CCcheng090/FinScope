"""Stable, credential-safe errors for optional LLM workflows."""


class LLMWorkflowError(RuntimeError):
    """Base error that callers may safely use to trigger offline fallback."""


class LLMUnavailableError(LLMWorkflowError):
    """Raised when the optional LLM runtime is not configured or installed."""


class LLMRequestError(LLMWorkflowError):
    """Raised when a model request fails without exposing provider details."""

    def __init__(self, message: str, *, error_code: str = "llm_request_failed") -> None:
        super().__init__(message)
        self.error_code = error_code


class LLMOutputError(LLMWorkflowError):
    """Raised when model output violates the structured evidence contract."""
