from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI

from config.settings import settings


def get_gemini_llm(
    *,
    model: str | None = None,
    temperature: float = 0.2,
    **kwargs: Any,
) -> ChatGoogleGenerativeAI:
    """Return a configured ChatGoogleGenerativeAI instance from bow/.env."""
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured in bow/.env")

    return ChatGoogleGenerativeAI(
        model=model or settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=temperature,
        timeout=kwargs.pop("timeout", settings.llm_timeout_seconds),
        max_retries=kwargs.pop("max_retries", 1),
        **kwargs,
    )
