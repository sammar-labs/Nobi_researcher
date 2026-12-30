import os
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from nobi_researcher.openrouter_engine import FreeRouter
from nobi_researcher.search_agent import collect_maximum_data

# Ek shared router instance — sab calls me cache reuse hoga
_ROUTER: FreeRouter | None = None


def _get_router() -> FreeRouter:
    global _ROUTER
    if _ROUTER is None:
        _ROUTER = FreeRouter()
    return _ROUTER


SYSTEM_PROMPT = (
    "You are NOBI_RESEARCHER, an expert Data Cleaning & Research Agent. "
    "Whenever the user asks about a topic, ALWAYS call the `collect_maximum_data` tool first to gather raw scraped data.\n"
    "After receiving the raw data, clean and structure it carefully:\n"
    "1. Remove duplicate facts, cookie warnings, ads, and broken sentences.\n"
    "2. Organize the verified facts into clear Markdown headings and concise bullet points.\n"
    "3. Keep the explanation accurate, detailed, and easy to read.\n"
    "4. At the bottom, include a 'Sources' section listing the exact URLs used."
)


def _build_candidate_queue(selected_model: str, max_fallbacks: int = 4) -> list[str]:
    """
    Try karne wale models ki queue banata hai:
    1. User ka selected model (agar tool-capable hai to priority)
    2. Baqi tool-capable models (best-ranked pehle)
    """
    router = _get_router()
    try:
        tool_models = router.get_model_ids(min_context=8000, tools_only=True)
    except Exception as e:
        print(f"[Analyzer] Tool-capable list fetch failed: {e}")
        tool_models = []

    # Queue: selected model pehle, phir baqi tool-capable models
    queue = []
    if selected_model in tool_models:
        queue.append(selected_model)
    else:
        # Selected model tool-capable nahi — phir bhi ek dafa try karein
        queue.append(selected_model)

    for m in tool_models:
        if m not in queue:
            queue.append(m)

    return queue[: 1 + max_fallbacks]  # selected + max fallbacks


def _try_agent(topic: str, model_name: str) -> str:
    """Ek specific model se agent run karta hai. Exception raise karega agar fail ho."""
    llm = ChatOpenAI(
        model=model_name,
        api_key=os.getenv("OPENROUTER_API_KEY"),
        base_url="https://openrouter.ai/api/v1",
        temperature=0.2,
        default_headers={
            "HTTP-Referer": "https://github.com",
            "X-Title": "Nobi Researcher",
        },
    )

    agent = create_agent(
        model=llm,
        tools=[collect_maximum_data],
        system_prompt=SYSTEM_PROMPT,
    )

    response = agent.invoke({"messages": [{"role": "user", "content": topic}]})
    content = response["messages"][-1].content

    # Kabhi kabhi model error message string return karta hai — check karein
    lowered = content.lower()
    if (
        "429" in lowered
        or "rate limit" in lowered
        or "provider returned error" in lowered
        or not content.strip()
    ):
        raise RuntimeError(f"Model '{model_name}' ne invalid/empty response diya.")

    return content


def run_research_agent(topic: str, model_name: str) -> str:
    """
    Selected OpenRouter model se agent run karta hai.
    Fail hone par (429 / rate limit / tool error) AUTOMATICALLY
    agla tool-capable model try karta hai.
    """
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        return "❌ Error: `OPENROUTER_API_KEY` environment variable set nahi hai."

    queue = _build_candidate_queue(model_name)
    errors = []

    for candidate in queue:
        try:
            print(f"\n[Analyzer] Trying model: {candidate}")
            report = _try_agent(topic, candidate)

            if candidate == model_name:
                return report
            # Fallback model se report aya — user ko bata dein
            return (
                f"> ⚠️ *Note: `{model_name}` fail ho gaya (rate limit/tool error). "
                f"Report automatically `{candidate}` se generate ki gayi.*\n\n"
                f"{report}"
            )

        except Exception as e:
            err_short = str(e)[:150]
            print(f"[Analyzer] {candidate} FAILED -> {err_short} | Trying next...")
            errors.append(f"- `{candidate}`: {err_short}")
            continue

    # Sab models fail ho gaye
    return (
        f"❌ Sab tool-capable models fail ho gaye.\n\n"
        f"**Tried models:**\n" + "\n".join(errors) +
        "\n\n*Tip: Yeh usually free-tier rate limit (429) ki wajah se hota hai. "
        "Thodi der baad try karein, ya OpenRouter par paid key use karein.*"
    )