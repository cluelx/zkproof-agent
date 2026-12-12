"""把工具的结构化返回压成界面卡片描述（纯函数，不依赖 Streamlit，可离线测试）。

原则：
- 卡片只做"显示层压缩"，不重算、不改写任何数值；
- 卡片必须带上数据来源，避免脱离证据看数；
- 截断只截行数，不截字段值，且显式告知"已截断"。
"""
from __future__ import annotations

from typing import Any

MAX_ROWS = 25


def _rows(items: list[dict], limit: int = MAX_ROWS) -> tuple[list[dict], bool]:
    return items[:limit], len(items) > limit


def build(tool: str, result: Any) -> dict[str, Any] | None:
    if not isinstance(result, dict):
        return None

    # 审批单是"待办"，不是异常：必须渲染成带按钮的卡片，不能降级为提示。
    if tool == "request_proof_approval" and result.get("approval_id"):
        return {
            "kind": "approval",
            "tool": tool,
            "approval_id": result.get("approval_id"),
            "title": "待批准的真实证明实验",
            "template": result.get("template"),
            "caption": result.get("next_step"),
        }

    # 证明返回用 PASS/FAIL/PROVER_FAILED 表达结果，这些是"正常返回"，不是异常，
    # 必须交给下面的 proof 分支渲染成卡片（失败也要展示 exit code）。
    status_gate = tool not in ("run_proof_demo", "get_proof_result")
    if status_gate and result.get("status") not in (None, "ok"):
        return {
            "kind": "notice",
            "tool": tool,
            "level": "warning" if result.get("status") != "no_match" else "info",
            "text": result.get("message") or result.get("error") or f"status={result.get('status')}",
        }

    if tool == "data_overview":
        rows = [{"表": k, "行数": v} for k, v in (result.get("table_rows") or {}).items()]
        return {
            "kind": "table",
            "tool": tool,
            "title": "本地分析库行数",
            "rows": rows,
            "caption": result.get("warning"),
        }

    if tool == "query_experiments":
        items = result.get("items") or []
        picked, cut = _rows(items)
        return {
            "kind": "table",
            "tool": tool,
            "title": f"实验记录（{result.get('count', len(items))} 条）",
            "columns": ["run_id", "protocol", "field", "model", "hardware"],
            "rows": picked,
            "truncated": cut,
            "caption": result.get("provenance"),
            "source": "experiments（provided_summary）",
        }

    if tool == "compare_experiments":
        items = result.get("items") or []
        ratios = {r["run_id"]: r.get("ratio_vs_base") for r in result.get("ratios") or []}
        rows = [
            {
                "run_id": i.get("run_id"),
                "数值": i.get("value"),
                "单位": i.get("unit"),
                "相对基线": ratios.get(i.get("run_id")),
                "组": i.get("group_id"),
            }
            for i in items
        ]
        return {
            "kind": "compare",
            "tool": tool,
            "title": f"{result.get('metric')} 对照",
            "rows": rows,
            "warnings": result.get("comparability_warnings") or [],
            "result_id": result.get("result_id"),
            "caption": result.get("note"),
        }

    if tool == "analyze_profile":
        run = result.get("run") or {}
        return {
            "kind": "table",
            "tool": tool,
            "title": f"{run.get('run_id')} 阶段指标",
            "columns": ["stage", "value", "unit", "timing_scope"],
            "rows": result.get("stage_metrics") or [],
            "missing": result.get("missing") or [],
            "caption": f"perf 事件数 {result.get('performance_event_count')}｜{result.get('guidance', '')}",
        }

    if tool == "analyze_graph":
        return {
            "kind": "table",
            "tool": tool,
            "title": f"{result.get('graph_id')}：节点 {result.get('node_count')} / 边 {result.get('edge_count')}",
            "columns": ["op", "count"],
            "rows": result.get("op_stats") or [],
            "warnings": result.get("caveats") or [],
            "result_id": result.get("result_id"),
        }

    if tool == "locate_ops":
        items = result.get("items") or []
        picked, cut = _rows(items, 12)
        return {
            "kind": "nodes",
            "tool": tool,
            "title": f"算子 '{result.get('query_op')}' 命中 {result.get('match_count')} 个节点",
            "rows": [
                {
                    "node_id": i["node_id"],
                    "layer": i["layer"],
                    "shape": i["shape"],
                    "上游": "、".join(i.get("upstream") or []) or "-",
                    "下游": "、".join(i.get("downstream") or []) or "-",
                }
                for i in picked
            ],
            "truncated": cut,
            "warnings": result.get("caveats") or [],
        }

    if tool == "query_hardware_metrics":
        rows = [
            {
                "run_id": i["run_id"],
                "hardware": i.get("hardware"),
                "protocol": i.get("protocol"),
                "field": i.get("field"),
                "perf_events": i.get("performance_event_count"),
            }
            for i in result.get("items") or []
        ]
        return {
            "kind": "hardware",
            "tool": tool,
            "title": "硬件 / GPU 数据可用性",
            "rows": rows,
            "missing": result.get("missing") or [],
            "caption": result.get("honest_summary"),
            "ok": result.get("kernel_level_data_available"),
        }

    if tool == "query_correctness_tests":
        items = result.get("items") or []
        picked, cut = _rows(items)
        return {
            "kind": "correctness",
            "tool": tool,
            "title": f"正确性 / 篡改检测（{result.get('count')} 条）",
            "columns": ["run_id", "test_id", "mutation", "expected", "actual", "verifier_exit", "verdict"],
            "rows": picked,
            "truncated": cut,
            "caption": result.get("provenance"),
        }

    if tool == "inspect_constraints":
        return {
            "kind": "table",
            "tool": tool,
            "title": f"{result.get('template_id')}：{len(result.get('constraints') or [])} 条约束",
            "columns": ["id", "expr", "field_form"],
            "rows": result.get("constraints") or [],
            "warnings": [result.get("r1cs_note") or ""] + (result.get("not_covered") or []),
            "provenance": "teaching_example",
        }

    if tool == "search_knowledge":
        return {
            "kind": "knowledge",
            "tool": tool,
            "title": f"知识库命中 {result.get('count')} 条",
            "rows": [
                {
                    "doc_id": i["doc_id"],
                    "类型": i["provenance_type"],
                    "位置": i.get("location"),
                    "片段": (i.get("snippet") or "").replace("<<", "**").replace(">>", "**")[:160],
                }
                for i in (result.get("items") or [])
            ],
        }

    if tool == "generate_chart":
        return {
            "kind": "chart",
            "tool": tool,
            "title": result.get("chart_id"),
            "chart": result,
        }

    if tool in ("run_proof_demo", "get_proof_result"):
        steps = [
            {
                "step": s.get("step"),
                "returncode": s.get("returncode"),
                "verdict": s.get("verdict") or ("OK" if s.get("returncode") == 0 else "FAIL"),
                "elapsed_ms": s.get("elapsed_ms"),
            }
            for s in result.get("steps") or []
        ]
        return {
            "kind": "proof",
            "tool": tool,
            "run_id": result.get("run_id"),
            "status": result.get("status"),
            "steps": steps,
            "public": result.get("public_signals"),
            "tampered": result.get("tampered_public_signals"),
            "artifacts_dir": result.get("artifacts_dir"),
            "caption": result.get("conclusion") or result.get("message"),
            "provenance": "real_local_groth16_run",
        }

    if tool == "list_proof_runs":
        return {
            "kind": "proof_list",
            "tool": tool,
            "title": "已保存的证明运行",
            "rows": result.get("items") or [],
        }

    if tool == "export_report":
        return {
            "kind": "report",
            "tool": tool,
            "title": "报告已导出",
            "path": result.get("path"),
            "report_id": result.get("report_id"),
            "chars": result.get("chars"),
        }

    if tool == "dispatch_subagent":
        return {
            "kind": "subagent",
            "tool": tool,
            "title": f"子 Agent（{result.get('role')}）",
            "child_task_id": result.get("child_task_id"),
            "summary": (result.get("summary") or "")[:1200],
            "status": result.get("status"),
        }

    return {
        "kind": "raw",
        "tool": tool,
        "keys": sorted(result.keys()),
        "preview": str(result)[:600],
    }
