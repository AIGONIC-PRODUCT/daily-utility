import asyncio
import json
import time
from typing import Any, Sequence
from uuid import uuid4

from google import genai
from google.genai import types
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from config.logging_setup import get_logger, set_request_stage
from config.settings import settings

logger = get_logger("llm.live")


def is_live_model(model_name: str) -> bool:
    """Return True when the configured Gemini model uses the Live bidiGenerateContent WebSocket API."""
    normalized = model_name.strip().lower()
    return "-live" in normalized or normalized.endswith("live") or "native-audio" in normalized


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content) if content is not None else ""


def _tool_response_dict(content: Any) -> dict[str, Any]:
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed
            return {"result": parsed}
        except ValueError:
            return {"result": content}
    return {"result": content}


def _to_function_declaration(tool: Any) -> types.FunctionDeclaration:
    name = getattr(tool, "name", "")
    description = getattr(tool, "description", "") or ""
    args_schema = getattr(tool, "args_schema", None)
    if args_schema is not None and hasattr(args_schema, "model_json_schema"):
        schema = args_schema.model_json_schema()
    elif isinstance(args_schema, dict):
        schema = args_schema
    else:
        schema = {"type": "object", "properties": {}}
    return types.FunctionDeclaration(
        name=name,
        description=description,
        parameters_json_schema=schema,
    )


def _convert_messages(
    messages: Sequence[AnyMessage],
) -> tuple[str | None, list[types.Content]]:
    system_parts: list[str] = []
    turns: list[types.Content] = []
    idx = 0
    total = len(messages)

    while idx < total:
        msg = messages[idx]
        if isinstance(msg, SystemMessage):
            txt = _extract_text(msg.content).strip()
            if txt:
                system_parts.append(txt)
            idx += 1
            continue

        if isinstance(msg, HumanMessage):
            txt = _extract_text(msg.content).strip()
            if txt:
                turns.append(types.Content(role="user", parts=[types.Part(text=txt)]))
            idx += 1
            continue

        if isinstance(msg, AIMessage):
            parts: list[types.Part] = []
            txt = _extract_text(msg.content).strip()
            if txt:
                parts.append(types.Part(text=txt))
            for tc in getattr(msg, "tool_calls", None) or []:
                parts.append(
                    types.Part(
                        function_call=types.FunctionCall(
                            id=str(tc.get("id") or uuid4()),
                            name=str(tc.get("name") or ""),
                            args=dict(tc.get("args") or {}),
                        )
                    )
                )
            if parts:
                turns.append(types.Content(role="model", parts=parts))
            idx += 1
            continue

        if isinstance(msg, ToolMessage):
            # Group consecutive ToolMessages from parallel tool execution into one user turn.
            fn_parts: list[types.Part] = []
            while idx < total and isinstance(messages[idx], ToolMessage):
                tm = messages[idx]
                fn_parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=str(tm.tool_call_id or ""),
                            name=str(getattr(tm, "name", "") or "tool"),
                            response=_tool_response_dict(tm.content),
                        )
                    )
                )
                idx += 1
            if fn_parts:
                turns.append(types.Content(role="user", parts=fn_parts))
            continue

        idx += 1

    system_instruction = "\n\n".join(system_parts) if system_parts else None
    return system_instruction, turns


class GeminiLiveChatModel:
    """LangChain-compatible async chat model using Gemini Live API (bidiGenerateContent WebSocket)."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        temperature: float = 0.2,
        timeout: float = 22.0,
        max_output_tokens: int | None = None,
        api_version: str = "v1alpha",
        tools: Sequence[Any] = (),
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.timeout = timeout
        self.max_output_tokens = max_output_tokens
        self.api_version = api_version
        self._tools = list(tools)

    def bind_tools(self, tools: Sequence[Any]) -> "GeminiLiveChatModel":
        return GeminiLiveChatModel(
            model=self.model,
            api_key=self.api_key,
            temperature=self.temperature,
            timeout=self.timeout,
            max_output_tokens=self.max_output_tokens,
            api_version=self.api_version,
            tools=list(tools),
        )

    def _build_live_config(self, system_instruction: str | None) -> types.LiveConnectConfig:
        fdecls = [_to_function_declaration(t) for t in self._tools]
        # Audio-modality responses consume output tokens for audio frames (~25-50 tok/s);
        # avoid choking live turns with small text-sized caps (e.g. 160 or 380).
        live_max_tokens = max(self.max_output_tokens, 2048) if self.max_output_tokens is not None else None
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            output_audio_transcription=types.AudioTranscriptionConfig(),
            temperature=self.temperature,
            max_output_tokens=live_max_tokens,
            system_instruction=(
                types.Content(parts=[types.Part(text=system_instruction)])
                if system_instruction
                else None
            ),
            tools=[types.Tool(function_declarations=fdecls)] if fdecls else None,
        )

    async def _run_live_turn(self, messages: Sequence[AnyMessage]) -> AIMessage:
        system_instruction, turns = _convert_messages(messages)
        if not turns:
            return AIMessage(content="How can I help you today?")

        client = genai.Client(
            api_key=self.api_key,
            http_options={"api_version": self.api_version},
        )
        cfg = self._build_live_config(system_instruction)

        started = time.perf_counter()
        set_request_stage("llm.live_ws.connect")
        logger.debug(
            "Connecting Gemini Live WebSocket model=%s turns=%d tools=%d timeout=%.1fs",
            self.model,
            len(turns),
            len(self._tools),
            self.timeout,
        )

        async with client.aio.live.connect(model=self.model, config=cfg) as session:
            set_request_stage("llm.live_ws.send")
            await session.send_client_content(turns=turns, turn_complete=True)

            set_request_stage("llm.live_ws.receive")
            text_chunks: list[str] = []
            transcript_chunks: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            raw_usage: dict[str, int] = {}

            async for msg in session.receive():
                um = getattr(msg, "usage_metadata", None)
                if um is not None:
                    raw_usage = {
                        "prompt_token_count": int(getattr(um, "prompt_token_count", 0) or 0),
                        "cached_content_token_count": int(getattr(um, "cached_content_token_count", 0) or 0),
                        "response_token_count": int(getattr(um, "response_token_count", 0) or 0),
                        "total_token_count": int(getattr(um, "total_token_count", 0) or 0),
                    }

                if msg.tool_call and msg.tool_call.function_calls:
                    for fc in msg.tool_call.function_calls:
                        tool_calls.append(
                            {
                                "id": str(fc.id or f"call-{uuid4().hex[:8]}"),
                                "name": str(fc.name or ""),
                                "args": dict(fc.args or {}),
                            }
                        )
                    break

                sc = msg.server_content
                if sc:
                    if sc.model_turn and sc.model_turn.parts:
                        for part in sc.model_turn.parts:
                            if getattr(part, "thought", False):
                                continue
                            if getattr(part, "text", None):
                                text_chunks.append(part.text)
                    if sc.output_transcription and sc.output_transcription.text:
                        transcript_chunks.append(sc.output_transcription.text)
                    if sc.turn_complete:
                        break

                if msg.go_away is not None:
                    logger.warning("Gemini Live WebSocket received go_away: %s", msg.go_away)
                    break

        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        final_text = "".join(transcript_chunks).strip() or "".join(text_chunks).strip()
        logger.debug(
            "Gemini Live WebSocket turn complete elapsed_ms=%.2f tool_calls=%s text_len=%d usage=%s",
            elapsed_ms,
            [tc["name"] for tc in tool_calls],
            len(final_text),
            raw_usage or "estimated",
        )

        lc_usage = (
            {
                "input_tokens": raw_usage.get("prompt_token_count", 0),
                "output_tokens": raw_usage.get("response_token_count", 0),
                "total_tokens": raw_usage.get("total_token_count", 0),
                "input_token_details": {"cache_read": raw_usage.get("cached_content_token_count", 0)},
            }
            if raw_usage
            else None
        )
        msg_kwargs: dict[str, Any] = {}
        if raw_usage:
            msg_kwargs["usage_metadata"] = lc_usage
            msg_kwargs["response_metadata"] = {"usage_metadata": raw_usage}

        if tool_calls:
            return AIMessage(content=final_text, tool_calls=tool_calls, **msg_kwargs)
        if not final_text:
            raise RuntimeError("Gemini Live WebSocket returned an empty response")
        return AIMessage(content=final_text, **msg_kwargs)

    async def ainvoke(self, messages: Sequence[AnyMessage]) -> AIMessage:
        try:
            return await asyncio.wait_for(self._run_live_turn(messages), timeout=self.timeout)
        except TimeoutError as exc:
            set_request_stage("llm.live_ws.timeout")
            logger.error("Gemini Live WebSocket TIMED OUT after %.1fs model=%s", self.timeout, self.model)
            raise TimeoutError(f"Gemini Live WebSocket timed out after {self.timeout:.1f}s") from exc
        except Exception as exc:
            set_request_stage("llm.live_ws.error")
            logger.warning("Gemini Live WebSocket error model=%s error=%s: %s", self.model, type(exc).__name__, exc)
            raise


def get_gemini_llm(
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_output_tokens: int | None = None,
    **kwargs: Any,
) -> ChatGoogleGenerativeAI | GeminiLiveChatModel:
    """Return a configured Gemini Live WebSocket or ChatGoogleGenerativeAI instance."""
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured in bow/.env")

    resolved_model = model or settings.gemini_model
    timeout = float(kwargs.pop("timeout", settings.llm_timeout_seconds))
    resolved_max_tokens = (
        int(max_output_tokens)
        if max_output_tokens is not None
        else settings.llm_max_output_tokens
    )

    if is_live_model(resolved_model):
        return GeminiLiveChatModel(
            model=resolved_model,
            api_key=settings.gemini_api_key,
            temperature=temperature,
            timeout=timeout,
            max_output_tokens=resolved_max_tokens,
            api_version=str(kwargs.pop("api_version", "v1alpha")),
        )

    return ChatGoogleGenerativeAI(
        model=resolved_model,
        google_api_key=settings.gemini_api_key,
        temperature=temperature,
        timeout=timeout,
        max_output_tokens=resolved_max_tokens,
        max_retries=kwargs.pop("max_retries", 1),
        **kwargs,
    )
