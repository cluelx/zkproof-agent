"""验证 SDK 原生会话能力：persist_session + --resume 是否真的继承上下文。

两轮、无工具、极短回答，用于确认 P0-4 可以走 SDK 原生会话，而不是把历史拼进 prompt。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from codebuddy_agent_sdk import CodeBuddyAgentOptions, ResultMessage, StreamEvent, query  # noqa: E402

from src.config import MODEL, ROOT  # noqa: E402


async def turn(prompt: str, resume: str | None) -> tuple[str, str | None, dict]:
    opts = CodeBuddyAgentOptions(
        model=MODEL,
        cwd=str(ROOT),
        tools=[],
        allowed_tools=[],
        setting_sources=[],
        permission_mode="dontAsk",
        persist_session=True,
        include_partial_messages=True,
        max_turns=1,
        system_prompt="你是测试助手。回答尽量短。",
        resume=resume,
    )
    text, session_id, usage = "", None, {}
    async for item in query(prompt=prompt, options=opts):
        if isinstance(item, StreamEvent):
            session_id = session_id or item.session_id
            delta = item.event.get("delta", {})
            if delta.get("type") == "text_delta":
                text += delta.get("text", "")
        elif isinstance(item, ResultMessage):
            session_id = item.session_id
            usage = {"turns": item.num_turns, "in": (item.usage.input_tokens if item.usage else None)}
            if item.result and not text:
                text = item.result
    return text.strip(), session_id, usage


async def main() -> int:
    t1, sid1, u1 = await turn("请记住这个数字：7319。只回复「已记下」。", None)
    print(f"turn1: {t1!r} session={sid1} usage={u1}")
    t2, sid2, u2 = await turn("我刚让你记住的数字是多少？只回复数字。", sid1)
    print(f"turn2: {t2!r} session={sid2} usage={u2}")
    ok = "7319" in t2
    print(f"\n上下文继承 = {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
