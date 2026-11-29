"""Model adapters for the Vistara AI Analyst.

The copilot loop only depends on the tiny interface below, so the orchestration
(tool calling, grounding, confirmation-gated staging) can be exercised end-to-end
in tests with a scripted model, and Gemini can be swapped for another provider.
"""
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class ToolCall:
    name: str
    args: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelTurn:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)


class LLMError(Exception):
    """kind: not_configured | rate_limited | auth | unavailable | bad_response"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class ModelAdapter:
    name = "abstract"

    def start(self, system: str, tools: List[Callable], history: List[Tuple[str, str]], user_text: str) -> Any:
        raise NotImplementedError

    def generate(self, conv: Any) -> ModelTurn:
        raise NotImplementedError

    def add_tool_results(self, conv: Any, results: List[Tuple[str, Dict[str, Any]]]) -> None:
        raise NotImplementedError


class GeminiAdapter(ModelAdapter):
    name = "gemini"

    def __init__(self, api_key: str, model: str, max_retries: int = 1, retry_wait_s: float = 6.0):
        from google import genai
        from google.genai import types

        self._types = types
        self._model = model
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta", timeout=60_000))
        self._max_retries = max_retries
        self._wait = retry_wait_s

    def start(self, system, tools, history, user_text):
        t = self._types
        contents = [
            t.Content(role="user" if role == "user" else "model", parts=[t.Part.from_text(text=text)])
            for role, text in history
            if text
        ]
        contents.append(t.Content(role="user", parts=[t.Part.from_text(text=user_text)]))
        config = t.GenerateContentConfig(
            system_instruction=system,
            tools=tools,
            temperature=0.1,
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
        )
        return {"contents": contents, "config": config}

    def generate(self, conv) -> ModelTurn:
        from google.genai import errors as genai_errors

        for attempt in range(self._max_retries + 1):
            try:
                resp = self._client.models.generate_content(model=self._model, contents=conv["contents"], config=conv["config"])
                break
            except genai_errors.APIError as err:
                code = getattr(err, "code", None)
                if code == 429 and attempt < self._max_retries:
                    time.sleep(self._wait)
                    continue
                if code == 429:
                    raise LLMError("rate_limited", "The Gemini API rate limit was reached. Wait ~30 seconds and ask again.") from err
                if code in (401, 403):
                    raise LLMError("auth", "Gemini rejected the API key (401/403). Check GEMINI_API_KEY and model access.") from err
                raise LLMError("unavailable", f"Gemini API error {code}: {getattr(err, 'message', '') or err}") from err
            except Exception as err:  # network failures, timeouts
                raise LLMError("unavailable", f"Could not reach the Gemini API ({type(err).__name__}).") from err
        return self.parse_response(resp, conv)

    def parse_response(self, resp, conv=None) -> ModelTurn:
        cand = resp.candidates[0] if getattr(resp, "candidates", None) else None
        if not cand or not cand.content:
            raise LLMError("bad_response", "Gemini returned an empty response.")
        if conv is not None:
            conv["contents"].append(cand.content)
        parts = cand.content.parts or []
        calls = [ToolCall(p.function_call.name, dict(p.function_call.args or {})) for p in parts if getattr(p, "function_call", None)]
        text = "\n".join(p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)).strip()
        return ModelTurn(text=text, tool_calls=calls)

    def add_tool_results(self, conv, results):
        t = self._types
        conv["contents"].append(t.Content(role="user", parts=[
            t.Part.from_function_response(name=name, response={"result": res}) for name, res in results
        ]))


class ScriptedAdapter(ModelAdapter):
    """Deterministic stand-in used by tests and demos: `script(user_text, tool_results, step, history)`
    returns a ModelTurn. It sees real tool results, so assertions exercise real data."""

    name = "scripted"

    def __init__(self, script: Callable[..., ModelTurn]):
        self.script = script
        self.calls: List[Dict[str, Any]] = []

    def start(self, system, tools, history, user_text):
        return {"user_text": user_text, "history": history, "results": [], "step": 0, "tools": [f.__name__ for f in tools]}

    def generate(self, conv) -> ModelTurn:
        turn = self.script(conv["user_text"], conv["results"], conv["step"], conv["history"])
        conv["step"] += 1
        self.calls.append({"step": conv["step"], "tool_calls": [c.name for c in turn.tool_calls]})
        return turn

    def add_tool_results(self, conv, results):
        conv["results"].extend(results)


def default_adapter() -> Optional[ModelAdapter]:
    from app.config import get_settings

    s = get_settings()
    if not s.ai_configured:
        return None
    return GeminiAdapter(api_key=s.gemini_api_key, model=s.gemini_model)
