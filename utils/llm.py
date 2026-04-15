"""
Unified LLM client that supports Anthropic and OpenAI.
OpenAI requests use the Responses API while preserving the existing agent-facing
LLMClient surface.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Generator

from config import LLMProvider, PipelineConfig


@dataclass
class LLMResponse:
    """Structured response from the LLM."""
    content: str
    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class LLMClient:
    """Unified client for Anthropic and OpenAI APIs."""

    def __init__(self, config: PipelineConfig, request_timeout_sec: float | None = None):
        self.config = config
        self._anthropic_client = None
        self._openai_client = None
        resolved_timeout = (
            float(request_timeout_sec)
            if request_timeout_sec is not None
            else float(os.getenv("LLM_REQUEST_TIMEOUT_SEC", "240") or 240)
        )
        self._request_timeout_sec = max(30.0, resolved_timeout)

    def with_timeout(self, request_timeout_sec: float | None) -> "LLMClient":
        return LLMClient(self.config, request_timeout_sec=request_timeout_sec)

    def _get_anthropic_client(self):
        if self._anthropic_client is None:
            try:
                from anthropic import Anthropic
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Anthropic provider selected but dependency is missing. "
                    "Install with: uv pip install --python '/Users/vishak/Projects/Codex Projects/.venv/bin/python' anthropic"
                ) from exc
            try:
                self._anthropic_client = Anthropic(
                    api_key=self.config.get_api_key(),
                    timeout=self._request_timeout_sec,
                )
            except TypeError:
                # Backward compatibility for older anthropic client versions.
                self._anthropic_client = Anthropic(api_key=self.config.get_api_key())
        return self._anthropic_client

    def _get_openai_client(self):
        if self._openai_client is None:
            try:
                from openai import OpenAI
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "OpenAI provider selected but dependency is missing. "
                    "Install with: uv pip install --python '/Users/vishak/Projects/Codex Projects/.venv/bin/python' openai"
                ) from exc
            self._openai_client = OpenAI(
                api_key=self.config.get_api_key(),
                timeout=self._request_timeout_sec,
                max_retries=2,
            )
        return self._openai_client

    def _openai_model_supports_reasoning_controls(self, model_override: str = "") -> bool:
        model = str(model_override or self.config.get_model() or "").strip().lower()
        if not model:
            return False
        return model.startswith("gpt-5") or model.startswith("o1") or model.startswith("o3") or model.startswith("o4")

    def _openai_token_limit_kwargs(self, model_override: str = "") -> dict[str, Any]:
        token_limit = int(self.config.max_output_tokens or 0)
        if token_limit <= 0:
            return {}
        return {"max_output_tokens": token_limit}

    def _openai_sampling_kwargs(self, model_override: str = "") -> dict[str, Any]:
        temperature = float(self.config.temperature)
        if self._openai_model_supports_reasoning_controls(model_override):
            if abs(temperature - 1.0) < 1e-9:
                return {"temperature": 1.0}
            return {}
        return {"temperature": temperature}

    def _openai_reasoning_kwargs(self, model_override: str = "") -> dict[str, Any]:
        if not self._openai_model_supports_reasoning_controls(model_override):
            return {}
        effort = str(os.getenv("OPENAI_RESPONSES_REASONING_EFFORT", "minimal")).strip().lower() or "minimal"
        summary = str(os.getenv("OPENAI_RESPONSES_REASONING_SUMMARY", "auto")).strip().lower() or "auto"
        return {
            "reasoning": {
                "effort": effort,
                "summary": summary,
            }
        }

    def _openai_text_kwargs(
        self,
        *,
        schema_name: str = "",
        schema: dict[str, Any] | None = None,
        schema_description: str = "",
    ) -> dict[str, Any]:
        verbosity = str(os.getenv("OPENAI_RESPONSES_VERBOSITY", "medium")).strip().lower() or "medium"
        if schema:
            return {
                "text": {
                    "verbosity": verbosity,
                    "format": {
                        "type": "json_schema",
                        "name": schema_name or "structured_output",
                        "description": schema_description or "Structured JSON response",
                        "schema": schema,
                        "strict": True,
                    },
                }
            }
        return {"text": {"verbosity": verbosity}}

    @staticmethod
    def _openai_message_text(message: Any) -> str:
        content = getattr(message, "content", "")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, str) and block.strip():
                    parts.append(block)
                    continue
                if isinstance(block, dict):
                    text_value = block.get("text", "")
                    if isinstance(text_value, str) and text_value.strip():
                        parts.append(text_value)
                        continue
                    nested = block.get("content", "")
                    if isinstance(nested, str) and nested.strip():
                        parts.append(nested)
                        continue
                text_attr = getattr(block, "text", "")
                if isinstance(text_attr, str) and text_attr.strip():
                    parts.append(text_attr)
            if parts:
                return "\n".join(parts)
        refusal = getattr(message, "refusal", "")
        if isinstance(refusal, str) and refusal.strip():
            return refusal
        return ""

    @classmethod
    def _openai_response_text(cls, response: Any) -> str:
        output_text = getattr(response, "output_text", "")
        if isinstance(output_text, str) and output_text.strip():
            return output_text
        output = getattr(response, "output", None)
        if not isinstance(output, list):
            return ""
        parts: list[str] = []
        for item in output:
            item_type = getattr(item, "type", "")
            if item_type != "message":
                continue
            content = getattr(item, "content", [])
            if not isinstance(content, list):
                continue
            for block in content:
                block_type = getattr(block, "type", "")
                if block_type == "output_text":
                    text_value = getattr(block, "text", "")
                    if isinstance(text_value, str) and text_value.strip():
                        parts.append(text_value)
                elif block_type == "refusal":
                    refusal = getattr(block, "refusal", "")
                    if isinstance(refusal, str) and refusal.strip():
                        parts.append(refusal)
        return "\n".join(parts)

    @staticmethod
    def _openai_response_tool_calls(response: Any) -> list[dict[str, Any]]:
        output = getattr(response, "output", None)
        if not isinstance(output, list):
            return []
        tool_calls: list[dict[str, Any]] = []
        for item in output:
            if getattr(item, "type", "") != "function_call":
                continue
            raw_args = getattr(item, "arguments", "") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                parsed_args = {"_raw": raw_args}
            tool_calls.append(
                {
                    "id": getattr(item, "id", "") or getattr(item, "call_id", ""),
                    "name": getattr(item, "name", ""),
                    "arguments": parsed_args,
                }
            )
        return tool_calls

    @staticmethod
    def _openai_usage_tokens(response: Any) -> tuple[int, int]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return 0, 0
        try:
            input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        except (TypeError, ValueError):
            input_tokens = 0
        try:
            output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        except (TypeError, ValueError):
            output_tokens = 0
        return input_tokens, output_tokens

    @staticmethod
    def _openai_responses_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            if tool.get("type") != "function":
                continue
            fn = tool.get("function", {})
            if not isinstance(fn, dict):
                continue
            converted.append(
                {
                    "type": "function",
                    "name": str(fn.get("name", "tool")).strip() or "tool",
                    "description": str(fn.get("description", "")).strip(),
                    "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                    "strict": True,
                }
            )
        return converted

    def _openai_responses_base_kwargs(self, model_override: str = "") -> dict[str, Any]:
        model = str(model_override or self.config.get_model()).strip()
        return {
            "model": model,
            **self._openai_sampling_kwargs(model),
            **self._openai_token_limit_kwargs(model),
            **self._openai_reasoning_kwargs(model),
        }

    def _openai_response_to_llm_response(self, response: Any, *, model_override: str = "") -> LLMResponse:
        input_tokens, output_tokens = self._openai_usage_tokens(response)
        return LLMResponse(
            content=self._openai_response_text(response),
            model=str(model_override or getattr(response, "model", "") or "").strip(),
            provider="openai",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=0,
            tool_calls=self._openai_response_tool_calls(response),
        )

    @staticmethod
    def _is_anthropic_billing_error(exc: Exception) -> bool:
        text = str(exc or "").lower()
        return (
            "credit balance is too low" in text
            or "plans & billing" in text
            or "purchase credits" in text
            or "billing" in text and "anthropic" in text
        )

    def _can_fallback_to_openai(self) -> bool:
        key = str(self.config.openai_api_key or os.getenv("OPENAI_API_KEY", "")).strip()
        model = str(self.config.openai_model or "").strip()
        return bool(key and model)

    def _fallback_invoke_openai(self, system_prompt: str, user_message: str, model_override: str = "") -> LLMResponse:
        client = self._get_openai_client()
        model = str(model_override or self.config.openai_model).strip()
        response = client.responses.create(
            instructions=system_prompt,
            input=user_message,
            **self._openai_responses_base_kwargs(model),
            **self._openai_text_kwargs(),
        )
        return self._openai_response_to_llm_response(response, model_override=model)

    def _fallback_invoke_openai_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]],
        tool_choice: str,
        model_override: str = "",
    ) -> LLMResponse:
        client = self._get_openai_client()
        model = str(model_override or self.config.openai_model).strip()
        response = client.responses.create(
            instructions=system_prompt,
            input=user_message,
            tools=self._openai_responses_tools(tools),
            tool_choice=tool_choice,
            parallel_tool_calls=False,
            **self._openai_responses_base_kwargs(model),
            **self._openai_text_kwargs(),
        )
        return self._openai_response_to_llm_response(response, model_override=model)

    def invoke(self, system_prompt: str, user_message: str, model_override: str = "") -> LLMResponse:
        """Send a message to the configured LLM and return structured response."""
        start_time = time.time()
        try:
            if self.config.provider == LLMProvider.ANTHROPIC:
                if model_override:
                    response = self._invoke_anthropic(system_prompt, user_message, model_override=model_override)
                else:
                    response = self._invoke_anthropic(system_prompt, user_message)
            else:
                if model_override:
                    response = self._invoke_openai(system_prompt, user_message, model_override=model_override)
                else:
                    response = self._invoke_openai(system_prompt, user_message)
        except Exception as exc:
            if (
                self.config.provider == LLMProvider.ANTHROPIC
                and self._is_anthropic_billing_error(exc)
                and self._can_fallback_to_openai()
            ):
                if model_override:
                    response = self._fallback_invoke_openai(system_prompt, user_message, model_override=model_override)
                else:
                    response = self._fallback_invoke_openai(system_prompt, user_message)
            else:
                raise

        response.latency_ms = (time.time() - start_time) * 1000
        return response

    def stream(self, system_prompt: str, user_message: str) -> Generator[str, None, None]:
        """Stream response tokens from the configured LLM."""
        if self.config.provider == LLMProvider.ANTHROPIC:
            yield from self._stream_anthropic(system_prompt, user_message)
        else:
            yield from self._stream_openai(system_prompt, user_message)

    def invoke_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]],
        tool_choice: str = "auto",
        model_override: str = "",
    ) -> LLMResponse:
        """
        Send a message with tool definitions and return tool calls requested by the LLM.

        The `tools` argument should follow OpenAI's function-tool schema:
          [{"type": "function", "function": {...}}]
        """
        start_time = time.time()
        try:
            if self.config.provider == LLMProvider.ANTHROPIC:
                if model_override:
                    response = self._invoke_anthropic_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                        model_override=model_override,
                    )
                else:
                    response = self._invoke_anthropic_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                    )
            else:
                if model_override:
                    response = self._invoke_openai_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                        model_override=model_override,
                    )
                else:
                    response = self._invoke_openai_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                    )
        except Exception as exc:
            if (
                self.config.provider == LLMProvider.ANTHROPIC
                and self._is_anthropic_billing_error(exc)
                and self._can_fallback_to_openai()
            ):
                if model_override:
                    response = self._fallback_invoke_openai_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                        model_override=model_override,
                    )
                else:
                    response = self._fallback_invoke_openai_with_tools(
                        system_prompt,
                        user_message,
                        tools,
                        tool_choice,
                    )
            else:
                raise
        response.latency_ms = (time.time() - start_time) * 1000
        return response

    def invoke_with_json_schema(
        self,
        system_prompt: str,
        user_message: str,
        schema_name: str,
        schema: dict[str, Any],
        schema_description: str = "",
        model_override: str = "",
    ) -> LLMResponse:
        start_time = time.time()
        if self.config.provider == LLMProvider.ANTHROPIC:
            response = self.invoke(
                system_prompt,
                f"{user_message}\n\nReturn only JSON matching this schema:\n{json.dumps(schema, ensure_ascii=True)}",
                model_override=model_override,
            )
            response.latency_ms = (time.time() - start_time) * 1000
            return response
        client = self._get_openai_client()
        model = str(model_override or self.config.get_model()).strip()
        response = client.responses.create(
            instructions=system_prompt,
            input=user_message,
            **self._openai_responses_base_kwargs(model),
            **self._openai_text_kwargs(
                schema_name=schema_name,
                schema=schema,
                schema_description=schema_description,
            ),
        )
        llm_response = self._openai_response_to_llm_response(response, model_override=model)
        llm_response.latency_ms = (time.time() - start_time) * 1000
        return llm_response

    def _invoke_anthropic(self, system_prompt: str, user_message: str, model_override: str = "") -> LLMResponse:
        client = self._get_anthropic_client()
        model = str(model_override or self.config.get_model()).strip()
        response = client.messages.create(
            model=model,
            max_tokens=self.config.max_output_tokens,
            temperature=self.config.temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
        )
        return LLMResponse(
            content=response.content[0].text,
            model=model,
            provider="anthropic",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=0,
        )

    def _invoke_anthropic_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]],
        tool_choice: str,
        model_override: str = "",
    ) -> LLMResponse:
        client = self._get_anthropic_client()
        model = str(model_override or self.config.get_model()).strip()
        anthropic_tools = []
        for tool in tools:
            fn = tool.get("function", {})
            anthropic_tools.append(
                {
                    "name": fn.get("name", "tool"),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get(
                        "parameters",
                        {"type": "object", "properties": {}},
                    ),
                }
            )

        response = client.messages.create(
            model=model,
            max_tokens=self.config.max_output_tokens,
            temperature=self.config.temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
            tools=anthropic_tools,
            tool_choice={"type": tool_choice},
        )

        content_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for block in response.content:
            block_type = getattr(block, "type", "")
            if block_type == "text":
                content_parts.append(getattr(block, "text", ""))
            elif block_type == "tool_use":
                tool_calls.append(
                    {
                        "id": getattr(block, "id", ""),
                        "name": getattr(block, "name", ""),
                        "arguments": getattr(block, "input", {}) or {},
                    }
                )

        return LLMResponse(
            content="\n".join(p for p in content_parts if p),
            model=model,
            provider="anthropic",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=0,
            tool_calls=tool_calls,
        )

    def _invoke_openai(self, system_prompt: str, user_message: str, model_override: str = "") -> LLMResponse:
        client = self._get_openai_client()
        model = str(model_override or self.config.get_model()).strip()
        response = client.responses.create(
            instructions=system_prompt,
            input=user_message,
            **self._openai_responses_base_kwargs(model),
            **self._openai_text_kwargs(),
        )
        return self._openai_response_to_llm_response(response, model_override=model)

    def _invoke_openai_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]],
        tool_choice: str,
        model_override: str = "",
    ) -> LLMResponse:
        client = self._get_openai_client()
        model = str(model_override or self.config.get_model()).strip()
        response = client.responses.create(
            instructions=system_prompt,
            input=user_message,
            tools=self._openai_responses_tools(tools),
            tool_choice=tool_choice,
            parallel_tool_calls=False,
            **self._openai_responses_base_kwargs(model),
            **self._openai_text_kwargs(),
        )
        return self._openai_response_to_llm_response(response, model_override=model)

    def _stream_anthropic(self, system_prompt: str, user_message: str) -> Generator[str, None, None]:
        client = self._get_anthropic_client()
        with client.messages.stream(
            model=self.config.get_model(),
            max_tokens=self.config.max_output_tokens,
            temperature=self.config.temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
        ) as stream:
            for text in stream.text_stream:
                yield text

    def _stream_openai(self, system_prompt: str, user_message: str) -> Generator[str, None, None]:
        client = self._get_openai_client()
        with client.responses.stream(
            instructions=system_prompt,
            input=user_message,
            **self._openai_responses_base_kwargs(),
            **self._openai_text_kwargs(),
        ) as stream:
            for event in stream:
                if getattr(event, "type", "") == "response.output_text.delta":
                    delta = getattr(event, "delta", "")
                    if isinstance(delta, str) and delta:
                        yield delta
