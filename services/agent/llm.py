"""The only place that calls the chat model: Ollama's /api/chat, streamed token by token.

available()    is the model installed and Ollama up? (cached 20 s; without it the agent answers by rules)
chat_stream()  yields ("token", text) while generating, then ("done", {message, prompt_tokens, completion_tokens})
USAGE          totals for the monitoring panel

Embeddings (for RAG) are a different model and call: services/rag/store.py:embed().
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator

import httpx

from services.common import config

USAGE = {"calls": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_ms": 0}
_lock = threading.Lock()
_cache = [0.0, False]


def available() -> bool:
    if not config.OLLAMA_URL:
        return False
    if time.time() - _cache[0] < 20:
        return _cache[1]
    try:
        names = {m["name"] for m in httpx.get(f"{config.OLLAMA_URL}/api/tags", timeout=3).json().get("models", [])}
        ok = config.CHAT_MODEL in names or f"{config.CHAT_MODEL}:latest" in names
    except Exception:
        ok = False
    _cache[:] = [time.time(), ok]
    return ok


def chat_stream(messages: list[dict], tools: list[dict] | None = None) -> Iterator[tuple[str, object]]:
    """Yield ("token", str) while generating, then ("done", {message, prompt_tokens, completion_tokens, ms})."""
    payload = {"model": config.CHAT_MODEL, "messages": messages, "stream": True, "keep_alive": "30m",
               "options": {"temperature": 0.1, "num_ctx": 6144, "num_predict": 450,
                           "num_thread": config.OLLAMA_THREADS}}
    if tools:
        payload["tools"] = tools
    started = time.perf_counter()
    content, tool_calls, final = "", [], {}
    try:
        with httpx.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=payload, timeout=config.LLM_TIMEOUT) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                msg = chunk.get("message") or {}
                if msg.get("content"):
                    content += msg["content"]
                    yield "token", msg["content"]
                tool_calls += msg.get("tool_calls") or []
                if chunk.get("done"):
                    final = chunk
    except Exception:
        with _lock:
            USAGE["calls"] += 1
            USAGE["errors"] += 1
        raise
    ms = int((time.perf_counter() - started) * 1000)
    usage = {"prompt_tokens": final.get("prompt_eval_count", 0) or 0,
             "completion_tokens": final.get("eval_count", 0) or 0, "ms": ms}
    with _lock:
        USAGE["calls"] += 1
        USAGE["prompt_tokens"] += usage["prompt_tokens"]
        USAGE["completion_tokens"] += usage["completion_tokens"]
        USAGE["total_ms"] += ms
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    yield "done", {"message": message, **usage}
