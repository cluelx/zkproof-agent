"""把领域函数包装成 SDK 进程内 MCP 工具。

三个统一职责：参数校验、事件记录、大结果截断存盘。
注册方式直接复用 chess-coach 的 @tool + create_sdk_mcp_server 通路。
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .. import charts, store, ui_cards
from ..config import ARTIFACTS, MAX_TOOL_CALLS, TOOL_OUTPUT_LIMIT
from ..proof_runner import snarkjs_runner
from . import queries

SERVER_NAME = "zkml-research"


class Recorder:
    """事件记录器：写库 + 推送到 UI 队列。"""

    def __init__(self, task_id: str, agent: str, on_event: Callable[[dict], None] | None = None):
        self.task_id = task_id
        self.agent = agent
        self.on_event = on_event
        self.tool_calls = 0
        self.model_turns = 0
        self.budget_hit: str | None = None

    def log(self, event_type: str, agent: str | None = None, transient: bool = False, **fields: Any) -> dict[str, Any]:
        agent = agent or self.agent
        # 流式增量不落库：只推给 UI，避免事件表被 token 级 delta 淹没。
        seq = None if transient else store.log_event(self.task_id, agent, event_type, **fields)
        item = {"seq": seq, "task_id": self.task_id, "agent": agent, "event_type": event_type, "ts": time.time(), **fields}
        if self.on_event:
            try:
                self.on_event(item)
            except Exception:
                pass
        return item


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def build_server(rec: Recorder, *, allow_proof: bool, parent_task_id: str | None = None, dispatch=None, root=None):
    from codebuddy_agent_sdk import create_sdk_mcp_server, tool

    registered: list[Any] = []
    names: list[str] = []

    def add(name: str, description: str, properties: dict, required: list[str], handler: Callable[[dict], Any]):
        if root is not None and name not in {"resource_search","resource_fetch","reference_code","run_code","research_method","run_metrics","export_report","historical_summary"}:
            return
        schema = _schema(properties, required)

        @tool(name, description, schema)
        async def wrapped(args):
            call_id = uuid.uuid4().hex[:10]
            start = time.monotonic()
            rec.log("tool_started", tool_call_id=call_id, args=args, payload={"tool": name})
            limit=getattr(rec,"limit",MAX_TOOL_CALLS)
            if rec.tool_calls >= limit:
                rec.budget_hit = "tool_budget"
                rec.log("tool_blocked", tool_call_id=call_id, status="budget", payload={"tool": name, "limit": limit})
                return {
                    "isError": True,
                    "content": [{"type": "text", "text": json.dumps({"status": "budget_exhausted", "message": f"工具调用已达上限 {limit} 次，请基于已有证据作答。"}, ensure_ascii=False)}],
                }
            try:
                if not isinstance(args, dict):
                    raise ValueError("工具参数必须是对象")
                unknown = set(args) - set(properties)
                if unknown:
                    raise ValueError(f"不支持的参数: {sorted(unknown)}")
                missing = [k for k in required if k not in args]
                if missing:
                    raise ValueError(f"缺少必填参数: {missing}")
                rec.tool_calls += 1
                result = handler(args)
                if asyncio.iscoroutine(result):
                    result = await result
                elif getattr(result, "__await__", None) is not None:
                    result = await result
                payload_text = json.dumps(result, ensure_ascii=False)
                # 卡片在截断前生成：截断只影响给模型的文本，不影响界面展示的真实结构。
                card = ui_cards.build(name, result) if name not in {"resource_fetch", "resource_search", "reference_code"} else None
                if len(payload_text) > TOOL_OUTPUT_LIMIT:
                    result_id, nbytes = store.save_payload(payload_text, task_id=rec.task_id)
                    result = {
                        "status": "detail_available",
                        "result_id": result_id,
                        "total_bytes": nbytes,
                        "message": "完整结果已落盘，模型只保留摘要；统计未被截断。",
                        "summary": {k: result[k] for k in ("status", "count", "node_count", "run_id") if isinstance(result, dict) and k in result},
                    }
                    payload_text = json.dumps(result, ensure_ascii=False)
                elapsed = round((time.monotonic() - start) * 1000)
                preview = {"tool": name, "result_preview": payload_text[:1200], "card": card}
                if name == "generate_chart":
                    preview["chart"] = result  # UI 需要完整 figure，不受预览截断影响
                failed = name == "run_code" and result.get("exit_code", 0) != 0
                if failed:
                    preview["error"] = result.get("log") or f"exit {result['exit_code']}"
                rec.log("tool_failed" if failed else "tool_completed", tool_call_id=call_id,
                        status="error" if failed else "ok", elapsed_ms=elapsed, payload=preview)
                return {"content": [{"type": "text", "text": payload_text}]}
            except Exception as exc:  # noqa: BLE001
                elapsed = round((time.monotonic() - start) * 1000)
                rec.log("tool_failed", tool_call_id=call_id, status="error", elapsed_ms=elapsed, payload={"tool": name, "error": f"{type(exc).__name__}: {exc}"[:600], "args": args})
                return {
                    "isError": True,
                    "content": [{"type": "text", "text": json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"[:500]}, ensure_ascii=False)}],
                }

        registered.append(wrapped)
        names.append(f"mcp__{SERVER_NAME}__{name}")
        return wrapped

    # ---------------- 只读数据工具 ----------------
    add(
        "data_overview",
        "查看本地分析库各表行数与数据来源构成。返回 table_rows/experiment_provenance/warning。"
        "回答任何统计问题前先调用，避免凭空假设数据规模。",
        {},
        [],
        lambda a: queries.data_overview(),
    )
    add(
        "search_knowledge",
        "在本地知识库（两份项目文档 + 教学笔记）中做检索，返回 doc_id/provenance_type/location/snippet。"
        "不是在线论文检索；查不到时返回 no_match 与覆盖范围说明，这不代表任务失败。",
        {"query": {"type": "string", "maxLength": 200}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}},
        ["query"],
        lambda a: queries.search_knowledge(a["query"], a.get("limit", 5)),
    )
    add(
        "query_experiments",
        "按 run_id/model/protocol/field/group_id 查询实验记录。返回 items/provenance/missing_fields。"
        "未记录字段为 null，不是 0。",
        {
            "run_id": {"type": "string", "maxLength": 60},
            "model": {"type": "string", "maxLength": 40},
            "protocol": {"type": "string", "maxLength": 40},
            "field": {"type": "string", "maxLength": 20},
            "group_id": {"type": "string", "maxLength": 60},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        [],
        lambda a: queries.query_experiments(
            run_id=a.get("run_id"), model=a.get("model"), protocol=a.get("protocol"),
            field=a.get("field"), group_id=a.get("group_id"), limit=a.get("limit", 10),
        ),
    )

    def _compare(a):
        out = queries.compare_experiments(a["run_ids"], a.get("metric", "wall"))
        out["result_id"] = store.save_result("compare", out, task_id=rec.task_id)
        return out

    add(
        "compare_experiments",
        "对多个 run 的同一指标做对照，返回 items/ratios/comparability_warnings 并保存 result_id。"
        "跨组比较、计时口径缺失、provided_summary 数据都会被显式警告 —— 必须转述这些警告。",
        {"run_ids": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 5}, "metric": {"type": "string", "enum": ["wall", "proof", "prepare", "verifier"]}},
        ["run_ids"],
        _compare,
    )

    def _profile(a):
        out = queries.analyze_profile(a["run_id"])
        out["result_id"] = store.save_result("profile", out, task_id=rec.task_id)
        return out

    add(
        "analyze_profile",
        "读取某次运行的阶段指标与缺失项。返回 run/stage_metrics/performance_event_count/missing。"
        "没有 Nsight 事件时明确说明无法画时间线。",
        {"run_id": {"type": "string", "maxLength": 60}},
        ["run_id"],
        _profile,
    )

    def _graph(a):
        out = queries.analyze_graph(a.get("graph_id", "gpt2_w4a4_teaching_simplified"), a.get("group_by", "op"))
        out["result_id"] = store.save_result("graph", out, task_id=rec.task_id)
        return out

    add(
        "analyze_graph",
        "读取计算图的节点/边与算子统计。返回 node_count/edge_count/op_stats/nodes/edges/caveats。"
        "当前仅有人工标注的教学示意简化图，节点指标为空 —— 不要用它推断真实性能。",
        {"graph_id": {"type": "string", "maxLength": 80}, "group_by": {"type": "string", "enum": ["op", "layer"]}},
        [],
        _graph,
    )

    add(
        "locate_ops",
        "按算子名（如 gelu / layernorm / matmul / softmax）定位计算图节点，返回每个节点的 layer、shape、"
        "upstream/downstream 邻居，以及全图可用算子列表。回答「某个算子在计算图哪里」必须用它。",
        {
            "graph_id": {"type": "string", "maxLength": 80},
            "op": {"type": "string", "maxLength": 40},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
        },
        ["op"],
        lambda a: queries.locate_ops(a.get("graph_id", "gpt2_w4a4_teaching_simplified"), a["op"], a.get("limit", 12)),
    )

    add(
        "query_hardware_metrics",
        "查询硬件/GPU 相关数据：hardware 字段、perf 事件数、各 run 的阶段耗时。"
        "会如实说明「有哪些、缺哪些」（例如无 Nsight 导出、GPU 型号未记录），不猜测型号。",
        {"run_id": {"type": "string", "maxLength": 60}},
        [],
        lambda a: queries.query_hardware_metrics(a.get("run_id")),
    )

    add(
        "inspect_constraints",
        "查看教学电路 matmul2 的约束拆解（含 R1CS 二次约束限制说明）。教学示例，不代表 GPT-2 真实约束。",
        {"template_id": {"type": "string", "maxLength": 60}},
        [],
        lambda a: _constraints(a.get("template_id", "matmul2_bn254_groth16")),
    )

    def _chart(a):
        return charts.generate(a["chart_type"], a["result_id"])

    add(
        "generate_chart",
        "用已有查询结果 result_id 生成图表（compare_bar 对照柱状图 / stage_bar 阶段耗时 / graph_view 计算图）。不重新取数。",
        {"chart_type": {"type": "string", "enum": ["compare_bar", "stage_bar", "graph_view"]}, "result_id": {"type": "string", "maxLength": 40}},
        ["chart_type", "result_id"],
        _chart,
    )

    # ---------------- 证明类工具 ----------------
    def _request_approval(a):
        template_id = a.get("template_id", "matmul2_bn254_groth16")
        params = snarkjs_runner.template_params(template_id)
        apv = store.create_approval(template_id, params, task_id=rec.task_id)
        template = snarkjs_runner.TEMPLATES[template_id]
        rec.log(
            "approval_requested",
            payload={"approval_id": apv["approval_id"], "template_id": template_id, "params": params, "reason": a.get("reason", "")},
        )
        return {
            "status": "awaiting_user_approval",
            "approval_id": apv["approval_id"],
            "template": {k: template[k] for k in ("title", "field", "protocol", "a", "b", "c", "limitations")},
            "next_step": (
                "已创建待批准审批单。必须等用户在界面上点击「批准」，批准后你才能调用 run_proof_demo；"
                "在此之前不得声称实验已执行，也不得自行执行。"
            ),
        }

    add(
        "request_proof_approval",
        "为固定教学模板（2x2 matmul + groth16）创建一次性审批单，交给用户确认。"
        "此工具不会运行证明；返回 approval_id 与待批准状态。",
        {"template_id": {"type": "string", "maxLength": 60}, "reason": {"type": "string", "maxLength": 300}},
        [],
        _request_approval,
    )

    if allow_proof:
        async def _run_proof(a):
            return await asyncio.to_thread(
                snarkjs_runner.run_proof_demo,
                a["approval_id"],
                task_id=parent_task_id or rec.task_id,
                template_id=a.get("template_id", "matmul2_bn254_groth16"),
            )

        add(
            "run_proof_demo",
            "使用**已获用户批准**的 approval_id 执行真实 groth16 证明 + 正常验证 + 篡改公开信号再验证。"
            "返回 run_id/status/steps（各步 returncode 与耗时）/public_signals。"
            "审批为 pending 或已消费时会被后端拒绝（PermissionError），这是预期行为，不要重试。",
            {"approval_id": {"type": "string", "maxLength": 40}, "template_id": {"type": "string", "maxLength": 60}},
            ["approval_id"],
            _run_proof,
        )

    add(
        "get_proof_result",
        "按 run_id 读取已保存的真实证明运行结果（含各步骤退出码、耗时、产物路径）。",
        {"run_id": {"type": "string", "maxLength": 40}},
        ["run_id"],
        lambda a: snarkjs_runner.get_proof_result(a["run_id"]),
    )

    def _proof_list(a):
        runs = store.list_proof_runs(a.get("limit", 5))
        return {
            "status": "ok" if runs else "no_match",
            "count": len(runs),
            "items": [
                {
                    "run_id": r["run_id"],
                    "status": r["status"],
                    "template_id": r["template_id"],
                    "created_at": r["payload"].get("created_at"),
                    "public_signals": r["payload"].get("public_signals"),
                }
                for r in runs
            ],
            "note": "用户说「上一个实验/刚才的证明」时，先用它拿到 run_id，再 get_proof_result 取细节。",
        }

    add(
        "list_proof_runs",
        "列出最近的真实证明运行（按时间倒序），返回 run_id/status/公开信号。"
        "用户提到「上一个实验」「刚才的证明」但没给 run_id 时，先调用它。",
        {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
        [],
        _proof_list,
    )

    add(
        "query_correctness_tests",
        "读取正确性/篡改检测结果表（真实证明运行写入）。返回 mutation/expected/actual/verifier_exit/verdict。",
        {"run_id": {"type": "string", "maxLength": 40}, "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
        [],
        lambda a: queries.query_correctness_tests(a.get("run_id"), a.get("limit", 20)),
    )

    # ---------------- 报告 ----------------
    def _report(a):
        title = a.get("title", "zkml-demo-report")
        md = a["markdown"]
        out_dir = ARTIFACTS / "reports" / (root.name if root else "legacy")
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.md"
        path.write_text(md, encoding="utf-8")
        report_id = store.save_report(rec.task_id, title, md)
        return {"status": "ok", "report_id": report_id, "path": str(path), "chars": len(md)}

    add(
        "export_report",
        "把结论、证据引用与局限导出为 Markdown 报告文件（返回 report_id/path）。必须包含数据来源与未完成项。",
        {"title": {"type": "string", "maxLength": 120}, "markdown": {"type": "string", "maxLength": 20000}},
        ["markdown"],
        _report,
    )

    if dispatch is not None:
        async def _dispatch(a):
            return await dispatch(a["role"], a["task"])

        add(
            "dispatch_subagent",
            "调度专业子 Agent（literature/performance/experiment）。子 Agent 是独立 SDK 会话，有自己的工具白名单与事件流，"
            "返回 status/child_task_id/summary。按需使用：自己能查清的问题不必调度。",
            {"role": {"type": "string", "enum": ["literature", "performance", "experiment"]}, "task": {"type": "string", "maxLength": 800}},
            ["role", "task"],
            _dispatch,
        )

    if root is not None:
        from ..workspace import reference, run_code
        from ..resources import Resources
        resources = Resources(root, rec)
        string = {"type":"string"}
        add("resource_search", "公开检索 openalex/arxiv/iacr/github/hf/zenodo，work 查元数据和引用、citing 查被引（query 用 W 数字 ID）。",
            {"source":{"type":"string","enum":["openalex","arxiv","iacr","github","hf","zenodo","work","citing"]},
             "query":string,"limit":{"type":"integer","minimum":1,"maximum":5},"refresh":{"type":"boolean"}},
            ["source","query"],lambda a:asyncio.to_thread(resources.search,**a))
        add("resource_fetch", "归档白名单公开 HTTPS 网页、论文、代码包或数据集，find 定位正文或源码，PDF从page起最多查25页，ZIP 用 member 读源码，PDF 按 page 从 1 读取，offset 为字符偏移，超限请等待人工审批，绝不执行。",
            {"url":string,"find":string,"member":string,"page":{"type":"integer","minimum":1},"offset":{"type":"integer","minimum":0},
             "license_info":string,"approval_id":string,"refresh":{"type":"boolean"}},
            ["url"],lambda a:asyncio.to_thread(resources.fetch,**a))
        add("reference_code", "只读参考项目。默认列文件，目录加 query 搜代码，文件路径按行读，offset 从零开始。",
            {"path":string,"query":string,"offset":{"type":"integer","minimum":0}}, [], lambda a:reference(**a))
        from ..demo import skill,metrics,SKILLS
        add("research_method","按任务加载受控研究方法，先阅读该项再执行，不加载全局配置。",{"name":{"type":"string","enum":list(SKILLS)}},["name"],lambda a:skill(a["name"]))
        add("run_metrics","当前会话真实步骤耗时及退出状态，经 Parquet 查询，导出 metrics.csv 可作为 run_code 的 files 输入。",{},[],lambda a:metrics(root.name))
        if getattr(rec,"historical",False):
            add("historical_summary","仅明确指定的历史摘要，非本次实测，禁止跨组拼接。",{},[],lambda a:queries.query_experiments())
        add("run_code", "申请审查工作区入口 file 与附加 files，批准后传原参数及 approval_id。main.circom 自动加入 reference.py 和 input.json 运行真实 Groth16 正负例。",
            {"file":string,"files":{"type":"array","items":string},"approval_id":string}, ["file"], lambda a:asyncio.to_thread(run_code,root,rec,**a))

    server = create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0", tools=registered)
    return server, names


def _constraints(template_id: str) -> dict[str, Any]:
    template = snarkjs_runner.TEMPLATES.get(template_id)
    if not template:
        raise ValueError(f"未知模板: {template_id}")
    constraints = [
        {"id": "t0", "expr": "t0 = a00*b00", "field_form": "t0 - a00*b00 = 0"},
        {"id": "t1", "expr": "t1 = a01*b10", "field_form": "t1 - a01*b10 = 0"},
        {"id": "c0", "expr": "C00 = t0 + t1", "field_form": "C00 - t0 - t1 = 0"},
        {"id": "t2", "expr": "t2 = a00*b01", "field_form": "t2 - a00*b01 = 0"},
        {"id": "t3", "expr": "t3 = a01*b11", "field_form": "t3 - a01*b11 = 0"},
        {"id": "c1", "expr": "C01 = t2 + t3", "field_form": "C01 - t2 - t3 = 0"},
        {"id": "t4", "expr": "t4 = a10*b00", "field_form": "t4 - a10*b00 = 0"},
        {"id": "t5", "expr": "t5 = a11*b10", "field_form": "t5 - a11*b10 = 0"},
        {"id": "c2", "expr": "C10 = t4 + t5", "field_form": "C10 - t4 - t5 = 0"},
        {"id": "t6", "expr": "t6 = a10*b01", "field_form": "t6 - a10*b01 = 0"},
        {"id": "t7", "expr": "t7 = a11*b11", "field_form": "t7 - a11*b11 = 0"},
        {"id": "c3", "expr": "C11 = t6 + t7", "field_form": "C11 - t6 - t7 = 0"},
    ]
    return {
        "status": "ok",
        "template_id": template_id,
        "provenance_type": "teaching_example",
        "field": template["field"],
        "protocol": template["protocol"],
        "public_signals": template["public_signals"],
        "private_witness": template["private"],
        "constraints": constraints,
        "r1cs_note": "R1CS 只接受二次约束：a*b + c*d 必须拆成两条乘法约束加一条加法约束，所以引入 t0…t7。",
        "coverage_note": "共 12 条约束覆盖 4 个输出；顺序与 matmul2.circom 一致，可用 sym 文件复核。",
        "not_covered": [
            "未加整数范围约束，只声明 BN254 有限域关系成立。",
            "未绑定任何模型权重或秘密矩阵身份；示例数值本身公开。",
            "与 GPT-2 完整推理图的约束规模无关。",
        ],
    }
