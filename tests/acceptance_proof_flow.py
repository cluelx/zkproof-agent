"""验证「用户批准 → 模型自己调用 run_proof_demo → 真实 PASS」这条链路。

只跑 2 轮，成本可控；如果 Agent 没调工具，会明确失败而不是伪造成功。
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import store  # noqa: E402
from src.chat import ChatSession, pending_approvals  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "artifacts" / "proof_flow.json"


async def main() -> int:
    store.init_db()
    before = {r["run_id"] for r in store.list_proof_runs(50)}
    session = ChatSession()
    conv = session.create("验收：审批-执行链路")
    print(f"会话 {conv['conv_id']}")

    r1 = await session.send(conv["conv_id"], "帮我做一个 2x2 矩阵乘法的零知识证明，并检测篡改。先建审批单等我批准。")
    tools1 = [e["payload"]["tool"] for e in r1.events if e.get("event_type") == "tool_completed" and (e.get("payload") or {}).get("tool")]
    print(f"[turn1] status={r1.status} tools={tools1}")
    print((r1.text or "")[:300])

    pend = pending_approvals(conv["conv_id"])
    if not pend:
        print("FAIL 未产生待批准审批单")
        return 1
    apv = pend[0]
    session.approve(conv["conv_id"], apv["approval_id"])
    print(f"→ 已批准 {apv['approval_id']}")

    r2 = await session.send(conv["conv_id"], f"我已批准审批单 {apv['approval_id']}，请现在调用 run_proof_demo 执行。")
    tools2 = [e["payload"]["tool"] for e in r2.events if e.get("event_type") == "tool_completed" and (e.get("payload") or {}).get("tool")]
    proof_cards = [c for c in r2.cards if c.get("kind") == "proof"]
    failed = [e for e in r2.events if e.get("event_type") == "tool_failed"]
    print(f"[turn2] status={r2.status} tools={tools2} proof_cards={len(proof_cards)} failed={len(failed)}")
    print((r2.text or "")[:400])

    after = {r["run_id"] for r in store.list_proof_runs(50)}
    new_runs = sorted(after - before)
    print(f"新证明运行: {new_runs}")

    ok = (
        r2.status == "ok"
        and "run_proof_demo" in tools2
        and bool(proof_cards)
        and proof_cards[0].get("status") == "PASS"
        and len(new_runs) == 1
    )
    payload = {
        "conv_id": conv["conv_id"],
        "turn1_tools": tools1,
        "turn2_tools": tools2,
        "proof_card": proof_cards[0] if proof_cards else None,
        "new_runs": new_runs,
        "ok": ok,
        "answer": r2.text,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n结果 → {OUT}")
    print("链路通过" if ok else "链路未通过")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
