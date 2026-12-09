"""
ai_helper.py
------------
One place for every AI call, so the rest of the app never touches the API
directly. Every feature works without a key: ask_ai() returns None and the
caller falls back to its built-in logic.
"""

import os

AI_MODEL = os.getenv("AI_MODEL", "claude-haiku-5-5")
FREE_LABEL = "a free open-source AI model via Groq"
_last = {"model": AI_MODEL}


def model_label() -> str:
    """Who wrote the last AI answer, for captions like 'Written by AI (...)'."""
    return _last["model"]


def _ask_free(prompt: str, max_tokens: int, system: str | None) -> tuple[str | None, str | None]:
    """The free open-source models on Groq (the site's default AI)."""
    try:
        from market_chat import _secret, ask_groq
        key = _secret("GROQ_API_KEY")
        if not key:
            return None, None
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        text, _ = ask_groq(msgs, key, max(900, max_tokens))
        if text:
            _last["model"] = FREE_LABEL
            return text.strip(), None
    except Exception:
        pass
    return None, None


def ask_ai(prompt: str, api_key: str | None, max_tokens: int = 800,
           system: str | None = None, free: bool = True) -> tuple[str | None, str | None]:
    """Return (answer, error). With no Claude key it uses the free models on Groq (unless free=False).
    answer is None when no AI is available; callers then fall back to built-in logic."""
    if not api_key:
        return _ask_free(prompt, max_tokens, system) if free else (None, None)
    _last["model"] = AI_MODEL
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        kwargs = {"model": AI_MODEL, "max_tokens": max_tokens,
                  "messages": [{"role": "user", "content": prompt}]}
        if system:
            kwargs["system"] = system
        msg = client.messages.create(**kwargs)
        return msg.content[0].text.strip(), None
    except Exception as e:  # keep the app working whatever happens
        return None, str(e)


def table_for_prompt(df, max_rows: int = 300, max_chars: int = 25000) -> str:
    """The data as CSV, trimmed so it fits comfortably in a prompt."""
    text = df.head(max_rows).to_csv(index=False)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…(trimmed)"
    note = f"\n(Showing {min(len(df), max_rows)} of {len(df)} rows.)" if len(df) > max_rows else ""
    return text + note


def current_api_key() -> str | None:
    """The key set by the app owner (secrets or environment) or typed in the sidebar."""
    try:
        import streamlit as st

        try:
            if "ANTHROPIC_API_KEY" in st.secrets:
                return st.secrets["ANTHROPIC_API_KEY"]
        except Exception:  # no secrets file
            pass
        return os.getenv("ANTHROPIC_API_KEY") or st.session_state.get("user_api_key") or None
    except Exception:
        return os.getenv("ANTHROPIC_API_KEY")
