from typing import Any, Optional, Type

from .base_provider import BaseLLMProvider
from ..logger import setup_logger

logger = setup_logger(__name__)


def _resolve_provider_class(provider_name: str) -> Type[BaseLLMProvider]:
    provider_key = provider_name.lower()

    if provider_key == "claude":
        from .claude_provider import ClaudeProvider

        return ClaudeProvider
    if provider_key == "deepseek":
        from .deepseek_provider import DeepSeekProvider

        return DeepSeekProvider
    if provider_key == "gemini":
        from .gemini_provider import GeminiProvider

        return GeminiProvider
    if provider_key == "grok":
        from .grok_provider import GrokProvider

        return GrokProvider
    if provider_key == "openai":
        from .openai_provider import OpenAIProvider

        return OpenAIProvider

    raise ValueError(
        f"Unknown LLM provider: {provider_name}. "
        "Available providers: claude, deepseek, gemini, grok, openai"
    )


def _is_auth_like_error(exc: Exception) -> bool:
    error_name = exc.__class__.__name__.lower()
    error_message = str(exc).lower()
    auth_markers = (
        "auth",
        "api key",
        "api_key",
        "unauthorized",
        "forbidden",
        "401",
        "403",
        "invalid x-api-key",
        "invalid_api_key",
        "incorrect api key",
    )
    return any(marker in error_name for marker in auth_markers) or any(
        marker in error_message for marker in auth_markers
    )


class PrimaryFallbackProvider(BaseLLMProvider):
    def __init__(self, primary_provider: BaseLLMProvider, fallback_provider: BaseLLMProvider):
        super().__init__(api_key=primary_provider.api_key, model=primary_provider.model)
        self.primary_provider = primary_provider
        self.fallback_provider = fallback_provider
        self._active_provider = primary_provider

    @property
    def provider_name(self) -> str:
        return self._active_provider.provider_name

    @property
    def default_model(self) -> str:
        return self._active_provider.default_model

    @property
    def active_provider_name(self) -> str:
        return self._active_provider.provider_name

    @property
    def active_model(self) -> str:
        return self._active_provider.model

    def _switch_to_fallback(self, exc: Exception, operation: str) -> None:
        logger.warning(
            "Primary provider '%s' failed %s with an auth/key error; switching to fallback '%s'",
            self.primary_provider.provider_name,
            operation,
            self.fallback_provider.provider_name,
        )
        logger.debug("Primary provider failure detail: %s", exc)
        self._active_provider = self.fallback_provider
        self.api_key = self._active_provider.api_key
        self.model = self._active_provider.model

    def _call_with_fallback(self, operation: str, fn_name: str, *args, **kwargs) -> Any:
        provider = self._active_provider
        call = getattr(provider, fn_name)

        try:
            return call(*args, **kwargs)
        except Exception as exc:
            if provider is self.primary_provider and _is_auth_like_error(exc):
                self._switch_to_fallback(exc, operation)
                return getattr(self._active_provider, fn_name)(*args, **kwargs)
            raise

    def generate(self, messages, max_tokens: int = 2000, temperature: float = 1.0, **kwargs) -> str:
        return self._call_with_fallback(
            "during text generation",
            "generate",
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            **kwargs,
        )

    def generate_with_tools(
        self,
        messages,
        tools,
        max_tokens: int = 2000,
        max_iterations: int = 8,
        **kwargs,
    ) -> str:
        return self._call_with_fallback(
            "during tool-enabled generation",
            "generate_with_tools",
            messages,
            tools,
            max_tokens=max_tokens,
            max_iterations=max_iterations,
            **kwargs,
        )


def _build_provider(provider_name: str, **kwargs) -> BaseLLMProvider:
    provider_class = _resolve_provider_class(provider_name)
    return provider_class(**kwargs)


def get_llm_provider(
    provider_name: str,
    fallback_provider_name: Optional[str] = None,
    fallback_api_key: Optional[str] = None,
    fallback_model: Optional[str] = None,
    **kwargs,
) -> BaseLLMProvider:
    try:
        primary_provider = _build_provider(provider_name, **kwargs)
    except Exception as exc:
        if fallback_provider_name and _is_auth_like_error(exc):
            logger.warning(
                "Primary provider '%s' could not initialize due to auth/key issue; using fallback '%s'",
                provider_name,
                fallback_provider_name,
            )
            return _build_provider(
                fallback_provider_name,
                api_key=fallback_api_key,
                model=fallback_model,
            )
        raise

    if not fallback_provider_name:
        return primary_provider

    try:
        fallback_provider = _build_provider(
            fallback_provider_name,
            api_key=fallback_api_key,
            model=fallback_model,
        )
    except Exception as exc:
        if _is_auth_like_error(exc):
            logger.warning(
                "Fallback provider '%s' is configured but unavailable due to auth/key issue; continuing with primary '%s'",
                fallback_provider_name,
                provider_name,
            )
            return primary_provider
        raise

    logger.info(
        "LLM fallback configured: primary=%s (%s), fallback=%s (%s)",
        primary_provider.provider_name,
        primary_provider.model,
        fallback_provider.provider_name,
        fallback_provider.model,
    )
    return PrimaryFallbackProvider(primary_provider=primary_provider, fallback_provider=fallback_provider)


__all__ = [
    "BaseLLMProvider",
    "PrimaryFallbackProvider",
    "get_llm_provider",
]
