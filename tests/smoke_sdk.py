"""最小 SDK 连通性探针：1 轮、无工具、不开启会话持久化。"""
import asyncio
import sys
import time
from contextlib import aclosing
from pathlib import Path

from codebuddy_agent_sdk import (
    AssistantMessage,
    CodeBuddyAgentOptions,
    ResultMessage,
    TextBlock,
    query,
)

MODEL = "deepseek-v4.1-flash"
ROOT = Path(__file__).resolve().parent.parent


async def main() -> int:
    options = CodeBuddyAgentOptions(
        model=MODEL,
        cwd=str(ROOT),
        tools=[],
        allowed_tools=[],
        mcp_servers={},
        setting_sources=[],
        permission_mode="dontAsk",
        persist_session=False,
        max_turns=1,
        request_timeout_ms=90_000,
        system_prompt="你是连通性探针。只回复一行 JSON，不要调用任何工具。",
    )
    start = time.monotonic()
    text = ""
    usage = None
    async with aclosing(query(prompt='请原样回复：{"probe":"ok","model_is":"<你实际使用的模型标识>"}', options=options)) as stream:
        async for item in stream:
            if isinstance(item, AssistantMessage):
                text = "".join(b.text for b in item.content if isinstance(b, TextBlock)) or text
                print(f"[assistant] model={item.model!r}")
            elif isinstance(item, ResultMessage):
                usage = getattr(item, "usage", None)
                print(f"[result] subtype={item.subtype} is_error={item.is_error} cost={getattr(item,'total_cost_usd',None)}")
    elapsed = time.monotonic() - start
    print(f"[reply] {text.strip()[:400]}")
    print(f"[usage] {usage}")
    print(f"[elapsed_s] {elapsed:.2f}")
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
