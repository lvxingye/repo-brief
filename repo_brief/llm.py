# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Pure-stdlib OpenAI-compatible Chat Completions client (single-turn, no client tool loop)."""

from __future__ import annotations

import json
from typing import Any

from .config import LLMConfig, SearchConfig, is_deepseek_endpoint
from .http_utils import HTTPErrorInfo, http_request
from .models import LLMResponse

_DISABLE_THINKING_VALUES = {"none", "off", "disabled", "false", "0"}
_VALID_EFFORTS = {"low", "medium", "high", "max"}


def resolve_chat_completions_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL into its chat/completions endpoint."""
    cleaned = base_url.rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/chat/completions"
    return f"{cleaned}/v1/chat/completions"


def _normalize_thinking(thinking: str) -> tuple[bool, str]:
    """Return (enabled, reasoning_effort) normalized from LLM_THINKING."""
    value = (thinking or "medium").strip().lower()
    if value in _DISABLE_THINKING_VALUES:
        return False, ""
    if value in _VALID_EFFORTS:
        return True, value
    return True, "medium"


def _apply_thinking_params(
    payload: dict[str, Any],
    *,
    is_deepseek: bool,
    thinking_enabled: bool,
    effort: str,
) -> None:
    """Attach thinking/reasoning parameters compatible with DeepSeek or OpenAI endpoints."""
    if is_deepseek:
        payload["thinking"] = {"type": "enabled" if thinking_enabled else "disabled"}
        if thinking_enabled and effort:
            # DeepSeek docs mention low/high/max (some endpoints also accept medium).
            payload["reasoning_effort"] = effort
    elif thinking_enabled and effort:
        payload["reasoning_effort"] = effort


def _should_retry_without_field(error_text: str, field_name: str) -> bool:
    """Heuristic check for HTTP 400 errors mentioning an unsupported parameter."""
    lower = error_text.lower()
    return field_name.lower() in lower and any(
        hint in lower
        for hint in ("unknown", "unsupported", "invalid", "not allowed", "not supported", "unrecognized", "enum")
    )


def call_chat_completion(
    llm_cfg: LLMConfig,
    *,
    system_prompt: str,
    user_prompt: str,
    model_override: str = "",
    thinking_override: str | None = None,
    enable_builtin_search: bool = False,
    search_cfg: SearchConfig | None = None,
    max_tokens_override: int | None = None,
) -> LLMResponse:
    """Execute a single-turn OpenAI-compatible Chat Completions request via urllib."""
    endpoint = resolve_chat_completions_url(llm_cfg.base_url)
    is_ds = is_deepseek_endpoint(llm_cfg.base_url)
    model = model_override or llm_cfg.model
    thinking_raw = llm_cfg.thinking if thinking_override is None else thinking_override
    thinking_enabled, effort = _normalize_thinking(thinking_raw)

    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
    }

    max_tokens = max_tokens_override if max_tokens_override is not None else llm_cfg.max_tokens
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    # Apply vendor-specific extra_body fields without overwriting core keys.
    for key, val in llm_cfg.extra_body.items():
        if key not in {"model", "messages", "stream"}:
            payload[key] = val

    _apply_thinking_params(
        payload,
        is_deepseek=is_ds,
        thinking_enabled=thinking_enabled,
        effort=effort,
    )

    builtin_applied = False
    if enable_builtin_search and search_cfg is not None:
        if search_cfg.builtin_extra_body:
            for key, val in search_cfg.builtin_extra_body.items():
                payload[key] = val
            builtin_applied = True
        elif is_ds and search_cfg.builtin_tool_type in {"auto", "deepseek_web_search"}:
            # Server-side DeepSeek web search; executes inline without client tool loops.
            payload["tools"] = [
                {"type": "deepseek_web_search", "name": "deepseek_web_search"}
            ]
            builtin_applied = True

    headers = {
        "Authorization": f"Bearer {llm_cfg.api_key}",
        "Content-Type": "application/json; charset=utf-8",
    }

    warnings: list[str] = []
    # Retry up to 3 times if provider rejects optional thinking or built-in search parameters.
    raw_json: dict[str, Any] | None = None
    for _ in range(4):
        try:
            _, _, body = http_request(
                endpoint,
                method="POST",
                headers=headers,
                json_body=payload,
                timeout=llm_cfg.timeout,
                retries=2,
            )
            raw_json = json.loads(body.decode("utf-8"))
            break
        except HTTPErrorInfo as exc:
            if exc.status != 400:
                raise
            err_text = exc.body_preview
            if builtin_applied and "tools" in payload and _should_retry_without_field(err_text, "tool"):
                payload.pop("tools", None)
                builtin_applied = False
                warnings.append("Endpoint rejected built-in search tool; retried without it.")
                continue
            if "reasoning_effort" in payload and _should_retry_without_field(err_text, "reasoning_effort"):
                old_effort = payload["reasoning_effort"]
                if old_effort == "medium" and is_ds:
                    payload["reasoning_effort"] = "high"
                    warnings.append("DeepSeek rejected reasoning_effort='medium'; retried with 'high'.")
                else:
                    payload.pop("reasoning_effort", None)
                    warnings.append(f"Endpoint rejected reasoning_effort='{old_effort}'; retried without it.")
                continue
            if "thinking" in payload and _should_retry_without_field(err_text, "thinking"):
                payload.pop("thinking", None)
                warnings.append("Endpoint rejected 'thinking' parameter; retried without it.")
                continue
            raise

    if raw_json is None:
        raise RuntimeError("LLM call failed after parameter compatibility retries.")

    choices = raw_json.get("choices") or []
    if not choices:
        raise RuntimeError("LLM response did not contain any choices.")

    choice = choices[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    reasoning = str(message.get("reasoning_content") or "")

    return LLMResponse(
        content=str(content),
        reasoning_content=reasoning,
        model=str(raw_json.get("model") or model),
        usage=dict(raw_json.get("usage") or {}),
        raw_finish_reason=str(choice.get("finish_reason") or ""),
        warnings=warnings,
    )
