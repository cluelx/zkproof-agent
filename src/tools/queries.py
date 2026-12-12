"""领域查询函数：确定性计算，不调用 LLM。

Agent 只负责选工具与解释结果；所有数字都从这里返回，可复算。
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

import duckdb

from ..config import ANALYTICS_DB, KNOWLEDGE_DB


def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(ANALYTICS_DB), read_only=True)


# ---------------------------------------------------------------- 知识检索

def search_knowledge(query: str, limit: int = 5) -> dict[str, Any]:
    """本地知识库检索。

    FTS5 用 trigram 分词（中文按 3 字符滑窗），整句 MATCH 会把长查询当短语而漏召回，
    因此先按词元切开，再对每个词元分别检索后合并打分；短词元退化为 LIKE。
    """
    import re

    limit = max(1, min(int(limit), 10))
    q = (query or "").strip()
    if not q:
        return {"status": "no_match", "message": "查询为空", "items": []}
    tokens = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{2,}", q)
    tokens = list(dict.fromkeys(tokens))[:8]
    con = sqlite3.connect(KNOWLEDGE_DB)
    con.row_factory = sqlite3.Row
    scores: dict[str, dict[str, Any]] = {}
    try:
        for token in tokens:
            try:
                if len(token) >= 3:
                    rows = con.execute(
                        "SELECT d.doc_id, d.title, d.source, d.provenance_type, d.location,"
                        " snippet(kb_fts, 1, '<<', '>>', '…', 22) AS snip, bm25(kb_fts) AS score"
                        " FROM kb_fts JOIN kb_document d ON d.rowid = kb_fts.rowid"
                        " WHERE kb_fts MATCH ? LIMIT 8",
                        (f'"{token}"',),
                    ).fetchall()
                else:
                    raise sqlite3.OperationalError("short token")
            except sqlite3.OperationalError:
                rows = con.execute(
                    "SELECT doc_id, title, source, provenance_type, location,"
                    " substr(body, 1, 240) AS snip, -5.0 AS score FROM kb_document"
                    " WHERE body LIKE ? OR title LIKE ? LIMIT 8",
                    (f"%{token}%", f"%{token}%"),
                ).fetchall()
            for row in rows:
                item = dict(row)
                entry = scores.setdefault(
                    item["doc_id"],
                    {"doc_id": item["doc_id"], "title": item["title"], "source": item["source"],
                     "provenance_type": item["provenance_type"], "location": item["location"],
                     "snippet": item["snip"], "score": 0.0, "matched_terms": []},
                )
                entry["score"] += -abs(float(item["score"])) - 1.0
                if token not in entry["matched_terms"]:
                    entry["matched_terms"].append(token)
    finally:
        con.close()

    items = sorted(scores.values(), key=lambda x: x["score"], reverse=True)[:limit]
    for item in items:
        item["score"] = round(item["score"], 4)
    if not items:
        return {
            "status": "no_match",
            "message": "知识库没有命中该查询。这不代表任务失败，可换术语或说明数据不足。",
            "coverage_hint": "本地知识库仅含两份项目文档与 6 条教学笔记，不含完整论文库。",
            "items": [],
        }
    return {"status": "ok", "query": q, "tokens": tokens, "count": len(items), "items": items}


# ---------------------------------------------------------------- 实验查询

EXP_COLUMNS = (
    "run_id, group_id, model, protocol, field, hardware, batch, seq_len, commit,"
    " statement, model_root_bound, status, source_id, provenance_type, notes"
)


def query_experiments(
    run_id: str | None = None,
    model: str | None = None,
    protocol: str | None = None,
    field: str | None = None,
    group_id: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    where, args = [], []
    for col, val in (("run_id", run_id), ("model", model), ("protocol", protocol), ("field", field), ("group_id", group_id)):
        if val:
            where.append(f"{col} = ?")
            args.append(val)
    sql = f"SELECT {EXP_COLUMNS} FROM experiments"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY run_id LIMIT {max(1, min(int(limit), 20))}"
    con = _con()
    try:
        rows = con.execute(sql, args).fetchall()
        cols = [d[0] for d in con.description]
    finally:
        con.close()
    items = [dict(zip(cols, r)) for r in rows]
    return {
        "status": "ok" if items else "no_match",
        "count": len(items),
        "items": items,
        "provenance": "全部为 provided_summary（项目文档历史摘要），非本次实测",
        "missing_fields": "hardware/commit/batch 等未记录字段为 null，未用 0 填充",
    }


def compare_experiments(run_ids: list[str], metric: str = "wall") -> dict[str, Any]:
    if not isinstance(run_ids, list) or len(run_ids) < 2:
        raise ValueError("run_ids 至少需要 2 个")
    if metric not in ("wall", "proof", "prepare", "verifier"):
        raise ValueError("metric 仅支持 wall/proof/prepare/verifier")
    con = _con()
    try:
        placeholders = ",".join("?" for _ in run_ids)
        rows = con.execute(
            f"SELECT e.run_id, e.group_id, e.protocol, e.field, e.hardware, e.provenance_type,"
            f" m.value, m.unit, m.timing_scope"
            f" FROM experiments e LEFT JOIN stage_metrics m"
            f" ON m.run_id = e.run_id AND m.stage = ? AND m.metric = 'elapsed'"
            f" WHERE e.run_id IN ({placeholders}) ORDER BY e.run_id",
            [metric, *run_ids],
        ).fetchall()
    finally:
        con.close()
    if not rows:
        return {"status": "no_match", "message": "没有匹配的实验记录"}
    items = [
        {
            "run_id": r[0],
            "group_id": r[1],
            "protocol": r[2],
            "field": r[3],
            "hardware": r[4],
            "provenance_type": r[5],
            "value": r[6],
            "unit": r[7],
            "timing_scope": r[8],
        }
        for r in rows
    ]
    base = next((i for i in items if i["value"] is not None), None)
    ratios = []
    if base and base["value"]:
        for item in items:
            if item["value"] is None:
                ratios.append({"run_id": item["run_id"], "ratio_vs_base": None, "note": "该指标缺失"})
            else:
                ratios.append(
                    {
                        "run_id": item["run_id"],
                        "ratio_vs_base": round(item["value"] / base["value"], 4),
                        "base_run_id": base["run_id"],
                        "absolute_diff": round(item["value"] - base["value"], 4),
                    }
                )

    warnings: list[str] = []
    groups = {i["group_id"] for i in items}
    if len(groups) > 1:
        warnings.append(f"跨组比较：涉及 {sorted(groups)}，实验条件不同，结论不可直接拼接。")
    if any(i["timing_scope"] is None for i in items):
        warnings.append("存在计时口径未核验的记录（timing_scope=null），比率只能作为量级参考。")
    if any(i["provenance_type"] == "provided_summary" for i in items):
        warnings.append("数据来自 provided_summary（历史摘要），不是本次实测，正式结论需回溯原始日志。")
    if len({i["field"] for i in items}) > 1:
        warnings.append("字段域不同（如 bn254 与 fp61），不得把其中一个的原因归给另一个。")
    return {
        "status": "ok",
        "metric": metric,
        "items": items,
        "ratios": ratios,
        "comparability_warnings": warnings,
        "note": "stage_metrics 的阶段耗时可能重叠，禁止求和推断各阶段占比。",
    }


def analyze_profile(run_id: str) -> dict[str, Any]:
    con = _con()
    try:
        exp = con.execute(f"SELECT {EXP_COLUMNS} FROM experiments WHERE run_id=?", [run_id]).fetchone()
        cols = [d[0] for d in con.description]
        metrics = con.execute(
            "SELECT stage, metric, value, unit, timing_scope, provenance_type FROM stage_metrics WHERE run_id=?"
            " ORDER BY value DESC",
            [run_id],
        ).fetchall()
        events = con.execute("SELECT COUNT(*) FROM performance_events WHERE run_id=?", [run_id]).fetchone()[0]
    finally:
        con.close()
    if not exp:
        return {"status": "no_match", "message": f"没有 run_id={run_id} 的记录"}
    record = dict(zip(cols, exp))
    metrics_list = [
        {"stage": m[0], "metric": m[1], "value": m[2], "unit": m[3], "timing_scope": m[4], "provenance_type": m[5]}
        for m in metrics
    ]
    missing = []
    if events == 0:
        missing.append("performance_events：无 Nsight 事件导出，无法绘制 kernel 级时间线")
    if record.get("hardware") is None:
        missing.append("hardware：硬件型号未记录")
    if any(m["timing_scope"] is None for m in metrics_list):
        missing.append("timing_scope：阶段计时口径未核验，阶段耗时可能重叠")
    return {
        "status": "ok",
        "run": record,
        "stage_metrics": metrics_list,
        "performance_event_count": events,
        "missing": missing,
        "guidance": "缺失项如实报告，不补造；kernel 级瓶颈假设需真实事件支持。",
    }


def analyze_graph(graph_id: str = "gpt2_w4a4_teaching_simplified", group_by: str = "op") -> dict[str, Any]:
    con = _con()
    try:
        nodes = con.execute(
            "SELECT node_id, op, shape, proof_method, provenance_type FROM graph_nodes WHERE graph_id=? ORDER BY node_id",
            [graph_id],
        ).fetchall()
        edges = con.execute("SELECT src, dst FROM graph_edges WHERE graph_id=?", [graph_id]).fetchall()
        meta = con.execute("SELECT DISTINCT provenance_type FROM graph_nodes WHERE graph_id=?", [graph_id]).fetchone()
    finally:
        con.close()
    if not nodes:
        return {"status": "no_match", "message": f"没有 graph_id={graph_id} 的图数据"}
    provenance = meta[0] if meta else None
    counter = Counter(n[1] for n in nodes)
    stats = [{"op": op, "count": c} for op, c in counter.most_common()]
    return {
        "status": "ok",
        "graph_id": graph_id,
        "provenance_type": provenance,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "op_stats": stats if group_by == "op" else None,
        "nodes": [
            {"node_id": n[0], "op": n[1], "shape": n[2], "proof_method": n[3], "metrics": None}
            for n in nodes
        ],
        "edges": [{"src": e[0], "dst": e[1]} for e in edges],
        "caveats": [
            "这是教学示意简化图（teaching_example），节点数 123 ≠ 记录中的 149。",
            "节点级证明方法与指标为空，未导出真实约束与 perf 数据。",
            "图结构只用于讲解「计算图与算子的依赖关系」，不支撑性能结论。",
        ],
    }


def locate_ops(graph_id: str = "gpt2_w4a4_teaching_simplified", op: str = "", limit: int = 12) -> dict[str, Any]:
    """按算子名定位计算图节点，并给出每个节点的上下游邻居。

    回答"X 在计算图哪里"必须靠这个工具，不能靠整图列表让模型自己数。
    """
    limit = max(1, min(int(limit), 30))
    pattern = f"%{(op or '').strip().lower()}%"
    con = _con()
    try:
        rows = con.execute(
            "SELECT node_id, op, shape, proof_method, provenance_type FROM graph_nodes"
            " WHERE graph_id=? AND lower(op) LIKE ? ORDER BY node_id LIMIT ?",
            [graph_id, pattern, limit],
        ).fetchall()
        if not rows:
            available = [r[0] for r in con.execute(
                "SELECT op, COUNT(*) FROM graph_nodes WHERE graph_id=? GROUP BY 1 ORDER BY 2 DESC", [graph_id]
            ).fetchall()]
            return {
                "status": "no_match",
                "graph_id": graph_id,
                "query_op": op,
                "message": f"图中没有 op 匹配 '{op}' 的节点",
                "available_ops": available,
            }
        node_ids = [r[0] for r in rows]
        placeholders = ",".join("?" for _ in node_ids)
        out_edges = con.execute(
            f"SELECT src, dst FROM graph_edges WHERE graph_id=? AND src IN ({placeholders})", [graph_id, *node_ids]
        ).fetchall()
        in_edges = con.execute(
            f"SELECT src, dst FROM graph_edges WHERE graph_id=? AND dst IN ({placeholders})", [graph_id, *node_ids]
        ).fetchall()
        total = con.execute(
            "SELECT COUNT(*) FROM graph_nodes WHERE graph_id=? AND lower(op) LIKE ?", [graph_id, pattern]
        ).fetchone()[0]
    finally:
        con.close()

    def layer_of(node_id: str) -> str:
        return node_id.split("_", 1)[0] if node_id.startswith("L") else "embedding/output"

    items = []
    for node_id, node_op, shape, method, prov in rows:
        items.append(
            {
                "node_id": node_id,
                "op": node_op,
                "layer": layer_of(node_id),
                "shape": shape,
                "proof_method": method,
                "provenance_type": prov,
                "upstream": sorted({e[0] for e in in_edges if e[1] == node_id}),
                "downstream": sorted({e[1] for e in out_edges if e[0] == node_id}),
            }
        )
    return {
        "status": "ok",
        "graph_id": graph_id,
        "query_op": op,
        "match_count": total,
        "returned": len(items),
        "items": items,
        "provenance_type": items[0]["provenance_type"],
        "caveats": [
            "这是教学示意简化图（teaching_example），节点无真实 perf/约束指标。",
            "节点 id 的 Lxx 前缀是层号，不等于 GPT-2 的真实层序推理结果。",
        ],
    }


def query_hardware_metrics(run_id: str | None = None) -> dict[str, Any]:
    """硬件/GPU 维度查询：如实说明有哪些、缺哪些，不猜测型号。"""
    where, args = ("WHERE run_id = ?", [run_id]) if run_id else ("", [])
    con = _con()
    try:
        rows = con.execute(
            f"SELECT run_id, model, protocol, field, hardware, group_id, provenance_type FROM experiments {where}"
            " ORDER BY run_id",
            args,
        ).fetchall()
        out = []
        for r in rows:
            events = con.execute(
                "SELECT COUNT(*), COUNT(DISTINCT category) FROM performance_events WHERE run_id=?", [r[0]]
            ).fetchone()
            metrics = con.execute(
                "SELECT stage, metric, value, unit FROM stage_metrics WHERE run_id=? ORDER BY value DESC", [r[0]]
            ).fetchall()
            out.append(
                {
                    "run_id": r[0],
                    "model": r[1],
                    "protocol": r[2],
                    "field": r[3],
                    "hardware": r[4],
                    "group_id": r[5],
                    "provenance_type": r[6],
                    "performance_event_count": events[0],
                    "event_categories": events[1],
                    "stage_metrics": [
                        {"stage": m[0], "metric": m[1], "value": m[2], "unit": m[3]} for m in metrics
                    ],
                }
            )
    finally:
        con.close()
    if not out:
        return {"status": "no_match", "message": f"没有 run_id={run_id} 的硬件记录"}
    total_events = sum(i["performance_event_count"] for i in out)
    return {
        "status": "ok",
        "hardware_available": [i["run_id"] for i in out if i["hardware"]],
        "kernel_level_data_available": total_events > 0,
        "performance_event_total": total_events,
        "items": out,
        "honest_summary": (
            "只有 stage 级耗时，没有任何 kernel/GPU 事件（Nsight 未导出），"
            "因此无法回答 SM 占用、显存带宽、kernel 级热点这类问题。"
            if total_events == 0
            else f"存在 {total_events} 条 perf 事件，可做 kernel 级分析。"
        ),
        "missing": [
            "GPU 型号未记录（hardware 仅写作 GPU(型号未记录)）",
            "无 Nsight / CUPTI 导出，无 kernel 级时间线",
            "无显存占用、SM 利用率、带宽指标",
        ]
        if total_events == 0
        else [],
        "note": "硬件字段缺失时保持 null，不用 0 或默认型号填充。",
    }


def query_correctness_tests(run_id: str | None = None, limit: int = 20) -> dict[str, Any]:
    """读取正确性/篡改检测结果（真实证明运行写入，非人工编造）。"""
    con = _con()
    try:
        sql = "SELECT run_id, test_id, mutation, expected, actual, verifier_exit, source_id, created_at FROM correctness_tests"
        args: list[Any] = []
        if run_id:
            sql += " WHERE run_id = ?"
            args.append(run_id)
        sql += " ORDER BY created_at DESC, test_id LIMIT ?"
        args.append(max(1, min(int(limit), 50)))
        rows = con.execute(sql, args).fetchall()
    finally:
        con.close()
    items = [
        {
            "run_id": r[0], "test_id": r[1], "mutation": r[2], "expected": r[3],
            "actual": r[4], "verifier_exit": r[5], "source_id": r[6], "created_at": r[7],
            "verdict": "PASS" if r[3] == r[4] else "FAIL",
        }
        for r in rows
    ]
    return {
        "status": "ok" if items else "no_match",
        "count": len(items),
        "items": items,
        "provenance": "由 src_local_proof_run 写入：判定来自 snarkjs 进程退出码，不是模型判断。",
        "note": "expected=期望，actual=验证器实际结论；两者不一致才是异常。",
    }


def data_overview() -> dict[str, Any]:
    con = _con()
    try:
        out = {}
        for t in ("sources", "experiments", "stage_metrics", "graph_nodes", "graph_edges", "performance_events", "correctness_tests"):
            out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        prov = con.execute("SELECT provenance_type, COUNT(*) FROM experiments GROUP BY 1").fetchall()
    finally:
        con.close()
    return {
        "status": "ok",
        "table_rows": out,
        "experiment_provenance": {p: c for p, c in prov},
        "warning": "experiments 全部为 provided_summary；correctness_tests 由真实证明运行写入。",
    }
