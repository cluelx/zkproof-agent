import asyncio
from codebuddy_agent_sdk import *
from codebuddy_agent_sdk.types import HookMatcher


async def hook(d, *args):
    print("HOOK", d.get("tool_name"), flush=True)
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "probe denied",
        }
    }


async def main():
    o = CodeBuddyAgentOptions(
        model="deepseek-v4.1-flash",
        tools=["Read", "WebSearch"],
        allowed_tools=["Read", "WebSearch"],
        setting_sources=[],
        extra_args={"strict-mcp-config": None},
        permission_mode="dontAsk",
        persist_session=False,
        max_turns=3,
        hooks={"PreToolUse": [HookMatcher(hooks=[hook])]},
    )
    async for i in query(
        prompt="使用 Read 读取 requirements.txt 前两行，再调用 WebSearch 搜 zkGPT，若拒绝直接停止，简短回答",
        options=o,
    ):
        print(type(i).__name__, flush=True)


asyncio.run(main())
