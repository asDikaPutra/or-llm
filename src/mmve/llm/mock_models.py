"""Deterministic LangChain BaseChatModel implementations for offline testing and Phase 8 benchmarking."""

from __future__ import annotations

import json
from typing import Any, Callable

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedChatModel(BaseChatModel):
    """LangChain BaseChatModel returning scripted responses or invoking a deterministic policy function.

    Enables 100% reproducible, offline unit tests and Phase 8 with-vs-without-verifier
    benchmarks using the exact same LangChain/LangGraph pipeline as production LLMs.
    """

    responses: list[str] = []
    responder: Callable[[list[BaseMessage], int], str] | None = None
    call_count: int = 0
    model_label: str = "scripted-chat-model"

    @property
    def _llm_type(self) -> str:
        return self.model_label

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        idx = self.call_count
        self.call_count += 1
        if self.responder is not None:
            text = self.responder(messages, idx)
        elif idx < len(self.responses):
            text = self.responses[idx]
        elif self.responses:
            text = self.responses[-1]
        else:
            text = json.dumps({"error": "no scripted response configured"})
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])
