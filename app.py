"""ZKML 科研工作台，建议草稿、会话审批及产物。"""
from __future__ import annotations

import csv
import io
import json
import queue
import threading
import time
import traceback

import streamlit as st

from src import store, ui_cards
from src.async_runner import run_async
from src.agents import SUGGESTIONS
from src.demo import artifacts,preview
from src.workspace import workspace,scoped
from src.chat import ChatSession, pending_approvals
from src.config import ARTIFACTS, MAX_MODEL_TURNS, MAX_TOOL_CALLS, MODEL

st.set_page_config(page_title="ZKML 科研 Agent", page_icon="🔐", layout="wide")
store.init_db()

SESSION = ChatSession()

EVENT_LABELS = {
    "task_started": "任务开始",
    "config": "运行配置",
    "session": "会话",
    "tool_started": "工具调用",
    "tool_completed": "工具返回",
    "tool_failed": "工具失败",
    "tool_blocked": "预算拦截",
    "approval_requested": "审批请求",
    "dispatch_started": "调度子Agent",
    "dispatch_completed": "子Agent返回",
    "usage": "用量",
    "error": "错误",
    "task_finished": "任务结束",
}


def show_file(f):
    try:
        if f.suffix==".svg": st.image(preview(f.read_bytes()))
        elif f.suffix in (".png",".jpg"): st.image(f.read_bytes())
        elif f.suffix==".csv":
            import pandas as pd
            st.dataframe(pd.read_csv(f,nrows=100),hide_index=True)
            st.caption("最多显示前 100 行")
        elif f.suffix==".json" and f.stat().st_size<512000:
            st.json(json.loads(f.read_bytes()),expanded=False)
        else:
            st.code(f.read_bytes()[:20000].decode("utf8","replace"),language={".py":"python",".cpp":"cpp"}.get(f.suffix))
    except Exception as exc:
        st.warning(f"预览失败，可下载核对。{exc}")

def init_state() -> None:
    defaults = {
        "conv_id": None,
        "live": None,          # {"task_id","answer","status","error"}
        "q": None,
        "thread": None,
        "cards_live": [],
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


init_state()

if st.session_state.conv_id is None:
    conv = SESSION.create("新会话")
    st.session_state.conv_id = conv["conv_id"]

CONV_ID = st.session_state.conv_id


# ------------------------------------------------------------------ 运行控制
def start_turn(text: str, *, allow_proof: bool = False) -> None:
    q: queue.Queue = queue.Queue()
    st.session_state.live = {"task_id": None, "answer": "", "status": "running", "error": None}
    st.session_state.cards_live = []
    st.session_state.q = q
    conv_id = CONV_ID

    def on_event(event: dict) -> None:
        q.put(("event", event))

    def worker() -> None:
        try:
            # Windows + Streamlit：必须切回 Proactor，否则 SDK 起不了 CLI 子进程
            reply = run_async(SESSION.send(conv_id, text, on_event=on_event, allow_proof=allow_proof))
            q.put(("done", reply))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()  # 写进 streamlit 日志，别让失败静默
            q.put(("error", f"{type(exc).__name__}: {exc}"))

    thread = threading.Thread(target=worker, daemon=True)
    st.session_state.thread = thread
    thread.start()


def drain() -> None:
    q = st.session_state.q
    if q is None:
        return
    while True:
        try:
            kind, payload = q.get_nowait()
        except queue.Empty:
            break
        if kind == "event":
            event = payload.get("event_type")
            details = payload.get("payload") or {}
            if event in ("tool_started","tool_completed","tool_failed","download_progress"):
                st.session_state.live["progress"] = (event, details)
            if payload.get("event_type") == "answer_delta" and st.session_state.live:
                st.session_state.live["answer"] += (payload.get("payload") or {}).get("text", "")
            if payload.get("event_type") == "tool_completed":
                card = (payload.get("payload") or {}).get("card")
                if card:
                    card["elapsed_ms"] = payload.get("elapsed_ms")
                    st.session_state.cards_live.append(card)
        elif kind == "done":
            st.session_state.live.update(
                {"status": payload.status, "error": payload.error, "task_id": payload.task_id, "answer": payload.text}
            )
            st.session_state.q = None
        elif kind == "error":
            st.session_state.live.update({"status": "failed", "error": payload})
            st.session_state.q = None


def is_running() -> bool:
    return bool(st.session_state.live and st.session_state.live.get("status") == "running")


# ------------------------------------------------------------------ 卡片渲染
def render_card(card: dict, key_prefix: str) -> None:
    kind = card.get("kind")
    title = card.get("title") or card.get("tool")

    if kind == "table":
        st.markdown(f"**{title}**")
        rows = card.get("rows") or []
        if rows:
            st.dataframe(rows, width="stretch", hide_index=True)
        if card.get("truncated"):
            st.caption("仅显示前若干行，完整结果见工具返回。")
        for warn in card.get("warnings") or []:
            if warn:
                st.caption(f"⚠ {warn}")
        for miss in card.get("missing") or []:
            st.caption(f"缺失：{miss}")
        if card.get("caption"):
            st.caption(card["caption"])
        return

    if kind in ("compare", "correctness", "nodes", "hardware", "proof_list"):
        st.markdown(f"**{title}**")
        rows = card.get("rows") or []
        if rows:
            st.dataframe(rows, width="stretch", hide_index=True)
        if card.get("ok") is False:
            st.warning(card.get("caption") or "该维度没有可用数据")
        for warn in card.get("warnings") or []:
            st.caption(f"⚠ {warn}")
        for miss in card.get("missing") or []:
            st.caption(f"缺失：{miss}")
        if card.get("caption") and card.get("ok") is not False:
            st.caption(card["caption"])
        return

    if kind == "chart":
        chart = card.get("chart") or {}
        st.markdown(f"**图表 `{chart.get('chart_id')}`**")
        try:
            import plotly.graph_objects as go

            st.plotly_chart(go.Figure(chart["figure_json"]), width="stretch", key=f"{key_prefix}_{chart.get('chart_id')}")
        except Exception as exc:  # noqa: BLE001
            st.warning(f"图表渲染失败：{exc}")
        if chart.get("caveat"):
            st.caption(chart["caveat"])
        return

    if kind == "proof":
        status = card.get("status")
        icon = "✅" if status == "PASS" else "❌"
        st.markdown(f"**{icon} 证明实验 `{card.get('run_id')}` → {status}**")
        cols = st.columns(max(1, len(card.get("steps") or [])))
        for col, step in zip(cols, card.get("steps") or []):
            col.metric(
                {"prove": "Prover", "verify_normal": "Verifier 正常", "verify_tampered": "Verifier 篡改"}.get(
                    step["step"], step["step"]
                ),
                f"{step['verdict']} / rc={step['returncode']}",
                f"{step['elapsed_ms']} ms",
            )
        st.caption(f"公开信号 {card.get('public')}｜篡改后 {card.get('tampered')}")
        if card.get("caption"):
            st.caption(card["caption"])
        if card.get("artifacts_dir"):
            st.code(card["artifacts_dir"], language="text")
        return

    if kind == "approval":
        st.caption("历史模板只读，请从新会话重新提出实验需求。")
        return

    if kind == "knowledge":
        st.markdown(f"**{title}**")
        rows = card.get("rows") or []
        if rows:
            st.dataframe(rows[:6], width="stretch", hide_index=True)
        return

    if kind == "subagent":
        with st.expander(f"子 Agent（{card.get('title')}）摘要"):
            st.markdown(card.get("summary") or "")
        return

    if kind == "report":
        st.success(f"报告已导出：`{card.get('path')}`（{card.get('chars')} 字符）")
        return

    if kind == "notice":
        st.info(card.get("text"))
        return

    if kind == "raw":
        with st.expander(f"工具返回 `{card.get('tool')}`"):
            st.code(card.get("preview") or "", language="json")


def render_tool_events(task_id: str, key_prefix: str) -> None:
    events = store.task_events(task_id)
    detail = [e for e in events if e.get("event_type") in ("tool_started", "tool_failed", "dispatch_started", "approval_requested")]
    if not detail and not any(e["event_type"]=="usage" for e in events):
        return
    calls = [e for e in events if e.get("event_type") in ("tool_started", "tool_completed", "tool_failed")]
    with st.expander(f"本轮真实工具调用（{len(calls)} 条事件）"):
        for e in events:
            et = e.get("event_type")
            payload = e.get("payload") or {}
            if et == "tool_started":
                st.markdown(f"→ **{payload.get('tool')}** `{json.dumps(e.get('args') or {}, ensure_ascii=False)[:220]}`")
            elif et == "tool_completed":
                st.markdown(f"← {payload.get('tool')} · {e.get('elapsed_ms')} ms · ok")
                st.code((payload.get("result_preview") or "")[:800], language="json")
            elif et == "tool_failed":
                st.error(f"✗ {payload.get('tool')} · {payload.get('error')}")
            elif et == "usage":
                st.caption(f"总耗时 {e.get('elapsed_ms')} ms · SDK 统计")
                st.json(payload,expanded=False)
            elif et == "dispatch_started":
                st.markdown(f"⇒ 调度子 Agent `{payload.get('child_role')}`：{(payload.get('task') or '')[:160]}")
            elif et == "dispatch_completed":
                st.markdown(f"⇐ 子 Agent `{e.get('agent')}` 返回 · {e.get('elapsed_ms')} ms")


# ------------------------------------------------------------------ 侧栏
with st.sidebar:
    st.title("🔐 ZKML 科研 Agent")
    st.caption(f"`{MODEL}`｜CodeBuddy Agent SDK + DeepSeek｜任务工具预算 16–40 次")

    if st.button("＋ 新建会话", width="stretch", disabled=is_running()):
        st.session_state.conv_id = SESSION.create("新会话")["conv_id"]
        st.session_state.live = None
        st.session_state.cards_live = []
        st.rerun()

    st.caption("选择建议后可编辑，发送才开始")
    for i,label in enumerate(SUGGESTIONS):
        if st.button(label,key=f"suggest{i}",disabled=is_running(),width="stretch"):
            st.session_state["draft_"+CONV_ID]=label

    st.divider()
    st.subheader("会话历史")
    filter_text=st.text_input("搜索会话",placeholder="标题或会话编号")
    for c in SESSION.conversations(150):
        if filter_text and filter_text.casefold() not in (c["title"]+c["conv_id"]).casefold():continue
        active = "▶ " if c["conv_id"] == CONV_ID else ""
        label = f"{active}{c['title'][:26]} · {time.strftime('%H:%M', time.localtime(c['updated_at']))}"
        if st.button(label, key=f"conv_{c['conv_id']}", width="stretch", disabled=is_running()):
            st.session_state.conv_id = c["conv_id"]
            st.session_state.live = None
            st.session_state.cards_live = []
            st.rerun()

    st.divider()
    st.caption("当前会话独立读写 · 参考项目只读 · 宿主终端关闭")
    st.code(str(ARTIFACTS / "workspaces" / CONV_ID))
    st.caption("小型实验需逐份审查。历史回答只供参考。")
    st.caption("明确查询历史样本时以 /历史摘要 加空格开头。")

# ------------------------------------------------------------------ 主体
drain()

tab_chat, tab_evidence, tab_report = st.tabs(["科研对话", "工作区与产物", "科研报告"])

with tab_chat:
    conv = store.get_conversation(CONV_ID)
    st.caption(
        f"会话 `{CONV_ID}`｜SDK session `{conv.get('session_id') or '（本轮建立）'}`｜"
        f"消息 {len(SESSION.messages(CONV_ID))} 条"
    )

    messages = SESSION.messages(CONV_ID)
    if not messages and not is_running():
        st.subheader("今天想研究什么？")
        st.caption("从一个问题、一个项目或一段算法开始。左侧建议可编辑。")
    assets=list(artifacts(CONV_ID))
    if any(m.get("task_id") and any((e.get("payload") or {}).get("tool") in ("run_proof_demo","search_knowledge","analyze_graph") for e in store.task_events(m["task_id"])) for m in messages):
        st.warning("旧会话可能包含教学数据和历史摘要，不代表本次测量。")
    for msg in messages:
        role = msg["role"]
        if role == "user":
            with st.chat_message("user"):
                st.markdown(msg["content"] or "")
        elif role == "system":
            st.info(msg["content"] or "")
        else:
            with st.chat_message("assistant"):
                st.markdown(msg["content"] or "")
                if msg.get("task_id"):
                    events = store.task_events(msg["task_id"])
                    cards = [e["payload"]["card"] for e in events
                             if e.get("event_type") == "tool_completed" and (e.get("payload") or {}).get("card")]
                    for i, card in enumerate(cards):
                        render_card(card, f"{msg['msg_id']}_{i}")
                    render_tool_events(msg["task_id"], msg["msg_id"])
                    for f,meta in assets:
                        if meta["task_id"]==msg["task_id"] and f.suffix in (".png",".svg",".jpg"):
                            show_file(f)

    live = st.session_state.live or {}
    if is_running():
        with st.chat_message("assistant"):
            event, details = live.get("progress", ("task_started",{}))
            if event == "download_progress":
                st.caption(f"下载 {details['bytes']} / {details['total'] or '未知'} 字节")
            else:
                st.caption(f"{EVENT_LABELS.get(event,event)} {details.get('tool','')}")
                if details.get("result_preview"):
                    st.code(details["result_preview"][:500])
            if live.get("answer"):
                st.markdown(live["answer"])
            for i, card in enumerate(st.session_state.cards_live):
                render_card(card, f"live_{i}")
            st.button("运行中…", disabled=True, width="stretch")
    elif live.get("status") in ("error","failed"):
        st.error(f"本轮失败：{live.get('error')}")
        st.caption("失败不会写入伪造成果；请查看上方已保存的事件或重试。")

    # 未批准的审批单（跨轮残留时也能批准）
    stale = [a for a in pending_approvals(CONV_ID) if a["template_id"] in ("reviewed_code","resource_download")]
    if stale and not is_running():
        for apv in stale:
            st.warning(f"审批单 `{apv['approval_id']}` 仍待批准：{apv['template_id']}")
            from src.workspace import JOB, workspace, snapshot
            from src.resources import LARGE
            params = apv["params"]
            action = None
            if apv["template_id"] == JOB:
                action = "run_code"
                st.warning("请审查完整源码。只批准可信的小型计算，禁止直接运行下载的代码。")
                try:
                    current, code = snapshot(workspace(CONV_ID),params["file"],params.get("files"))
                    if current != params:
                        raise ValueError("源码已变化，请重新申请")
                    if params["file"]=="main.circom":
                        st.info("执行参考程序、编译、见证、实验密钥生成、证明和两次验证。仅使用可公开测试输入，输入将留档。")
                    for name,content in code.items():
                        st.text(name)
                        st.code(content.decode("utf8"))
                except (OSError,ValueError) as exc:
                    st.error(str(exc))
                    action = None
            elif apv["template_id"] == LARGE:
                action = "resource_fetch"
                st.warning("仅授权下列 URL 一次下载，最多 32 MiB")
            st.json(params)
            c1, c2 = st.columns(2)
            if c1.button("✅ 批准并执行", disabled=not action, key=f"stale_{apv['approval_id']}", type="primary"):
                params={k:v for k,v in params.items() if k in ("file","files","url")}
                SESSION.approve(CONV_ID, apv["approval_id"])
                start_turn(f"我已批准审批单 {apv['approval_id']}，请调用 {action}，传 approval_id 及必要参数 {params}，解释结果。")
                st.rerun()
            if c2.button("❌ 拒绝", key=f"stale_no_{apv['approval_id']}"):
                SESSION.reject(CONV_ID, apv["approval_id"])
                st.rerun()

    prompt = st.chat_input("问任何 ZKML / 零知识证明问题，或让我去查数据、跑实验…", key="draft_"+CONV_ID, disabled=is_running())
    if prompt:
        start_turn(prompt)
        st.rerun()

    if is_running():
        time.sleep(0.5)
        st.rerun()

with tab_evidence:
    st.subheader("本会话的运行产物")
    from src.demo import jobs
    runs=list(jobs(CONV_ID))
    if runs:
        st.dataframe([{"运行":folder.name,"入口":run.get("snapshot",run).get("file"),"退出码":run["exit_code"],
            "总时间 (s)":round(run["ended"]-run["started"],3),"证明大小 (B)":run.get("proof_bytes"),
            "验证":" / ".join(step["verdict"] for step in run.get("steps",[]) if "verdict" in step)}
            for folder,run in runs],hide_index=True,width="stretch")
    if assets:
        st.download_button("下载产物清单",json.dumps([m for _,m in assets],ensure_ascii=False,indent=2).encode(),file_name="manifest.json")
    for metric_name in ("metrics.csv","metrics.parquet"):
        f=ARTIFACTS/"jobs"/CONV_ID/metric_name
        if f.is_file() and f.resolve()==f.absolute() and f.stat().st_nlink==1:
            st.download_button("下载 "+metric_name,f.read_bytes(),file_name=metric_name)
    sources=ARTIFACTS/"resources"/CONV_ID/"sources.jsonl"
    if sources.is_file():
        with st.expander("来源和公开原文"):
            seen=set()
            for line in sources.read_text("utf8").splitlines():
                try: meta=json.loads(line)
                except ValueError: continue
                sha=meta["sha256"]
                if sha in seen or len(sha)!=64 or not sha.isalnum():continue
                seen.add(sha)
                st.text(meta["url"])
                st.caption(f"{sha} · {meta['bytes']} bytes · {meta.get('license_note','unknown')}")
                f=sources.parent/sha
                if f.is_file() and f.resolve()==f.absolute() and f.stat().st_nlink==1:
                    with f.open("rb") as handle:pdf=handle.read(4)==b"%PDF"
                    if pdf:st.download_button("下载 PDF",f.read_bytes(),file_name=sha[:12]+".pdf",key="pdf_"+sha)
    for f,meta in assets:
        with st.expander(meta["artifact_id"],expanded=f.suffix in (".svg",".png")):
            st.caption(f"{meta['bytes']} bytes · SHA256 {meta['sha256']} · 退出 {meta['exit_code']}")
            show_file(f)
            st.download_button("下载 "+f.name,f.read_bytes(),file_name=f.name,key=str(f))
    if not assets:st.caption("当前会话还没有归档运行。")
    st.subheader("工作区源码与输入")
    base=workspace(CONV_ID)
    for f in base.rglob("*"):
        try:
            if not f.is_file() or f.stat().st_size>512000: continue
            scoped(base,str(f))
        except (ValueError,OSError):continue
        with st.expander(str(f.relative_to(base))):
            show_file(f)
            st.download_button("下载 "+f.name,f.read_bytes(),file_name=f.name,key=str(f))
    task_ids = [m["task_id"] for m in SESSION.messages(CONV_ID) if m.get("task_id")]
    charts_found = []
    for tid in task_ids:
        for e in store.task_events(tid):
            payload = e.get("payload") or {}
            if e.get("event_type") == "tool_completed" and (payload.get("card") or {}).get("kind") == "chart":
                charts_found.append(payload["card"])
    for i,card in enumerate(charts_found):
        render_card(card,f"ev_{i}")

with tab_report:
    st.subheader("本会话报告与导出")
    task_ids = [m["task_id"] for m in SESSION.messages(CONV_ID) if m.get("task_id")]
    events = []
    for tid in task_ids:
        events.extend(store.task_events(tid))
    rows = [
        {
            "seq": e.get("seq"),
            "time": time.strftime("%H:%M:%S", time.localtime(e.get("ts", time.time()))),
            "agent": e.get("agent"),
            "event": e.get("event_type"),
            "elapsed_ms": e.get("elapsed_ms"),
            "args": json.dumps(e.get("args"), ensure_ascii=False) if e.get("args") else "",
            "result_preview": ((e.get("payload") or {}).get("result_preview") or "")[:400],
        }
        for e in events
        if e.get("event_type") not in ("answer_delta",)
    ]
    if rows:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: str(v).replace("\n", " ") for k, v in row.items()})
        st.download_button("下载本会话事件 CSV", buf.getvalue().encode("utf-8-sig"), file_name=f"events_{CONV_ID}.csv")
        st.dataframe(rows[::-1][:40], width="stretch", hide_index=True)
    else:
        st.caption("本会话还没有可导出的事件。")

    st.divider()
    answers = [m["content"] for m in SESSION.messages(CONV_ID) if m["role"] == "assistant"]
    if answers:
        st.download_button(
            "下载本会话回答（Markdown）",
            "\n\n---\n\n".join(answers).encode("utf-8"),
            file_name=f"answers_{CONV_ID}.md",
        )
    for path in sorted((ARTIFACTS/"reports"/CONV_ID).glob("*.md"),reverse=True):
        if path.resolve()!=path.absolute() or path.stat().st_nlink!=1:continue
        with st.expander(path.name):
            st.markdown(path.read_text("utf8"))
            st.download_button("下载报告",path.read_bytes(),file_name=path.name,key=str(path))
