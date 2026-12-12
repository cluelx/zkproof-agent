"""命令行入口：与 Web 完全同一条会话链路。

用法：
    python -m src.cli --chat                       交互式多轮对话（推荐）
    python -m src.cli --ask "GKR 和 JesseQ 哪个快"   单轮提问（自动新建会话）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from . import store
from .chat import ChatSession

RESET = "\033[0m"


def printer(event: dict) -> None:
    et = event.get("event_type")
    payload = event.get("payload") or {}
    agent = event.get("agent", "?")
    if et == "answer_delta":
        print(payload.get("text", ""), end="", flush=True)
    elif et == "tool_started":
        print(f"\n  [{agent}] → {payload.get('tool')} {json.dumps(event.get('args'), ensure_ascii=False)[:200]}", flush=True)
    elif et == "tool_completed":
        print(f"  [{agent}] ← {payload.get('tool')} {event.get('elapsed_ms')}ms {(payload.get('result_preview') or '')[:200]}", flush=True)
    elif et == "tool_failed":
        print(f"  [{agent}] !! {payload.get('tool')} {payload.get('error')}", flush=True)
    elif et == "tool_blocked":
        print(f"  [{agent}] ⏸ 预算拦截 {payload.get('tool')} limit={payload.get('limit')}", flush=True)
    elif et == "dispatch_started":
        print(f"\n  [{agent}] ⇒ 子Agent {payload.get('child_role')}: {(payload.get('task') or '')[:120]}", flush=True)
    elif et == "dispatch_completed":
        print(f"  [{agent}] ⇐ 子Agent 完成 {event.get('elapsed_ms')}ms", flush=True)
    elif et == "approval_requested":
        print(f"\n  [system] 审批单 {payload.get('approval_id')} 已创建，等待你批准（请到 Web 审查）", flush=True)
    elif et == "session":
        print(f"\n  [session] resume={payload.get('resumed')} reused={payload.get('reused')} id={payload.get('session_id')}", flush=True)
    elif et == "session_reset":
        print(f"\n  [session] 会话失效，已降级为历史摘要：{payload.get('reason')}", flush=True)
    elif et == "error":
        print(f"\n  [{agent}] ERROR {payload.get('error')}", flush=True)


def show_cards(reply) -> None:
    for card in reply.cards:
        kind = card.get("kind")
        title = card.get("title") or card.get("tool")
        if kind == "table":
            rows = card.get("rows") or []
            print(f"  ┌ {title}")
            if rows:
                keys = list(rows[0].keys())
                print("  │ " + " | ".join(str(k) for k in keys))
                for row in rows[:6]:
                    print("  │ " + " | ".join(str(row.get(k)) for k in keys))
                if len(rows) > 6:
                    print(f"  │ … 共 {len(rows)} 行")
        elif kind in ("compare", "correctness", "nodes", "hardware", "proof_list"):
            print(f"  ┌ {title}")
            for row in (card.get("rows") or [])[:5]:
                print("  │ " + json.dumps(row, ensure_ascii=False)[:150])
            for w in card.get("warnings") or []:
                print(f"  │ ! {w}")
            for m in card.get("missing") or []:
                print(f"  │ ! 缺：{m}")
            if card.get("caption"):
                print(f"  │ {str(card['caption'])[:150]}")
        elif kind == "proof":
            print(f"  ┌ 证明 {card.get('run_id')} → {card.get('status')}")
            for step in card.get("steps") or []:
                print(f"  │ {step['step']}: {step['verdict']} rc={step['returncode']} {step['elapsed_ms']}ms")
            print(f"  │ public={card.get('public')} tampered={card.get('tampered')}")
        elif kind == "approval":
            print(f"  ┌ 待批准 {card.get('approval_id')} · {card.get('title')}")
        elif kind == "chart":
            print(f"  ┌ 图表 {card.get('title')} → {((card.get('chart') or {}).get('html_path'))}")
        elif kind == "subagent":
            print(f"  ┌ 子Agent {card.get('title')}")
        elif kind == "notice":
            print(f"  ┌ 提示：{card.get('text')}")


async def one_turn(session: ChatSession, conv_id: str, text: str) -> int:
    reply = await session.send(conv_id, text, on_event=printer)
    print()
    show_cards(reply)
    print("\n=== 回答 ===\n")
    print(reply.text)
    if reply.error:
        print(f"\n[error] {reply.error}")
    if reply.budget:
        print(f"\n[session] conv={conv_id} session_id={reply.session_id} reused={reply.session_reused} "
              f"tools={reply.budget.get('tool_calls')} turns={reply.budget.get('assistant_messages')}")
    return 0 if reply.status == "ok" else 1


HELP = """命令：
  /new            新建会话
  /list           列出最近会话
  /use <conv_id>  切换到指定会话
  /approve <apv>  在 Web 审批
  /history        打印当前会话的消息数与 session_id
  /quit           退出
直接输入文字 = 向当前会话发一条消息。"""


async def repl(session: ChatSession) -> int:
    conv = session.create("命令行会话")
    conv_id = conv["conv_id"]
    print(f"当前会话 {conv_id}（输入 /help 看命令）")
    while True:
        try:
            line = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/quit", "/exit"):
            return 0
        if line == "/help":
            print(HELP)
            continue
        if line == "/new":
            conv_id = session.create("命令行会话")["conv_id"]
            print(f"已新建会话 {conv_id}")
            continue
        if line == "/list":
            for c in session.conversations(10):
                print(f"  {c['conv_id']} · {c['title'][:36]} · session={c['session_id']}")
            continue
        if line.startswith("/use "):
            conv_id = line.split(None, 1)[1].strip()
            print(f"已切换 {conv_id}，消息 {len(session.messages(conv_id))} 条")
            continue
        if line == "/history":
            msgs = session.messages(conv_id)
            print(f"会话 {conv_id}：{len(msgs)} 条消息")
            for m in msgs[-4:]:
                print(f"  {m['role']}: {(m['content'] or '')[:100]}")
            continue
        if line.startswith("/approve "):
            print("请在 Streamlit 对应会话审查并批准。")
            continue
        try:
            await one_turn(session, conv_id, line)
        except Exception as exc:  # noqa: BLE001
            print(f"\n[error] {type(exc).__name__}: {exc}")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat", action="store_true", help="交互式多轮对话")
    parser.add_argument("--ask", help="单轮自由提问")
    args = parser.parse_args()

    store.init_db()

    if args.chat:
        return await repl(ChatSession())

    if args.ask:
        session = ChatSession()
        conv = session.create(args.ask[:40])
        return await one_turn(session, conv["conv_id"], args.ask)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))