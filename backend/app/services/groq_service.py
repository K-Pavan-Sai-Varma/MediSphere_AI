"""Lazy, synchronous Groq service for healthcare assistant responses."""

from collections.abc import Callable, Mapping, Sequence
import json
import logging
from time import perf_counter
from typing import Protocol

import groq
from groq import Groq
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.prompts import HEALTHCARE_SYSTEM_PROMPT


_GPT_OSS_MODELS = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b"})
_MAX_RETRIES = 2
logger = logging.getLogger(__name__)
_DIAGNOSTIC_FIELDS = (
    "groq_event",
    "model_identifier",
    "completion_token_limit",
    "reasoning_effort",
    "provider_http_status",
    "provider_exception_category",
    "completion_finish_reason",
    "prompt_token_count",
    "completion_token_count",
    "reasoning_token_count",
    "assistant_content_present",
    "assistant_content_length",
    "request_duration_ms",
)


class _SafeDiagnosticFormatter(logging.Formatter):
    """Format only the explicit metadata allowlist, never exception text."""

    def format(self, record: logging.LogRecord) -> str:
        metadata = {
            field: getattr(record, field, None)
            for field in _DIAGNOSTIC_FIELDS
        }
        return "MEDISPHERE_GROQ_DIAGNOSTIC " + json.dumps(
            metadata,
            separators=(",", ":"),
            sort_keys=True,
        )


def _configure_diagnostic_logger() -> None:
    """Ensure safe provider metadata is visible on stderr in normal servers."""

    logger.setLevel(logging.INFO)
    if not any(getattr(handler, "_medisphere_groq_diagnostics", False) for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(_SafeDiagnosticFormatter())
        handler._medisphere_groq_diagnostics = True  # type: ignore[attr-defined]
        logger.addHandler(handler)


_configure_diagnostic_logger()
_PLACEHOLDER_KEYS = frozenset(
    {
        "replace-with-your-groq-api-key",
        "your-groq-api-key",
        "replace-me",
        "changeme",
    }
)


class GroqServiceError(RuntimeError):
    """Base class for sanitized service-level failures."""


class GroqConfigurationError(GroqServiceError):
    """Raised when required Groq settings are absent or invalid."""


class GroqInputError(GroqServiceError):
    """Raised when supplied conversation data is malformed."""


class GroqAuthenticationError(GroqServiceError):
    """Raised when Groq rejects the configured API credentials."""


class GroqRateLimitError(GroqServiceError):
    """Raised when the provider rate limit is reached."""


class GroqTimeoutError(GroqServiceError):
    """Raised when a provider request times out."""


class GroqModelError(GroqServiceError):
    """Raised when Groq rejects the configured model or request parameters."""


class GroqProviderError(GroqServiceError):
    """Raised for sanitized network or provider failures."""


class GroqResponseError(GroqServiceError):
    """Raised when the provider response is empty or malformed."""


class GroqTruncatedResponseError(GroqResponseError):
    """Raised when generation stops because it reached the token limit."""


class MessageLike(Protocol):
    """Minimal role/content interface accepted from repository results."""

    role: str
    content: str


class GroqAIService:
    """Reusable client wrapper that initializes Groq only on first request.

    ``previous_messages`` must be ordered chronologically and must exclude the
    latest user message. The repository can pass SQLAlchemy Message objects or
    mappings containing ``role`` and ``content`` keys.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client_factory: Callable[..., Groq] = Groq,
        max_retries: int = _MAX_RETRIES,
    ) -> None:
        if not 0 <= max_retries <= 5:
            raise ValueError("max_retries must be between 0 and 5")
        self._settings = settings
        self._client_factory = client_factory
        self._max_retries = max_retries
        self._client: Groq | None = None

    def _configuration(self) -> tuple[str, str, float, int, int]:
        try:
            settings = self._settings or get_settings()
        except ValidationError:
            raise GroqConfigurationError(
                "Groq service configuration is invalid."
            ) from None
        secret = settings.groq_api_key
        if secret is None:
            raise GroqConfigurationError("Groq API credentials are not configured.")

        api_key = secret.get_secret_value().strip()
        if not api_key or api_key.casefold() in _PLACEHOLDER_KEYS:
            raise GroqConfigurationError("Groq API credentials are not configured.")

        model = settings.groq_model.strip()
        if not model:
            raise GroqConfigurationError("A Groq model must be configured.")

        return (
            api_key,
            model,
            settings.groq_timeout_seconds,
            settings.groq_max_tokens,
            settings.chat_history_limit,
        )

    def _get_client(self, api_key: str, timeout: float) -> Groq:
        if self._client is None:
            try:
                self._client = self._client_factory(
                    api_key=api_key,
                    timeout=timeout,
                    max_retries=self._max_retries,
                )
            except Exception:
                raise GroqConfigurationError(
                    "The Groq client could not be initialized."
                ) from None
        return self._client

    @staticmethod
    def _read_message_field(
        message: MessageLike | Mapping[str, object],
        field: str,
    ) -> object:
        if isinstance(message, Mapping):
            return message.get(field)
        return getattr(message, field, None)

    def _build_messages(
        self,
        previous_messages: Sequence[MessageLike | Mapping[str, object]],
        latest_user_message: str,
        history_limit: int,
    ) -> list[dict[str, str]]:
        if not isinstance(latest_user_message, str) or not latest_user_message.strip():
            raise GroqInputError("The latest user message must contain text.")

        bounded_history = (
            list(previous_messages[-history_limit:]) if history_limit else []
        )
        messages = [
            {"role": "system", "content": HEALTHCARE_SYSTEM_PROMPT.strip()}
        ]

        for message in bounded_history:
            role = self._read_message_field(message, "role")
            content = self._read_message_field(message, "content")
            if role not in ("user", "assistant"):
                raise GroqInputError("Conversation history contains an unsupported role.")
            if not isinstance(content, str) or not content.strip():
                raise GroqInputError("Conversation history contains invalid content.")
            messages.append({"role": role, "content": content})

        # The latest user message is supplied separately and appended once.
        messages.append({"role": "user", "content": latest_user_message})
        return messages

    @staticmethod
    def _extract_response(response: object) -> str:
        choices = getattr(response, "choices", None)
        if not isinstance(choices, (list, tuple)) or not choices:
            raise GroqResponseError("Groq returned an invalid response.")

        choice = choices[0]
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason in ("length", "max_tokens"):
            raise GroqTruncatedResponseError(
                "Groq response reached the configured output limit."
            )

        message = getattr(choice, "message", None)
        if message is None or getattr(message, "role", None) != "assistant":
            raise GroqResponseError("Groq returned an invalid response.")

        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise GroqResponseError("Groq returned an empty response.")
        return content.strip()

    def generate_response(
        self,
        previous_messages: Sequence[MessageLike | Mapping[str, object]],
        latest_user_message: str,
    ) -> str:
        """Generate one final assistant answer from prior history and the latest turn.

        Returns only the final assistant ``message.content`` string. It does not
        read or return provider reasoning fields, metadata, or usage information.
        """

        api_key, model, timeout, max_tokens, history_limit = self._configuration()
        messages = self._build_messages(
            previous_messages,
            latest_user_message,
            history_limit,
        )
        client = self._get_client(api_key, timeout)
        request: dict[str, object] = {
            "model": model,
            "messages": messages,
            "max_completion_tokens": max_tokens,
            "stream": False,
        }
        if model in _GPT_OSS_MODELS:
            request["reasoning_effort"] = "low"
            request["include_reasoning"] = False

        reasoning_effort = request.get("reasoning_effort")
        started_at = perf_counter()
        try:
            response = client.chat.completions.create(**request)
        except groq.AuthenticationError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqAuthenticationError(
                "Groq rejected the configured API credentials."
            ) from None
        except groq.RateLimitError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqRateLimitError(
                "Groq is temporarily rate limited. Please try again later."
            ) from None
        except groq.APITimeoutError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqTimeoutError("The Groq request timed out.") from None
        except groq.APIConnectionError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqProviderError("Groq could not be reached.") from None
        except groq.BadRequestError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqModelError(
                "Groq rejected the configured model or request."
            ) from None
        except groq.APIStatusError as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqProviderError("Groq could not complete the request.") from None
        except Exception as exc:
            self._log_provider_failure(exc, model, max_tokens, reasoning_effort, started_at)
            raise GroqProviderError("Groq could not complete the request.") from None

        self._log_provider_response(
            response,
            model=model,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            duration_ms=(perf_counter() - started_at) * 1000,
        )
        try:
            return self._extract_response(response)
        except GroqServiceError:
            raise
        except Exception:
            raise GroqResponseError("Groq returned an invalid response.") from None

    @staticmethod
    def _usage_value(usage: object, field: str) -> int | None:
        value = getattr(usage, field, None) if usage is not None else None
        return value if isinstance(value, int) else None

    @classmethod
    def _log_provider_response(
        cls,
        response: object,
        *,
        model: str,
        max_tokens: int,
        reasoning_effort: object,
        duration_ms: float,
    ) -> None:
        choices = getattr(response, "choices", None)
        first_choice = choices[0] if isinstance(choices, (list, tuple)) and choices else None
        finish_reason = getattr(first_choice, "finish_reason", None)
        if not isinstance(finish_reason, str):
            finish_reason = None
        message = getattr(first_choice, "message", None)
        content = getattr(message, "content", None)
        usage = getattr(response, "usage", None)
        completion_details = getattr(usage, "completion_tokens_details", None)
        reasoning_tokens = getattr(completion_details, "reasoning_tokens", None)
        if not isinstance(reasoning_tokens, int):
            reasoning_tokens = None

        logger.info(
            "Groq completion metadata",
            extra={
                "groq_event": "completion_metadata",
                "model_identifier": model,
                "completion_token_limit": max_tokens,
                "reasoning_effort": reasoning_effort,
                "provider_http_status": 200,
                "provider_exception_category": None,
                "completion_finish_reason": finish_reason,
                "prompt_token_count": cls._usage_value(usage, "prompt_tokens"),
                "completion_token_count": cls._usage_value(usage, "completion_tokens"),
                "reasoning_token_count": reasoning_tokens,
                "assistant_content_present": isinstance(content, str) and bool(content.strip()),
                "assistant_content_length": len(content) if isinstance(content, str) else 0,
                "request_duration_ms": round(duration_ms, 2),
            },
        )

    @staticmethod
    def _log_provider_failure(
        error: Exception,
        model: str,
        max_tokens: int,
        reasoning_effort: object,
        started_at: float,
    ) -> None:
        status_code = getattr(error, "status_code", None)
        logger.warning(
            "Groq completion request failed",
            extra={
                "groq_event": "request_failed",
                "model_identifier": model,
                "completion_token_limit": max_tokens,
                "reasoning_effort": reasoning_effort,
                "provider_http_status": status_code if isinstance(status_code, int) else None,
                "provider_exception_category": type(error).__name__,
                "completion_finish_reason": None,
                "prompt_token_count": None,
                "completion_token_count": None,
                "reasoning_token_count": None,
                "assistant_content_present": None,
                "assistant_content_length": None,
                "request_duration_ms": round((perf_counter() - started_at) * 1000, 2),
            },
        )
