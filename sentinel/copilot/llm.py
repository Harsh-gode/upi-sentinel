"""LLM access via LangChain. Groq by default (fast, free tier).

    export GROQ_API_KEY=gsk_...
    export GROQ_MODEL=openai/gpt-oss-120b      # optional; any Groq chat model with tool calling

Without a key the copilot still works: case reports fall back to a deterministic
template built from the same facts and playbook passages.
"""

from __future__ import annotations

import os

DEFAULT_MODEL = "openai/gpt-oss-120b"


def llm_config() -> dict:
    return {"provider": "groq", "model": os.getenv("GROQ_MODEL", DEFAULT_MODEL),
            "configured": bool(os.getenv("GROQ_API_KEY"))}


def get_chat_model(temperature: float = 0.1):
    """A LangChain chat model, or None when no API key is configured."""
    if not os.getenv("GROQ_API_KEY"):
        return None
    from langchain_groq import ChatGroq

    return ChatGroq(model=os.getenv("GROQ_MODEL", DEFAULT_MODEL), temperature=temperature,
                    max_retries=2, timeout=60)
