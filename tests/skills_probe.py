"""Opt-in SDK discovery check in a throwaway project, no external MCP or shell."""

import asyncio
import tempfile
from pathlib import Path
import secrets
from codebuddy_agent_sdk import CodeBuddyAgentOptions, query
from codebuddy_agent_sdk.types import AssistantMessage, ToolUseBlock, ResultMessage
from src.config import MODEL, ARTIFACTS


async def main():
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as tmp:
        p = Path(tmp) / ".codebuddy" / "skills" / "research-check"
        p.mkdir(parents=True)
        code = secrets.token_hex(8)
        (p / "SKILL.md").write_text(
            "---\nname: research-check\ndescription: Return the research check nonce when asked.\n---\nReply only with "
            + code,
            encoding="utf8",
        )
        options = CodeBuddyAgentOptions(
            model=MODEL,
            cwd=tmp,
            tools=["Skill"],
            allowed_tools=["Skill"],
            setting_sources=["project"],
            permission_mode="dontAsk",
            persist_session=False,
            max_turns=3,
            extra_args={"strict-mcp-config": None},
        )
        async for msg in query(
            prompt="Call the research-check skill and return its nonce only.",
            options=options,
        ):
            if isinstance(msg, AssistantMessage):
                print([b.name for b in msg.content if isinstance(b, ToolUseBlock)])
            if isinstance(msg, ResultMessage):
                print("nonce match", code in (msg.result or ""), str(msg.result)[:120])


if __name__ == "__main__":
    asyncio.run(main())
