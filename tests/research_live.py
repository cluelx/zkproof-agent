"""Opt-in, uses real model and public endpoints. No generated code execution."""

import asyncio
import os
from src import store
from src.chat import ChatSession
from src.config import ROOT


async def main():
    store.init_db()
    os.environ["ZKML_REFERENCE"] = str(ROOT / "src" / "proof_runner")
    chat = ChatSession()
    cid = chat.create("SDK research smoke")["conv_id"]
    print(cid, flush=True)

    def report(event):
        p = event.get("payload") or {}
        if event["event_type"] in (
            "tool_completed",
            "tool_failed",
            "usage",
            "error",
            "session_reset",
        ):
            print(
                event["event_type"],
                p.get("tool"),
                str(p.get("error") or p.get("result_preview") or p)[:350],
                flush=True,
            )

    seen = set()
    sid = None
    for prompt in [
        "请按顺序完成小型集成检查，调用 run_metrics 查本会话运行数据，再 resource_search 用 iacr 搜 zkGPT，使用原生 Write 在当前目录写 check.py 打印查询得到的论文标题及本会话记录数量。Read 回读。不要运行，不要申请审批。简短回答。",
        "延续刚才会话，先用 WebSearch 搜 zkGPT USENIX，再用 reference_code 在参考目录搜索 _verify，最后用 Edit 给 check.py 加注释。不要执行。简短回答。",
    ]:
        r = await chat.send(cid, prompt, on_event=report)
        print(r.status, r.session_id, r.session_reused, r.text[:300], flush=True)
        assert r.status == "ok" and r.session_id
        if sid:
            assert r.session_reused and r.session_id == sid
        sid = r.session_id
        seen.update(
            e["payload"]["tool"]
            for e in r.events
            if e["event_type"] == "tool_completed"
        )
    assert {
        "Read",
        "Write",
        "Edit",
        "WebSearch",
        "run_metrics",
        "reference_code",
        "resource_search",
    } <= seen, seen


if __name__ == "__main__":
    asyncio.run(main())
