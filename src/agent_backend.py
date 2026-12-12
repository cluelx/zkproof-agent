"""CodeBuddy native tools and scoped research MCP."""
from __future__ import annotations

import asyncio
import dataclasses
import time
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .config import MAX_MODEL_TURNS, MAX_RETRY, MAX_SUBAGENTS, MAX_TOOL_CALLS, MODEL, REQUEST_TIMEOUT_S, ROOT
from . import store
from .tools.definitions import Recorder, build_server

# 显式否决：即使将来 settings 泄漏或 CLI 默认集变化，这些能力也不可用。
from .workspace import NATIVE, guard, workspace

DENIED_TOOLS = ["Bash", "PowerShell", "BashOutput", "KillBash", "NotebookEdit", "WebFetch", "Task", "Agent"]

SESSION_ERROR_HINTS = ("resume", "session", "conversation", "no such", "not found", "invalid")


@dataclass
class Budget:
    """应用层预算：SDK 不保证严格计费上限，这里只做可观测的调用计数。"""

    limit: int = MAX_TOOL_CALLS
    message_starts: int = 0
    assistant_messages: int = 0
    tool_calls: int = 0
    subagents: int = 0
    retries: int = 0
    hit: str | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "model_message_starts": self.message_starts,
            "assistant_messages": self.assistant_messages,
            "note": "assistant_messages 是可观测消息数，不等于 SDK 内部轮次；轮次上限由 max_turns 控制。",
            "tool_calls": self.tool_calls,
            "subagents": self.subagents,
            "retries": self.retries,
            "hit": self.hit,
            "limits": {"turns": max(MAX_MODEL_TURNS,self.limit//2), "tool_calls": self.limit, "subagents": MAX_SUBAGENTS},
        }


@dataclass
class TaskResult:
    task_id: str
    status: str
    text: str
    model: str
    role: str
    budget: dict[str, Any]
    usage: dict[str, Any] | None = None
    error: str | None = None
    session_id: str | None = None
    session_reused: bool = False
    artifacts: list[str] = field(default_factory=list)


class AgentBackend(Protocol):
    async def run(  # pragma: no cover - 接口定义
        self,
        prompt: str,
        *,
        role: str = "main",
        task_id: str | None = None,
        allow_proof: bool = False,
        resume: str | None = None,
    ) -> TaskResult: ...


def _transcript(history: list[dict] | None, limit: int = 8) -> str:
    """会话不可 resume 时的降级上下文（只在异常路径使用，正常走 SDK 会话）。"""
    if not history:
        return ""
    lines = []
    for msg in history[-limit:]:
        who = {"user": "用户", "assistant": "助手", "system": "系统"}.get(msg.get("role", ""), msg.get("role", "?"))
        lines.append(f"{who}：{(msg.get('content') or '')[:400]}")
    return "\n\n[此前对话摘要]\n" + "\n".join(lines) if lines else ""


class CodeBuddyBackend:
    def __init__(self, model: str = MODEL, on_event: Callable[[dict], None] | None = None, budget: Budget | None = None):
        self.workspace_key = "cli"
        self.model = model
        self.on_event = on_event
        self.budget = budget or Budget()

    async def run(
        self,
        prompt: str,
        *,
        role: str = "main",
        task_id: str | None = None,
        allow_proof: bool = False,
        resume: str | None = None,
        history: list[dict] | None = None,
        persist: bool = True,
    ) -> TaskResult:
        from .agents import ROLE_PROMPTS, tools_for_role

        task_id = task_id or store.new_task(role, prompt, self.model)
        rec = Recorder(task_id, role, self.on_event)
        rec.log("task_started", payload={"role": role, "model": self.model, "prompt": prompt, "resume": bool(resume)})

        import re
        rec.limit=40 if re.search("编写|编程|证明电路|run_code|调试",prompt) else 32 if re.search("调研|学习|研究|论文|源码",prompt) else MAX_TOOL_CALLS
        self.budget.limit=rec.limit
        rec.historical=prompt.strip().startswith("/历史摘要 ")
        root = workspace(self.workspace_key)
        started = time.monotonic()
        pending = {}

        server, all_names = build_server(
            rec,
            allow_proof=False,
            parent_task_id=task_id,
            root=root if role == "main" else None,
        )

        native = NATIVE if role == "main" else []
        allowed = tools_for_role(role, all_names) + native
        text = ""
        cli_err: list[str] = []  # CLI 子进程 stderr，用于诊断"Connection closed"
        usage: dict[str, Any] | None = None
        session_id: str | None = None
        current_resume = resume if persist else None

        try:
            from codebuddy_agent_sdk import (
                AssistantMessage,
                CodeBuddyAgentOptions,
                ErrorMessage,
                ResultMessage,
                StreamEvent,
                TextBlock,
                query,
            )

            from codebuddy_agent_sdk.types import HookMatcher, UserMessage, ToolUseBlock, ToolResultBlock

            def on_cli_stderr(line: str) -> None:
                line = (line or "").rstrip()
                if line:
                    cli_err.append(line[:500])
                    del cli_err[:-80]

            def make_options(resume_id: str | None) -> Any:
                return CodeBuddyAgentOptions(
                    model=self.model,
                    cwd=str(root),
                    tools=native,
                    hooks={"PreToolUse": [HookMatcher(hooks=[guard(root, rec, allowed)])]},
                    extra_args={"strict-mcp-config": None},
                    allowed_tools=allowed,
                    disallowed_tools=DENIED_TOOLS,
                    mcp_servers={"zkml-research": server},
                    setting_sources=[],
                    permission_mode="dontAsk",
                    persist_session=persist,
                    resume=resume_id,
                    include_partial_messages=True,
                    max_turns=max(MAX_MODEL_TURNS,rec.limit//2),
                    request_timeout_ms=REQUEST_TIMEOUT_S * 1000,
                    system_prompt=ROLE_PROMPTS[role] + f"\n当前工作区 {root}，原生文件工具使用该目录下的绝对路径。",
                    stderr=on_cli_stderr,
                )

            rec.log(
                "config",
                payload={
                    "workspace": str(root),
                    "allowed_tools": allowed,
                    "denied_tools": DENIED_TOOLS,
                    "role": role,
                    "max_turns": max(MAX_MODEL_TURNS,rec.limit//2),"tool_limit":rec.limit,
                    "timeout_s": REQUEST_TIMEOUT_S,
                    "session_resume": bool(current_resume),
                },
            )

            async def consume(options: Any, payload: str) -> tuple[str, dict | None, str | None, bool]:
                nonlocal text
                local_usage, local_session, reused = None, None, False

                async def inner() -> None:
                    nonlocal text, local_usage, local_session, reused
                    async with aclosing(query(prompt=payload, options=options)) as stream:
                        async for item in stream:
                            if isinstance(item, ErrorMessage):
                                raise RuntimeError(str(getattr(item, "error", item)))
                            if isinstance(item, StreamEvent):
                                local_session = local_session or item.session_id
                                if options.resume:
                                    reused = True
                                if item.event.get("type") == "message_start":
                                    self.budget.message_starts += 1
                                delta = item.event.get("delta", {})
                                if delta.get("type") == "text_delta":
                                    rec.log("answer_delta", transient=True, payload={"text": delta.get("text", "")})
                            elif isinstance(item, AssistantMessage):
                                if getattr(item, "error", None):
                                    raise RuntimeError(str(item.error))
                                if item.model and item.model != self.model:
                                    rec.log("model_mismatch", payload={"expected": self.model, "actual": item.model})
                                self.budget.assistant_messages += 1
                                rec.model_turns = self.budget.assistant_messages
                                for block in item.content:
                                    if isinstance(block, ToolUseBlock) and block.name in native:
                                        pending[block.id] = block.name, time.monotonic()
                                        rec.log("tool_started", tool_call_id=block.id, args={k:str(v)[:240] for k,v in block.input.items()},
                                                payload={"tool":block.name})
                                answer = "".join(b.text for b in item.content if isinstance(b, TextBlock))
                                if answer:
                                    text = answer
                            elif isinstance(item, UserMessage) and isinstance(item.content, list):
                                for block in item.content:
                                    if isinstance(block, ToolResultBlock) and block.tool_use_id in pending:
                                        name, t = pending.pop(block.tool_use_id)
                                        preview = str(block.content)[:1000]
                                        rec.log("tool_failed" if block.is_error else "tool_completed",
                                                tool_call_id=block.tool_use_id, status="error" if block.is_error else "ok",
                                                elapsed_ms=round(1000*(time.monotonic()-t)),
                                                payload={"tool":name,"result_preview":preview,"error":preview if block.is_error else None})
                            elif isinstance(item, ResultMessage):
                                local_session = item.session_id or local_session
                                u = getattr(item, "usage", None)
                                if dataclasses.is_dataclass(u):
                                    u = dataclasses.asdict(u)
                                elif hasattr(u, "model_dump"):
                                    u = u.model_dump()
                                local_usage = dict(u or {}, sdk_turns=item.num_turns, api_ms=item.duration_api_ms,
                                                   cost_usd=item.total_cost_usd)
                                if item.is_error:
                                    raise RuntimeError(str(getattr(item, "result", "") or item.subtype))
                                if getattr(item, "result", None) and not text:
                                    text = item.result

                try:
                    await asyncio.wait_for(inner(), timeout=REQUEST_TIMEOUT_S)
                except asyncio.TimeoutError:
                    raise
                return text, local_usage, local_session, reused

            attempts = 0
            while True:
                attempts += 1
                payload = prompt
                if not current_resume:
                    payload = prompt + _transcript(history)
                try:
                    text, usage, session_id, reused = await consume(make_options(current_resume), payload)
                    break
                except (asyncio.TimeoutError, RuntimeError) as exc:
                    msg = str(exc).lower()
                    # 会话失效（过期/被清理）时降级为「无 resume + 历史摘要」，只降级一次。
                    if current_resume and not rec.tool_calls and any(h in msg for h in SESSION_ERROR_HINTS):
                        rec.log("session_reset", payload={"reason": str(exc)[:200], "old_session": current_resume})
                        current_resume = None
                        continue
                    if rec.tool_calls or attempts > MAX_RETRY:
                        raise
                    self.budget.retries += 1
                    rec.log("retry", payload={"attempt": attempts, "error": str(exc)[:300]})

            if session_id:
                rec.log("session", payload={"session_id": session_id, "resumed": bool(resume), "reused": reused})
            self.budget.hit=rec.budget_hit
            self.budget.tool_calls += rec.tool_calls
            rec.log("usage", elapsed_ms=round(1000*(time.monotonic()-started)), payload={"usage": usage, **self.budget.snapshot()})
            result = TaskResult(
                task_id=task_id,
                status="ok",
                text=text,
                model=self.model,
                role=role,
                budget=self.budget.snapshot(),
                usage=usage,
                session_id=session_id,
                session_reused=bool(current_resume),
            )
            store.finish_task(task_id, "completed", {"text": text, "budget": result.budget, "session_id": session_id})
            rec.log("task_finished", status="completed", payload={"chars": len(text)})
            return result
        except Exception as exc:  # noqa: BLE001
            self.budget.hit=rec.budget_hit
            self.budget.tool_calls += rec.tool_calls
            tail = " | ".join(cli_err[-6:])
            if cli_err:
                try:
                    log_dir = ROOT / "artifacts" / "logs"
                    log_dir.mkdir(parents=True, exist_ok=True)
                    (log_dir / "cli_stderr.log").write_text("\n".join(cli_err[-200:]), encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
            rec.log("error", status="error", elapsed_ms=round(1000*(time.monotonic()-started)), payload={
                "error": f"{type(exc).__name__}: {exc}"[:800],
                "cli_stderr_tail": tail[:800],
                **self.budget.snapshot(),
            })
            store.finish_task(task_id, "failed", None, f"{type(exc).__name__}: {exc}"[:800])
            return TaskResult(
                task_id=task_id,
                status="error",
                text=text,
                model=self.model,
                role=role,
                budget=self.budget.snapshot(),
                error=f"{type(exc).__name__}: {exc}"[:800],
                session_id=session_id,
                session_reused=bool(current_resume),
            )

    # ------------------------------------------------------------ 子 Agent

    def _make_dispatch(self, rec: Recorder, allow_proof: bool):
        async def dispatch(role: str, task: str) -> dict[str, Any]:
            if role not in ("literature", "performance", "experiment"):
                raise ValueError(f"未知子 Agent 角色: {role}")
            if self.budget.subagents >= MAX_SUBAGENTS:
                self.budget.hit = "subagent_budget"
                return {"status": "blocked", "message": f"子 Agent 已达上限 {MAX_SUBAGENTS} 个"}
            self.budget.subagents += 1
            rec.log("dispatch_started", agent="main", payload={"child_role": role, "task": task})
            start = time.monotonic()
            child = CodeBuddyBackend(model=self.model, on_event=self.on_event, budget=self.budget)
            result = await child.run(task, role=role, allow_proof=False, persist=False)
            rec.log(
                "dispatch_completed",
                agent=role,
                elapsed_ms=round((time.monotonic() - start) * 1000),
                status=result.status,
                payload={"child_task_id": result.task_id, "summary": result.text[:1500], "error": result.error},
            )
            return {
                "status": result.status,
                "child_task_id": result.task_id,
                "role": role,
                "summary": result.text[:2000],
                "note": "这是独立 SDK 会话实现的角色调度，子 Agent 有自己的工具白名单与事件流。",
            }

        return dispatch
