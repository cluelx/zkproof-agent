"""不消耗模型额度的离线测试。

运行：
    python -m tests.run_offline_tests
全部通过返回 0；任何失败返回 1，并打印 FAIL 明细。
"""
from __future__ import annotations

import asyncio
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb  # noqa: E402

from src import charts, store, ui_cards  # noqa: E402
from src.config import ANALYTICS_DB  # noqa: E402
from src.data_pipeline import build, seed  # noqa: E402
from src.proof_runner import snarkjs_runner as R  # noqa: E402
from src.tools import queries  # noqa: E402
from src.tools.definitions import Recorder, build_server  # noqa: E402
from src.agent_backend import CodeBuddyBackend, TaskResult  # noqa: E402
from src.chat import ChatSession  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str):
    def deco(fn):
        try:
            detail = fn()
            RESULTS.append((name, True, detail or ""))
        except Exception as exc:  # noqa: BLE001
            RESULTS.append((name, False, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}"))
        return fn

    return deco


# ---------------------------------------------------------------- 数据层

def test_schema_and_provenance():
    con = duckdb.connect(str(ANALYTICS_DB), read_only=True)
    try:
        rows = con.execute("SELECT run_id, provenance_type, hardware, commit FROM experiments ORDER BY run_id").fetchall()
        assert len(rows) == 3, f"experiments 应为 3 行，实际 {len(rows)}"
        assert all(r[1] == "provided_summary" for r in rows), "experiments 必须全部标记 provided_summary"
        assert any(r[2] is None for r in rows), "未记录的 hardware 必须是 NULL，不能被补成值"
        assert any(r[3] is None for r in rows), "未记录的 commit 必须是 NULL"
        metrics = con.execute("SELECT stage, metric, value, unit FROM stage_metrics").fetchall()
        assert len(metrics) == 9, f"stage_metrics 应为 9 行，实际 {len(metrics)}"
        units = {m[3] for m in metrics}
        assert units == {"s", "GB"}, f"单位集合异常: {units}"
        graph = con.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
        prov = con.execute("SELECT DISTINCT provenance_type FROM graph_nodes").fetchone()[0]
        assert graph == 123 and prov == "teaching_example", "教学图必须标注 teaching_example 且节点为 123"
    finally:
        con.close()
    return "3 实验 / 9 指标 / 123 教学节点，NULL 未被填充"


def test_parquet_matches_duckdb():
    parquet = Path(str(ANALYTICS_DB).replace("zkml.duckdb", "parquet/experiments.parquet"))
    assert parquet.exists(), f"缺少 parquet 产物: {parquet}"
    con = duckdb.connect()
    try:
        n = con.execute(f"SELECT COUNT(*) FROM read_parquet('{parquet.as_posix()}')").fetchone()[0]
    finally:
        con.close()
    assert n == 3, f"parquet 行数 {n} 与 duckdb 不一致"
    return "parquet 与 duckdb 行数一致（3）"


def test_compare_ratios():
    out = queries.compare_experiments(["bn254_gkr_median3", "bn254_jesseq_median3"], "wall")
    values = {i["run_id"]: i["value"] for i in out["items"]}
    assert abs(values["bn254_gkr_median3"] - 129.29) < 1e-6
    assert abs(values["bn254_jesseq_median3"] - 1782.20) < 1e-6
    ratio = {r["run_id"]: r["ratio_vs_base"] for r in out["ratios"]}
    assert abs(ratio["bn254_jesseq_median3"] - 13.7840) < 1e-3, f"wall 比率异常: {ratio}"
    proof = queries.compare_experiments(["bn254_gkr_median3", "bn254_jesseq_median3"], "proof")
    pratio = {r["run_id"]: r["ratio_vs_base"] for r in proof["ratios"]}
    assert abs(pratio["bn254_jesseq_median3"] - 1.4999) < 1e-3, f"proof 比率异常: {pratio}"
    assert any("provided_summary" in w for w in out["comparability_warnings"]), "必须给出数据来源警告"
    return "wall 13.78× / proof 1.50× 可复算"


def test_cross_group_warning():
    out = queries.compare_experiments(["bn254_gkr_median3", "fp61_fullgraph_diag"], "wall")
    assert any("跨组比较" in w for w in out["comparability_warnings"]), "跨组比较必须被警告"
    assert any("bn254" in w and "fp61" in w for w in out["comparability_warnings"]), "必须指出字段域不同"
    return "跨组比较被显式警告"


def test_profile_missing_events():
    out = queries.analyze_profile("fp61_fullgraph_diag")
    assert out["performance_event_count"] == 0
    assert any("Nsight" in m for m in out["missing"]), "必须说明缺少 Nsight 事件"
    assert out["run"]["model_root_bound"] is False
    return "缺失项如实报告，model_root_bound=false 保留"


def test_knowledge_retrieval():
    hit = queries.search_knowledge("R1CS 二次约束 matmul", 3)
    assert hit["status"] == "ok" and hit["items"], "知识检索应有命中"
    miss = queries.search_knowledge("完全不存在的术语xyzzy", 3)
    assert miss["status"] == "no_match" and "不代表任务失败" in miss["message"]
    return f"命中 {len(hit['items'])} 条；空结果给出非失败提示"


def test_chart_from_query():
    out = queries.compare_experiments(["bn254_gkr_median3", "bn254_jesseq_median3"], "wall")
    rid = store.save_result("compare", out)
    chart = charts.generate("compare_bar", rid)
    rows = {r["run_id"]: r["value"] for r in chart["rows"]}
    assert rows["bn254_jesseq_median3"] == 1782.20, "图表数值必须与查询结果一致"
    assert Path(chart["html_path"]).exists(), "图表 HTML 未落盘"
    return f"图表数据与查询一致，产物 {Path(chart['html_path']).name}"


# ---------------------------------------------------------------- 工具与审批

def test_tool_argument_validation():
    store.init_db()
    rec = Recorder("t_unit", "main")
    server, names = build_server(rec, allow_proof=True)
    tools = server["server"].tools

    async def run_case():
        bad_unknown = await _call(tools, "query_experiments", {"foo": 1})
        bad_missing = await _call(tools, "get_proof_result", {})
        ok = await _call(tools, "data_overview", {})
        return bad_unknown, bad_missing, ok

    async def _call(tools, name, args):
        fn = tools[name]["handler"] if isinstance(tools[name], dict) else tools[name].handler
        return await fn(args)

    bad_unknown, bad_missing, ok = asyncio.run(run_case())
    assert bad_unknown.get("isError") is True and "不支持的参数" in bad_unknown["content"][0]["text"]
    assert bad_missing.get("isError") is True and "缺少必填参数" in bad_missing["content"][0]["text"]
    assert "content" in ok and "table_rows" in ok["content"][0]["text"]
    return "未知参数/缺参被拒，正常调用通过"


def test_proof_without_approval_rejected():
    try:
        R.run_proof_demo("apv_不存在")
    except KeyError as exc:
        assert "审批不存在" in str(exc)
        return "无审批单执行被拒绝（KeyError）"
    except PermissionError as exc:
        return f"无审批单执行被拒绝（{exc}）"
    raise AssertionError("未审批的实验竟然执行了")


def test_proof_approval_binding():
    apv = store.create_approval("matmul2_bn254_groth16", R.template_params())
    # 未批准（pending）时模型不可执行 —— 这是"模型自我授权"的堵口
    try:
        store.consume_approval(apv["approval_id"], "matmul2_bn254_groth16", R.template_params())
        raise AssertionError("pending 审批竟然可以执行")
    except PermissionError as exc:
        assert "尚未获得用户批准" in str(exc)
    store.approve_approval(apv["approval_id"])
    try:
        store.consume_approval(apv["approval_id"], "其他模板", R.template_params())
        raise AssertionError("模板不匹配却通过了")
    except PermissionError:
        pass
    wrong_params = R.template_params()
    wrong_params["a"] = [[9, 9], [9, 9]]
    try:
        store.consume_approval(apv["approval_id"], "matmul2_bn254_groth16", wrong_params)
        raise AssertionError("参数被篡改却通过了")
    except PermissionError:
        pass
    item = store.consume_approval(apv["approval_id"], "matmul2_bn254_groth16", R.template_params())
    assert item["status"] == "approved"
    try:
        store.consume_approval(apv["approval_id"], "matmul2_bn254_groth16", R.template_params())
        raise AssertionError("审批被重复消费")
    except PermissionError:
        pass
    return "pending 不可执行；批准后模板/参数绑定与单次消费均生效"


def test_real_proof_and_tamper():
    apv = store.create_approval("matmul2_bn254_groth16", R.template_params())
    store.approve_approval(apv["approval_id"])
    payload = R.run_proof_demo(apv["approval_id"])
    assert payload["status"] == "PASS", f"证明实验未通过: {payload['status']}"
    assert payload["public_signals"] == ["19", "22", "43", "50"]
    steps = {s["step"]: s for s in payload["steps"]}
    assert steps["verify_normal"]["verdict"] == "ACCEPT" and steps["verify_normal"]["returncode"] == 0
    assert steps["verify_tampered"]["verdict"] == "REJECT" and steps["verify_tampered"]["returncode"] == 1
    assert steps["verify_tampered"]["mutated_from"] == "19" and steps["verify_tampered"]["mutated_to"] == "20"
    for name in ("proof.json", "public.json", "public_tampered.json", "verification_key.json"):
        assert (Path(payload["artifacts_dir"]) / name).exists(), f"缺少产物 {name}"
    return f"run={payload['run_id']} ACCEPT→REJECT，产物齐全"


def test_duplicate_proof_run_blocked():
    apv = store.create_approval("matmul2_bn254_groth16", R.template_params())
    store.approve_approval(apv["approval_id"])
    R.run_proof_demo(apv["approval_id"])
    try:
        R.run_proof_demo(apv["approval_id"])
    except PermissionError:
        return "同一审批单无法二次执行"
    raise AssertionError("审批被重复使用")



# ---------------------------------------------------------------- 第二阶段：工具注册与权限

TOOL_EXPECTED = {
    "data_overview", "search_knowledge", "query_experiments", "compare_experiments",
    "analyze_profile", "analyze_graph", "locate_ops", "query_hardware_metrics",
    "query_correctness_tests", "list_proof_runs", "inspect_constraints", "generate_chart",
    "request_proof_approval", "run_proof_demo", "get_proof_result", "export_report",
    "dispatch_subagent",
}


def test_tool_registry_complete():
    store.init_db()
    server, names = build_server(Recorder("t_reg", "main"), allow_proof=True, dispatch=lambda role, task: None)
    tools = server["server"].tools
    short = {n.rsplit("__", 1)[-1] for n in names}
    missing = TOOL_EXPECTED - short
    assert not missing, f"缺少工具: {sorted(missing)}"
    for name in short:
        t = tools[name]
        assert t.description and len(t.description) >= 20, f"{name} 描述过短"
        schema = t.input_schema  # ToolInputSchema 对象，不是 dict
        assert schema.type == "object", f"{name} schema 不是 object"
        props = set((schema.properties or {}).keys())
        req = set(schema.required or [])
        assert req <= props, f"{name} required 不在 properties: {req - props}"
    return f"{len(short)} 个工具，描述与参数 schema 齐备"


def test_role_tool_whitelist():
    from src import agents

    pool = [f"mcp__zkml-research__{n}" for n in
            ("data_overview", "run_proof_demo", "export_report", "locate_ops", "get_proof_result", "search_knowledge")]
    main = agents.tools_for_role("main", pool)
    lit = agents.tools_for_role("literature", pool)
    perf = agents.tools_for_role("performance", pool)
    assert any(n.endswith("run_proof_demo") for n in main), "主 Agent 应能用 run_proof_demo"
    assert not any(n.endswith("run_proof_demo") for n in lit), "文献子 Agent 不应见到证明执行工具"
    assert not any(n.endswith("run_proof_demo") for n in perf), "性能子 Agent 不应见到证明执行工具"
    assert any(n.endswith("locate_ops") for n in perf), "性能子 Agent 应能定位算子"
    bad = [n for n in main + lit + perf if any(k in n.lower() for k in ("bash", "__write", "__edit", "webfetch", "__read"))]
    assert not bad, f"白名单里出现危险工具: {bad}"
    return "角色 MCP 白名单分离，原生权限另测"


def test_denied_tools_explicit():
    from src.agent_backend import DENIED_TOOLS

    for bad in ("Bash", "PowerShell", "Agent", "WebFetch", "NotebookEdit"):
        assert bad in DENIED_TOOLS, f"{bad} 未显式否决"
    return f"{len(DENIED_TOOLS)} 个能力被显式否决"


def test_locate_ops_gelu():
    out = queries.locate_ops(op="gelu")
    assert out["status"] == "ok", out
    assert out["match_count"] == 12, f"gelu 节点数应为 12，实际 {out['match_count']}"
    first = out["items"][0]
    assert first["layer"].startswith("L") or first["layer"] == "embedding/output"
    assert isinstance(first["upstream"], list) and isinstance(first["downstream"], list)
    missing = queries.locate_ops(op="不存在的算子")
    assert missing["status"] == "no_match" and missing["available_ops"]
    return "gelu 定位到 12 个节点并给出上下游客；未知算子返回可用算子表"


def test_hardware_metrics_honest():
    out = queries.query_hardware_metrics()
    assert out["status"] == "ok"
    assert out["kernel_level_data_available"] is False, "当前没有 kernel 级数据，不能谎称有"
    assert out["performance_event_total"] == 0
    assert any("Nsight" in m for m in out["missing"])
    assert any(i["hardware"] for i in out["items"]), "fp61 组应记录 GPU(型号未记录)"
    return "如实返回「无 kernel 级数据」，并列出缺失项"


def test_correctness_tests_query():
    latest = store.list_proof_runs(1)
    assert latest, "应有真实证明运行记录"
    out = queries.query_correctness_tests(latest[0]["run_id"])
    assert out["status"] == "ok" and out["items"]
    verdicts = {i["test_id"]: i["verdict"] for i in out["items"]}
    assert verdicts.get("normal_accept") == "PASS"
    assert verdicts.get("tamper_c00") == "PASS"
    return f"真实运行 {latest[0]['run_id']} 的 2 条检测记录可查"


def test_proof_list_tool():
    store.init_db()
    server, _ = build_server(Recorder("t_list", "main"), allow_proof=False)
    tool = server["server"].tools["list_proof_runs"]
    out = asyncio.run(tool.handler({"limit": 3}))
    payload = json.loads(out["content"][0]["text"])
    assert payload["status"] == "ok" and payload["items"]
    assert payload["items"][0]["run_id"].startswith("proof_")
    return f"list_proof_runs 返回 {payload['count']} 条真实运行"


def test_ui_cards_do_not_recompute():
    out = queries.compare_experiments(["bn254_gkr_median3", "bn254_jesseq_median3"], "wall")
    card = ui_cards.build("compare_experiments", out)
    assert card["kind"] == "compare"
    values = {r["run_id"]: r["数值"] for r in card["rows"]}
    assert values["bn254_jesseq_median3"] == 1782.2, "卡片不得改写数值"
    notice = ui_cards.build("locate_ops", {"status": "no_match", "message": "没有", "available_ops": ["gelu"]})
    assert notice["kind"] == "notice"
    return "卡片数值与工具返回一致；no_match 降级为提示卡"


def test_sdk_options_wiring():
    """无模型调用：拦截 SDK query，检查实际传给 CLI 的权限与会话参数。"""
    import codebuddy_agent_sdk as sdk

    captured = []

    async def fake_query(prompt=None, options=None, **kwargs):
        captured.append((prompt, options))
        yield sdk.StreamEvent(uuid="u1", session_id="sid_capture", event={"delta": {"type": "text_delta", "text": "hi"}})
        yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                                num_turns=1, session_id="sid_capture")

    original = sdk.query
    sdk.query = fake_query
    try:
        backend = CodeBuddyBackend(model="deepseek-v4.1-flash")
        r1 = asyncio.run(backend.run("第一问"))
        r2 = asyncio.run(backend.run("第二问", resume="sid_capture"))
    finally:
        sdk.query = original

    o1, o2 = captured[0][1], captured[1][1]
    assert o1.persist_session is True, "会话必须持久化，否则无法 resume"
    assert set(o1.tools) == {"Write","Edit","Read","Glob","Grep","WebSearch"}
    assert "Bash" in o1.disallowed_tools and "PreToolUse" in o1.hooks
    assert set(o1.tools) <= set(o1.allowed_tools) and any(t.startswith("mcp__zkml-research__") for t in o1.allowed_tools)
    assert o2.resume == "sid_capture", "第二轮必须带上 resume"
    assert r1.session_id == "sid_capture" and r2.session_reused is True
    return f"persist=True｜内置工具 6 个｜allowed={len(o1.allowed_tools)}｜第二轮 resume 生效"


class _FakeBackend:
    calls: list[dict] = []

    def __init__(self, model=None, on_event=None, budget=None):
        self.on_event = on_event

    async def run(self, prompt, *, role="main", task_id=None, allow_proof=False, resume=None, history=None, persist=True):
        _FakeBackend.calls.append({"prompt": prompt, "resume": resume, "history": len(history or []), "allow_proof": allow_proof})
        sid = resume or "sess_fake_1"
        return TaskResult(task_id="task_fake", status="ok", text=f"echo:{prompt[:16]}", model="m",
                          role=role, budget={"tool_calls": 0}, session_id=sid, session_reused=bool(resume))


def test_chat_session_plumbing():
    _FakeBackend.calls = []
    store.init_db()
    session = ChatSession(backend_factory=_FakeBackend)
    conv = session.create("测试会话")
    r1 = asyncio.run(session.send(conv["conv_id"], "第一个问题"))
    r2 = asyncio.run(session.send(conv["conv_id"], "刚才那个实验呢"))
    assert r1.session_id == "sess_fake_1"
    assert _FakeBackend.calls[0]["resume"] is None, "首轮不应带 resume"
    assert _FakeBackend.calls[1]["resume"] == "sess_fake_1", "第二轮应继承 session"
    stored = store.get_conversation(conv["conv_id"])
    assert stored["session_id"] == "sess_fake_1", "session_id 必须落库"
    msgs = store.list_messages(conv["conv_id"])
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert store.get_conversation(conv["conv_id"])["title"] == "第一个问题"
    # 清掉本次测试写入的会话，避免污染演示库
    import sqlite3
    con = sqlite3.connect("data/processed/agent.db")
    con.execute("DELETE FROM messages WHERE conv_id=?", (conv["conv_id"],))
    con.execute("DELETE FROM conversations WHERE conv_id=?", (conv["conv_id"],))
    con.commit()
    con.close()
    return "首轮无 resume → 次轮继承；session_id 落库；消息成对保存（测试会话已清理）"


def test_approval_requires_human_click():
    store.init_db()
    apv = store.create_approval("matmul2_bn254_groth16", R.template_params())
    try:
        R.run_proof_demo(apv["approval_id"])
        raise AssertionError("模型在 pending 状态下执行了实验")
    except PermissionError as exc:
        assert "尚未获得用户批准" in str(exc)
    store.approve_approval(apv["approval_id"])
    assert store.get_approval(apv["approval_id"])["status"] == "approved"
    return "pending 不可执行 → 人工批准后状态变为 approved"


def main() -> int:
    tests = [
        test_schema_and_provenance,
        test_parquet_matches_duckdb,
        test_compare_ratios,
        test_cross_group_warning,
        test_profile_missing_events,
        test_knowledge_retrieval,
        test_chart_from_query,
        test_tool_argument_validation,
        test_proof_without_approval_rejected,
        test_proof_approval_binding,
        test_real_proof_and_tamper,
        test_duplicate_proof_run_blocked,
        test_tool_registry_complete,
        test_role_tool_whitelist,
        test_denied_tools_explicit,
        test_locate_ops_gelu,
        test_hardware_metrics_honest,
        test_correctness_tests_query,
        test_proof_list_tool,
        test_ui_cards_do_not_recompute,
        test_sdk_options_wiring,
        test_chat_session_plumbing,
        test_approval_requires_human_click,
    ]
    for fn in tests:
        check(fn.__name__)(fn)
    width = max(len(n) for n, _, _ in RESULTS)
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail.splitlines()[0][:110] if detail else ''}")
        if not ok:
            print(detail)
    failures = [r for r in RESULTS if not r[1]]
    print(f"\n合计 {len(RESULTS)} 项，通过 {len(RESULTS) - len(failures)}，失败 {len(failures)}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())

