"""定位 SDK 鉴权失败原因：逐步加减 options，观察哪些配置触发 Authentication required。"""
import asyncio
import sys
import time
from contextlib import aclosing
from pathlib import Path

from codebuddy_agent_sdk import AssistantMessage, CodeBuddyAgentOptions, TextBlock, query

ROOT = Path(__file__).resolve().parent.parent
MODEL = "deepseek-v4.1-flash"

VARIANTS = {
    "minimal": dict(),
    "no_settings": dict(setting_sources=[]),
    "with_mode": dict(setting_sources=[], permission_mode="dontAsk"),
    "with_tools": dict(setting_sources=[], permission_mode="dontAsk", tools=[], allowed_tools=[], mcp_servers={}),
}


async def run(name: str, extra: dict) -> bool:
    def err(line: str) -> None:
        line = line.strip()
        if line and ("auth" in line.lower() or "error" in line.lower() or "login" in line.lower()):
            print(f"    [stderr] {line[:200]}")

    options = CodeBuddyAgentOptions(
        model=MODEL,
        cwd=str(ROOT),
        persist_session=False,
        max_turns=1,
        request_timeout_ms=60_000,
        stderr=err,
        **extra,
    )
    text = ""
    start = time.monotonic()
    try:
        async with aclosing(query(prompt="只回复：ok", options=options)) as stream:
            async for item in stream:
                if isinstance(item, AssistantMessage):
                    text = "".join(b.text for b in item.content if isinstance(b, TextBlock)) or text
        print(f"[{name}] OK -> {text.strip()[:40]!r} ({time.monotonic()-start:.1f}s)")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[{name}] FAIL -> {type(exc).__name__}: {str(exc)[:160]}")
        return False


async def main() -> int:
    for name, extra in VARIANTS.items():
        await run(name, extra)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
