"""Classify API failures without exposing raw responses, prompts, or credentials."""
from openai import APIConnectionError, APITimeoutError, OpenAIError

SAFE_CODES = {
    "invalid_api_key", "insufficient_quota", "rate_limit_exceeded",
    "model_not_found", "permission_denied", "unsupported_parameter",
    "invalid_request_error", "billing_hard_limit_reached",
}


def describe_openai_error(error: OpenAIError) -> tuple[dict, str]:
    """Return allowlisted log fields and an actionable Discord message."""
    status = getattr(error, "status_code", None)
    code = getattr(error, "code", None)
    metadata = {
        "error_type": type(error).__name__,
        "http_status": status if type(status) is int else None,
        "error_code": code if isinstance(code, str) and code in SAFE_CODES else "unknown",
    }
    if isinstance(error, APITimeoutError):
        message = "AI evaluation timed out. Please try again later."
    elif isinstance(error, APIConnectionError):
        message = "Unable to connect to OpenAI. Check the bot computer's network connection."
    elif status == 401:
        message = "AI authentication failed. The bot owner should check OPENAI_API_KEY and restart the bot."
    elif status == 429 and code in {"insufficient_quota", "billing_hard_limit_reached"}:
        message = "OpenAI API quota is exhausted. The bot owner should check API billing and project limits."
    elif status == 429:
        message = "OpenAI rate limit reached. Please wait a minute and try again."
    elif status in {403, 404}:
        message = "The configured AI model is unavailable to this API project. The bot owner should check model access."
    elif status == 400:
        message = "OpenAI rejected the evaluation request. The bot owner should check the terminal diagnostics."
    else:
        message = "AI evaluation is unavailable right now. Please try again later."
    return metadata, message
