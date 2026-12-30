import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

# Automatically locate and load .env from the project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
load_dotenv()  # Fallback to current working directory .env if present


@dataclass
class ModelCandidate:
    id: str
    name: str
    context_length: int
    prompt_price: float
    completion_price: float
    supports_tools: bool = False          # NEW: tool-calling support flag
    supported_parameters: List[str] = field(default_factory=list)  # NEW


class FreeRouter:
    """
    Dynamically fetches free models from OpenRouter, ranks them by context length,
    and executes chat completions with automatic fallback if a model fails or rate-limits.
    """

    MODELS_URL = "https://openrouter.ai/api/v1/models"
    CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_ttl: int = 600,
        preferred_keywords: Optional[List[str]] = None,
    ):
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY", "").strip()
        self.cache_ttl = cache_ttl
        self.preferred_keywords = preferred_keywords or [
            "llama",
            "deepseek",
            "qwen",
            "gemini",
            "mistral",
        ]
        self._catalog: List[ModelCandidate] = []
        self._last_refresh: float = 0.0

    def _headers(self) -> Dict[str, str]:
        headers = {
            "User-Agent": "NobiResearcher/1.0",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com",
            "X-Title": "Nobi Researcher",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _refresh(self) -> None:
        req = urllib.request.Request(self.MODELS_URL, headers=self._headers(), method="GET")

        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                status = resp.status
                raw_body = resp.read().decode("utf-8", errors="replace").strip()
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"OpenRouter HTTP {e.code}: {err_body or e.reason}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Network error reaching OpenRouter: {e.reason}") from e

        if not raw_body:
            raise RuntimeError(f"Empty response body from OpenRouter (HTTP {status})")

        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError as e:
            preview = raw_body[:200].replace("\n", " ")
            raise RuntimeError(f"Invalid JSON from OpenRouter (HTTP {status}): {preview}") from e

        models_data = payload.get("data", [])
        free_models: List[ModelCandidate] = []

        for m in models_data:
            model_id = m.get("id", "")
            pricing = m.get("pricing") or {}
            try:
                p_price = float(pricing.get("prompt", -1))
                c_price = float(pricing.get("completion", -1))
            except (TypeError, ValueError):
                continue

            if model_id.endswith(":free") or (p_price == 0.0 and c_price == 0.0):
                # NEW: tool-calling support detect karein
                supported_params = m.get("supported_parameters") or []
                supports_tools = "tools" in supported_params

                free_models.append(
                    ModelCandidate(
                        id=model_id,
                        name=m.get("name", model_id),
                        context_length=int(m.get("context_length") or 0),
                        prompt_price=p_price,
                        completion_price=c_price,
                        supports_tools=supports_tools,
                        supported_parameters=supported_params,
                    )
                )

        if not free_models:
            raise RuntimeError("OpenRouter returned 0 free models.")

        self._catalog = free_models
        self._last_refresh = time.time()

    def _score_model(self, model: ModelCandidate) -> tuple:
        id_lower = model.id.lower()
        keyword_rank = len(self.preferred_keywords)
        for idx, kw in enumerate(self.preferred_keywords):
            if kw.lower() in id_lower:
                keyword_rank = idx
                break
        return (keyword_rank, -model.context_length)

    def get_candidates(self, min_context: int = 8000, force_refresh: bool = False) -> List[ModelCandidate]:
        is_stale = (time.time() - self._last_refresh) > self.cache_ttl
        if force_refresh or not self._catalog or is_stale:
            try:
                self._refresh()
            except Exception as e:
                print(f"[FreeRouter] Catalog refresh failed: {e}")
                if not self._catalog:
                    raise RuntimeError("OpenRouter model catalog unavailable.") from e

        filtered = [m for m in self._catalog if m.context_length >= min_context]
        if not filtered:
            filtered = self._catalog

        return sorted(filtered, key=self._score_model)

    # ==========================================================
    # NEW: Tool-calling capable models ke helper methods
    # ==========================================================

    def get_tool_capable_candidates(self, min_context: int = 8000) -> List[ModelCandidate]:
        """Sirf woh models jinme 'tools' supported_parameters me ho."""
        candidates = self.get_candidates(min_context=min_context)
        tool_models = [m for m in candidates if m.supports_tools]
        if tool_models:
            return tool_models
        # Fallback: agar API ne tool info nahi di to sab wapas karein
        print("[FreeRouter] Tool-capable filter empty — falling back to all models.")
        return candidates

    def get_model_ids(self, min_context: int = 0, tools_only: bool = False) -> List[str]:
        """Streamlit UI ke liye clean model ID list."""
        if tools_only:
            candidates = self.get_tool_capable_candidates(min_context=min_context)
        else:
            candidates = self.get_candidates(min_context=min_context)
        return [m.id for m in candidates]

    def get_best_tool_model(self, min_context: int = 8000) -> Optional[str]:
        """Suggested (best-ranked) tool-capable model ki ID, ya None."""
        tool_models = self.get_tool_capable_candidates(min_context=min_context)
        return tool_models[0].id if tool_models else None

    def print_all_models(self, min_context: int = 0) -> None:
        candidates = self.get_candidates(min_context=min_context)
        print(f"\n[FreeRouter] Found {len(candidates)} free models:\n")
        for idx, m in enumerate(candidates, 1):
            tool_badge = "🛠️" if m.supports_tools else "  "
            print(f"{idx:2d}. {tool_badge} {m.id:<45} | Context: {m.context_length:,}")

    def ask(
        self,
        prompt: str,
        system_prompt: str = "You are Nobi Researcher, a precise research assistant.",
        min_context: int = 8000,
        max_retries: int = 5,
        temperature: float = 0.3,
    ) -> Dict[str, Any]:
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY missing! Check your .env file.")

        candidates = self.get_candidates(min_context=min_context)[:max_retries]
        last_error: Optional[Exception] = None

        for model in candidates:
            body = json.dumps(
                {
                    "model": model.id,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": temperature,
                }
            ).encode("utf-8")

            req = urllib.request.Request(self.CHAT_URL, data=body, headers=self._headers(), method="POST")

            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = resp.read().decode("utf-8", errors="replace").strip()
                    if not raw:
                        raise RuntimeError("Empty completion response")
                    data = json.loads(raw)
                    content = data["choices"][0]["message"]["content"]
                    return {
                        "model": model.id,
                        "content": content,
                        "usage": data.get("usage", {}),
                    }
            except urllib.error.HTTPError as e:
                err_msg = e.read().decode("utf-8", errors="replace")[:150]
                print(f"[FreeRouter] {model.id} failed (HTTP {e.code}): {err_msg} -> Switching...")
                last_error = e
            except Exception as e:
                print(f"[FreeRouter] {model.id} failed ({e}) -> Switching...")
                last_error = e

        raise RuntimeError(f"All {len(candidates)} candidate models failed.") from last_error


if __name__ == "__main__":
    free_router = FreeRouter()
    free_router.print_all_models()

    print("\n[FreeRouter] Best tool-capable model:")
    best = free_router.get_best_tool_model()
    print(f"  -> {best}")

    # Quick live test:
    if free_router.api_key:
        print("\n[FreeRouter] Testing live query...")
        reply = free_router.ask("Reply in one short sentence: Are you working?")
        print(f"Model used: {reply['model']}")
        print(f"Response:   {reply['content']}")