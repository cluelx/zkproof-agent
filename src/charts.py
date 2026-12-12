"""图表生成：只用已查询到的数据，不重新取数，不编造点。"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

import plotly.graph_objects as go

from .config import ARTIFACTS
from . import store


def _write(fig: go.Figure, name: str) -> Path:
    out_dir = ARTIFACTS / "charts"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.html"
    fig.write_html(str(path), include_plotlyjs="cdn")
    return path


def compare_bar(result_id: str) -> dict[str, Any]:
    item = store.get_result(result_id)
    payload = item["payload"]
    rows = [r for r in payload.get("items", []) if r.get("value") is not None]
    if not rows:
        raise ValueError("该结果没有可绘制的数值")
    labels = [r["run_id"] for r in rows]
    values = [r["value"] for r in rows]
    unit = rows[0].get("unit") or ""
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=values,
            marker_color=["#c0392b" if v == max(values) else "#7f8c8d" for v in values],
            text=[f"{v:g}{unit}" for v in values],
            textposition="outside",
        )
    )
    fig.update_layout(
        title=f"{payload.get('metric', 'metric')} 对照（单位 {unit}）",
        yaxis_title=f"{payload.get('metric')} / {unit}",
        template="plotly_white",
        height=420,
        margin=dict(l=60, r=30, t=60, b=60),
    )
    name = f"compare_{result_id}"
    path = _write(fig, name)
    return {
        "status": "ok",
        "chart_id": name,
        "html_path": str(path),
        "figure_json": json.loads(fig.to_json()),
        "data_source_result_id": result_id,
        "rows": [{"run_id": r["run_id"], "value": r["value"], "unit": unit} for r in rows],
        "caveat": "图表仅重绘已查询数值；跨组数据拼接会让图形误导，本图未做任何合并。",
    }


def stage_bar(result_id: str) -> dict[str, Any]:
    item = store.get_result(result_id)
    payload = item["payload"]
    metrics = payload.get("stage_metrics") or []
    rows = [m for m in metrics if (m.get("unit") or "") == "s"]
    if not rows:
        raise ValueError("该运行没有以秒为单位的阶段指标")
    labels = [f"{m['stage']}" for m in rows]
    values = [m["value"] for m in rows]
    fig = go.Figure(go.Bar(x=labels, y=values, text=[f"{v:g}s" for v in values], textposition="outside", marker_color="#2c3e50"))
    fig.update_layout(
        title=f"run={payload.get('run', {}).get('run_id', '')} 阶段耗时（口径未核验，阶段可能重叠）",
        yaxis_title="秒",
        template="plotly_white",
        height=400,
    )
    name = f"stage_{result_id}"
    path = _write(fig, name)
    return {
        "status": "ok",
        "chart_id": name,
        "html_path": str(path),
        "figure_json": json.loads(fig.to_json()),
        "rows": [{"stage": m["stage"], "value": m["value"]} for m in rows],
        "caveat": "阶段耗时可能重叠，不能据此计算占比或求和。",
    }


def graph_view(result_id: str) -> dict[str, Any]:
    item = store.get_result(result_id)
    payload = item["payload"]
    nodes = payload.get("nodes") or []
    edges = payload.get("edges") or []
    if not nodes:
        raise ValueError("该结果没有图节点")

    # 分层布局：按节点 id 中的层号排列，避免引入额外布局依赖。
    def layer_of(node_id: str) -> int:
        if node_id.startswith("L"):
            try:
                return int(node_id[1:3]) + 1
            except ValueError:
                return 0
        return 0 if node_id == "embedding" else 13

    xs, ys, texts = [], [], []
    index = {n["node_id"]: i for i, n in enumerate(nodes)}
    per_layer_count: dict[int, int] = {}
    positions: dict[str, tuple[float, float]] = {}
    for node in nodes:
        layer = layer_of(node["node_id"])
        idx = per_layer_count.get(layer, 0)
        per_layer_count[layer] = idx + 1
        positions[node["node_id"]] = (layer, -idx)
    for node in nodes:
        x, y = positions[node["node_id"]]
        xs.append(x)
        ys.append(y)
        texts.append(f"{node['node_id']}<br>{node['op']}")

    edge_x, edge_y = [], []
    for e in edges:
        if e["src"] not in positions or e["dst"] not in positions:
            continue
        x0, y0 = positions[e["src"]]
        x1, y1 = positions[e["dst"]]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=edge_x, y=edge_y, mode="lines", line=dict(color="#bdc3c7", width=1), hoverinfo="none"))
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="markers",
            marker=dict(size=9, color="#2980b9"),
            text=texts,
            hoverinfo="text",
        )
    )
    fig.update_layout(
        title=f"{payload.get('graph_id')}（教学示意，节点 {len(nodes)}）",
        template="plotly_white",
        height=460,
        xaxis=dict(title="层", showgrid=False, zeroline=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        showlegend=False,
    )
    name = f"graph_{result_id}"
    path = _write(fig, name)
    return {
        "status": "ok",
        "chart_id": name,
        "html_path": str(path),
        "figure_json": json.loads(fig.to_json()),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "caveat": "教学示意结构图；节点无真实 perf 指标，节点数 123 ≠ 记录中的 149。",
    }


BUILDERS = {"compare_bar": compare_bar, "stage_bar": stage_bar, "graph_view": graph_view}


def generate(chart_type: str, result_id: str) -> dict[str, Any]:
    if chart_type not in BUILDERS:
        raise ValueError(f"chart_type 只支持 {list(BUILDERS)}")
    out = BUILDERS[chart_type](result_id)
    out["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return out
