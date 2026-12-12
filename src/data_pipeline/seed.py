"""数据来源：两份项目文档中的历史摘要 + 明确标注的教学示例。

重要：这里没有一条数据是本次实测的。所有数值都来自
`ZKML_完整项目方案.md` 的记录摘要，provenance_type 一律为 provided_summary。
未知字段（硬件型号、计时口径、commit、公开声明文本）保持 None，不补零。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from ..config import ROOT

DOC_PROJECT = "ZKML_完整项目方案.md"
DOC_DEMO = "ZKML_Demo_开发执行方案.md"


def doc_sha256(name: str) -> str:
    path = ROOT / name
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


SOURCES = [
    {
        "source_id": "src_doc_project",
        "path": DOC_PROJECT,
        "sha256": doc_sha256(DOC_PROJECT),
        "collected_at": "2026-12-12T00:20:00+08:00",
        "parser_version": "manual_transcription_v1",
        "provenance_type": "provided_summary",
        "note": "第3节「现有科研项目背景」中的三次实验摘要与完整图诊断",
    },
    {
        "source_id": "src_doc_demo",
        "path": DOC_DEMO,
        "sha256": doc_sha256(DOC_DEMO),
        "collected_at": "2026-12-12T00:20:00+08:00",
        "parser_version": "manual_transcription_v1",
        "provenance_type": "provided_summary",
        "note": "第4节案例A中的历史摘要种子表",
    },
]

# 两组数据条件不同，用 group_id 显式隔离，防止跨组比较。
EXPERIMENTS = [
    {
        "run_id": "bn254_gkr_median3",
        "group_id": "grp_bn254_compare",
        "model": "gpt2-120m",
        "protocol": "GKR",
        "field": "bn254",
        "hardware": None,
        "batch": None,
        "seq_len": 32,
        "commit": None,
        "statement": "GPT-2 基线证明，三次实验中位数（历史摘要）",
        "model_root_bound": None,
        "status": "reported_median_of_3",
        "source_id": "src_doc_project",
        "provenance_type": "provided_summary",
        "notes": "三次实验中位数；硬件、计时口径、commit 未记录。",
    },
    {
        "run_id": "bn254_jesseq_median3",
        "group_id": "grp_bn254_compare",
        "model": "gpt2-120m",
        "protocol": "JesseQ",
        "field": "bn254",
        "hardware": None,
        "batch": None,
        "seq_len": 32,
        "commit": None,
        "statement": "以 JesseQ 替换 48 个全连接证明，三次实验中位数（历史摘要）",
        "model_root_bound": None,
        "status": "reported_median_of_3",
        "source_id": "src_doc_project",
        "provenance_type": "provided_summary",
        "notes": "与 bn254_gkr_median3 属同一组对照；相关随机性准备成本是否计入未见记录。",
    },
    {
        "run_id": "fp61_fullgraph_diag",
        "group_id": "grp_fp61_fullgraph",
        "model": "gpt2-120m",
        "protocol": None,
        "field": "fp61",
        "hardware": "GPU(型号未记录)",
        "batch": 1,
        "seq_len": 32,
        "commit": None,
        "statement": "完整 W4A4 图端到端诊断，batch=1、32-token prefill、末位置 50257 logits（历史摘要）",
        "model_root_bound": False,
        "status": "reported_single_diagnostic",
        "source_id": "src_doc_project",
        "provenance_type": "provided_summary",
        "notes": "记录中 model_root_bound=false；阶段可能重叠，不可求和推断占比；不可与 BN254 组拼接比较。",
    },
]

# value/unit 原样转录；timing_scope 为 None 表示计时口径未核验。
STAGE_METRICS = [
    ("bn254_gkr_median3", "proof", 54.53, "s", "proof_phase", "src_doc_project"),
    ("bn254_gkr_median3", "wall", 129.29, "s", "end_to_end", "src_doc_project"),
    ("bn254_jesseq_median3", "proof", 81.79, "s", "proof_phase", "src_doc_project"),
    ("bn254_jesseq_median3", "wall", 1782.20, "s", "end_to_end", "src_doc_project"),
    ("fp61_fullgraph_diag", "prepare", 383.71, "s", None, "src_doc_project"),
    ("fp61_fullgraph_diag", "proof", 117.39, "s", None, "src_doc_project"),
    ("fp61_fullgraph_diag", "verifier", 812.96, "s", None, "src_doc_project"),
    ("fp61_fullgraph_diag", "wall", 1316.25, "s", None, "src_doc_project"),
    ("fp61_fullgraph_diag", "proof_message_size", 16.06, "GB", None, "src_doc_project"),
]

GROUP_NOTES = {
    "grp_bn254_compare": "同组对照：GKR 与 JesseQ 各取三次实验中位数，可比较但计时口径未核验。",
    "grp_fp61_fullgraph": "独立诊断：Fp61 GPU 完整 W4A4 图，阶段可能重叠，不与其他组比较。",
}

# 真实 149 节点图导出缺失，这里给出明确标注的简化教学图（节点指标为空）。
GRAPH_ID = "gpt2_w4a4_teaching_simplified"
GRAPH_PROVENANCE = "teaching_example"
GRAPH_NOTE = (
    "教学示意的 GPT-2 W4A4 前向计算图：1 个 embedding + 12 个结构相同的 Transformer 层"
    "（每层 10 个算子）+ 末层 LN + LM head。节点数为 123，不等于前期摘要记录的 149 节点；"
    "节点级证明方法与指标均为空，不代表真实导出图。"
)


def build_graph() -> tuple[list[tuple], list[tuple]]:
    nodes: list[tuple] = []
    edges: list[tuple] = []

    nodes.append((GRAPH_ID, "embedding", "token_embedding", "input_ids[1,32] -> hidden[1,32,768]", None))
    prev = "embedding"
    for layer in range(12):
        step_ops = [
            ("ln_1", "layernorm"),
            ("qkv_proj", "matmul_qkv"),
            ("attn_scores", "matmul_qk"),
            ("attn_softmax", "softmax"),
            ("attn_value", "matmul_av"),
            ("attn_out_proj", "matmul"),
            ("ln_2", "layernorm"),
            ("ffn_up", "matmul"),
            ("gelu", "gelu"),
            ("ffn_down", "matmul"),
        ]
        for short, op in step_ops:
            node_id = f"L{layer:02d}_{short}"
            nodes.append((GRAPH_ID, node_id, op, "hidden[1,32,768]", None))
            edges.append((GRAPH_ID, prev, node_id))
            prev = node_id

    for node_id, op, shape in (
        ("final_ln", "layernorm", "hidden[1,32,768]"),
        ("lm_head", "matmul", "logits[1,32,50257]"),
    ):
        nodes.append((GRAPH_ID, node_id, op, shape, None))
        edges.append((GRAPH_ID, prev, node_id))
        prev = node_id

    return nodes, edges
