"""Zero-extra-dependency LangChain BaseChatModel adapter for Google AI Studio (Gemini REST API).

Uses Google AI Studio's official OpenAI-compatible chat completions endpoint
(`https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`)
over `httpx` with `Authorization: Bearer <GOOGLE_API_KEY>` so MMVE works with
Google AI Studio out-of-the-box and with proxy-swapped HTTP credentials.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
GEMINI_OPENAI_COMPAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GeminiAIStudioChatModel(BaseChatModel):
    """LangChain BaseChatModel backed by Google AI Studio (Gemini) REST API."""

    model: str = DEFAULT_GEMINI_MODEL
    temperature: float = 0.0
    timeout_s: float = 90.0
    max_retries: int = 3
    retry_backoff_s: float = 2.0
    json_mode: bool = True
    endpoint_url: str = GEMINI_OPENAI_COMPAT_URL
    api_key_env: str = "GOOGLE_API_KEY"

    @property
    def _llm_type(self) -> str:
        return "gemini-ai-studio-rest"

    def _resolve_api_key(self) -> str:
        key = os.environ.get(self.api_key_env) or os.environ.get("GEMINI_API_KEY") or ""
        if not key.strip():
            raise RuntimeError(
                f"Missing Google AI Studio API key. Set {self.api_key_env} (or GEMINI_API_KEY)."
            )
        return key.strip()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        api_key = self._resolve_api_key()
        payload_msgs: list[dict[str, str]] = []
        for m in messages:
            if isinstance(m, SystemMessage):
                role = "system"
            elif isinstance(m, AIMessage):
                role = "assistant"
            else:
                role = "user"
            payload_msgs.append({"role": role, "content": str(m.content)})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": payload_msgs,
            "temperature": self.temperature,
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        if stop:
            body["stop"] = stop

        last_exc: Exception | None = None
        resp: httpx.Response | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = httpx.post(
                    self.endpoint_url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=self.timeout_s,
                )
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    time.sleep(self.retry_backoff_s * (2**attempt))
                    continue
                resp.raise_for_status()
                break
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff_s * (2**attempt))
                    continue
                raise
        if resp is None:
            raise last_exc or RuntimeError("Gemini REST request failed with no response")

        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        usage_meta = {
            "input_tokens": int(usage.get("prompt_tokens", 0)),
            "output_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0)),
        }
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(content=text, usage_metadata=usage_meta),
                )
            ]
        )
