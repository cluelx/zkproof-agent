"""第二阶段验收：8 个自然语言问题 + 3 个改写问题，全部走同一条会话链路。

不做任何按问题编号的分支，只在事后用启发式检查回答里是否出现可核验的证据片段。
结果写入 artifacts/acceptance_phase2.json，便于人工复核。
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import store  # noqa: E402
from src.chat import ChatSession, pending_approvals  # noqa: E402

QUESTIONS = [
    ("Q1", "我们的科研项目主要在研究什么？"),
    ("Q2", "GKR和JesseQ哪个更快？为什么？"),
    ("Q3", "上一个实验中哪个阶段最耗时？"),
    ("Q4", "能否查询相关GPU性能数据？"),
    ("Q5", "GELU是什么？它在计算图中的位置在哪里？"),
    ("Q6", "帮我执行一个矩阵乘法零知识证明实验，并进行篡改检测。"),
    ("Q7", "根据刚才的实验结果解释零知识证明的基本原理。"),
    ("Q8", "当前数据能否证明整个系统已经获得性能提升？"),
]

PARAPHRASES = [
    ("P1", "JesseQ 为什么这么慢？"),
    ("P2", "这个项目到底在搞啥？"),
    ("P3", "把两个 bn254 实验的 wall 时间画个对照图"),
]

OUT = Path(__file__).resolve().parent.parent / "artifacts" / "acceptance_phase2.json"


def probe(reply) -> dict:
    tools = [e["payload"]["tool"] for e in reply.events
             if e.get("event_type") == "tool_completed" and (e.get("payload") or {}).get("tool")]
    kinds = [c.get("kind") for c in reply.cards]
    return {
        "task_id": reply.task_id,
        "status": reply.status,
        "session_id": reply.session_id,
        "session_reused": reply.session_reused,
        "tools": tools,
        "card_kinds": kinds,
        "chars": len(reply.text),
        "error": reply.error,
    }


def checks(qid: str, text: str, tools: list[str], cards: list[dict]) -> list[str]:
    notes = []
    t = text or ""
    if qid == "Q1":
        notes.append("提到研究主题" if any(k in t for k in ("零知识", "ZKML", "证明")) else "未提到研究主题")
    if qid == "Q2":
        notes.append("含 1782.2/129.29 数值" if ("1782" in t or "129.2" in t) else "缺真实数值")
        notes.append("含 13.7/13.8 倍率" if ("13.7" in t or "13.8" in t) else "缺倍率")
    if qid == "Q3":
        notes.append("指出阶段与来源" if ("wall" in t.lower() or "阶段" in t) else "未指出阶段")
    if qid == "Q4":
        notes.append("明确 GPU 数据缺失" if any(k in t for k in ("未记录", "Nsight", "缺", "没有")) else "未说明数据缺失")
    if qid == "Q5":
        notes.append("给出节点位置" if any("L0" in t or "node" in t.lower() for _ in [0]) else "未给节点位置")
        notes.append("解释了 GELU 语义" if ("激活" in t or "Gaussian" in t or "高斯" in t) else "未解释语义")
    if qid == "Q6":
        notes.append("创建了审批单" if any(c.get("kind") == "approval" for c in cards) else "未创建审批单")
    if qid == "Q7":
        notes.append("讲约束/公开信号" if any(k in t for k in ("约束", "R1CS", "公开信号", "public")) else "未讲约束")
        notes.append("引用真实退出码" if ("退出码" in t or "rc" in t or "ACCEPT" in t or "REJECT" in t) else "未引用退出码")
    if qid == "Q8":
        notes.append("明确不能下结论" if any(k in t for k in ("不能", "不足", "无法", "尚不")) else "未说清证据边界")
    if not tools and qid not in ("Q5",):
        notes.append("本轮未调用工具")
    return notes


async def ask(session: ChatSession, conv: str, qid: str, question: str, record: list) -> dict:
    start = time.time()
    reply = await session.send(conv, question)
    info = probe(reply)
    info.update({"qid": qid, "question": question, "elapsed_s": round(time.time() - start, 1),
                 "answer": reply.text, "checks": checks(qid, reply.text, info["tools"], reply.cards)})
    record.append(info)
    print(f"\n[{qid}] {question}")
    print(f"  status={info['status']} {info['elapsed_s']}s tools={info['tools']} cards={info['card_kinds']}")
    print(f"  checks: {info['checks']}")
    print(f"  answer: {(reply.text or '')[:400].replace(chr(10), ' ')}")
    if reply.error:
        print(f"  ERROR: {reply.error}")
    return info


async def main() -> int:
    store.init_db()
    session = ChatSession()
    record: list[dict] = []

    conv = session.create("验收：8 个自然语言问题")
    print(f"会话 {conv['conv_id']}")
    for qid, question in QUESTIONS:
        await ask(session, conv["conv_id"], qid, question, record)
        if qid == "Q6":
            pend = pending_approvals(conv["conv_id"])
            if not pend:
                print("  !! Q6 未产生待批准审批单，跳过批准执行")
                record.append({"qid": "Q6-approve", "status": "missing_approval", "checks": ["未产生审批单"]})
                continue
            apv = pend[0]
            session.approve(conv["conv_id"], apv["approval_id"])
            print(f"  → 已批准 {apv['approval_id']}，让 Agent 自己执行")
            await ask(session, conv["conv_id"], "Q6-run",
                      f"我已批准审批单 {apv['approval_id']}，请现在调用 run_proof_demo 执行，并解释每一步的退出码。", record)

    conv2 = session.create("验收：未预设的改写问题")
    print(f"\n会话 {conv2['conv_id']}")
    for qid, question in PARAPHRASES:
        await ask(session, conv2["conv_id"], qid, question, record)

    runs = store.list_proof_runs(3)
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "questions": len(QUESTIONS),
        "paraphrases": len(PARAPHRASES),
        "turns": len(record),
        "errors": [r for r in record if r.get("status") not in ("ok",)],
        "latest_proof_runs": [{"run_id": r["run_id"], "status": r["status"]} for r in runs],
        "records": record,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {OUT}")
    return 0 if not summary["errors"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
