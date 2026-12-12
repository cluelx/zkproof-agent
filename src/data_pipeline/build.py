"""构建分析库（DuckDB + Parquet）与知识库（SQLite FTS5）。

可重复执行：每次重建表并按稳定 ID 去重，不追加重复行。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import duckdb

from ..config import ANALYTICS_DB, KNOWLEDGE_DB, PARQUET_DIR, ROOT, ensure_dirs
from . import seed

TEACHING_NOTES = [
    (
        "note_gkr",
        "GKR 协议是什么",
        "GKR 是面向分层算术电路的证明协议：电路按层组织，Prover 逐层对每层的求和检查作出响应，"
        "Verifier 通过少量随机挑战把整层检查归约到下一层，最终只需检查少量输入。"
        "它不揭示每一层的中间值，证明规模与电路深度呈次线性关系。"
        "注意：GKR 证明的是「该分层计算被正确执行」，不等于模型准确率高，也不等于所有安全属性被覆盖。",
    ),
    (
        "note_vole",
        "VOLE 与 JesseQ 在本项目中的角色",
        "VOLE（向量不经意线性评估）提供相关随机性这一密码学原语，可用于矩阵认证类协议。"
        "本项目把 JesseQ 用于矩阵认证相关研究，具体实现细节以代码与论文为准，本 Demo 不做协议级推断。"
        "工程上要区分「证明计算本身」与「相关随机性准备」两类成本：前者降低不代表端到端变快。",
    ),
    (
        "note_r1cs",
        "约束与 R1CS：为什么需要中间信号",
        "把计算转成有限域约束时，常见写法是 t=a+b、y=t*c，对应 t-a-b=0、y-t*c=0。"
        "R1CS 只接受二次约束，因此「两个乘积再相加」（如 a*b + c*d）不能写成一条约束，"
        "必须引入中间信号 t1=a*b、t2=c*d，再 c_out=t1+t2。教学电路 matmul2.circom 正是这样拆的。",
    ),
    (
        "note_w4a4",
        "W4A4 量化的边界",
        "W4A4 指权重与激活都量化到 4 位。实际缩放因子、舍入方式、累加位宽与范围约束必须按项目实现核对。"
        "如果电路里没有加入整数范围约束，只能声称「有限域上的关系成立」，不能声称等价于整数矩阵乘法的正确性。",
    ),
    (
        "note_prover_verifier",
        "Prover / Verifier 与公开声明",
        "Prover 使用见证生成证明，Verifier 检查证明是否满足公开声明。验证通过只说明「在该声明下证明有效」。"
        "篡改检测之所以有效，是因为被改动的是 Verifier 实际读取的公开信号；只改界面数据不构成篡改测试。"
        "程序崩溃、超时、环境失败都不能算作「篡改被拒绝」。",
    ),
    (
        "note_graph_vs_circuit",
        "计算图不是证明电路",
        "模型计算图描述的是前向推理中张量与算子的依赖关系（不是反向传播图，也不是服务器架构图）。"
        "证明电路是把算子翻译成有限域约束后的产物。不同算子可以使用不同证明协议，"
        "因此不一定存在一张单一的完整算术电路。",
    ),
]


def _chunk_markdown(path: Path, chunk_chars: int = 900) -> list[tuple[str, str, str]]:
    """按 ## 标题切分，过长再按段落切。返回 (title, body, location)。"""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    sections: list[tuple[str, list[str], int]] = []
    title, buf, start = path.stem, [], 1
    for idx, line in enumerate(lines, start=1):
        if line.startswith("## "):
            if buf:
                sections.append((title, buf, start))
            title, buf, start = line[3:].strip(), [], idx
        buf.append(line)
    if buf:
        sections.append((title, buf, start))

    chunks: list[tuple[str, str, str]] = []
    for title, buf, start in sections:
        body = "\n".join(buf).strip()
        if not body:
            continue
        for part_start in range(0, len(body), chunk_chars):
            part = body[part_start : part_start + chunk_chars]
            location = f"{path.name}:L{start}+{part_start}"
            chunks.append((title, part, location))
    return chunks


def build_knowledge() -> dict:
    ensure_dirs()
    con = sqlite3.connect(KNOWLEDGE_DB)
    con.executescript(
        """
        DROP TABLE IF EXISTS kb_document;
        DROP TABLE IF EXISTS kb_fts;
        CREATE TABLE kb_document (
            rowid INTEGER PRIMARY KEY,
            doc_id TEXT UNIQUE,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            source TEXT NOT NULL,
            provenance_type TEXT NOT NULL,
            location TEXT
        );
        CREATE VIRTUAL TABLE kb_fts USING fts5(title, body, tokenize='trigram');
        """
    )
    rows: list[tuple] = []
    for name in (seed.DOC_PROJECT, seed.DOC_DEMO):
        path = ROOT / name
        if not path.exists():
            continue
        for title, body, location in _chunk_markdown(path):
            rows.append((f"{path.name}:{location}", title, body, path.name, "local_project_doc", location))
    for doc_id, title, body in TEACHING_NOTES:
        rows.append((doc_id, title, body, "教学笔记（本 Demo 作者撰写）", "teaching_note", None))

    with con:
        for doc_id, title, body, source, prov, location in rows:
            con.execute(
                "INSERT INTO kb_document(doc_id,title,body,source,provenance_type,location) VALUES(?,?,?,?,?,?)",
                (doc_id, title, body, source, prov, location),
            )
            con.execute(
                "INSERT INTO kb_fts(rowid,title,body) VALUES((SELECT rowid FROM kb_document WHERE doc_id=?),?,?)",
                (doc_id, title, body),
            )
    total = con.execute("SELECT COUNT(*) FROM kb_document").fetchone()[0]
    con.close()
    return {"documents": total}


def build_analytics() -> dict:
    ensure_dirs()
    if ANALYTICS_DB.exists():
        ANALYTICS_DB.unlink()
    con = duckdb.connect(str(ANALYTICS_DB))
    con.execute(
        """
        CREATE TABLE sources (
            source_id VARCHAR PRIMARY KEY, path VARCHAR, sha256 VARCHAR, collected_at VARCHAR,
            parser_version VARCHAR, provenance_type VARCHAR, note VARCHAR
        );
        CREATE TABLE experiments (
            run_id VARCHAR PRIMARY KEY, group_id VARCHAR, model VARCHAR, protocol VARCHAR, field VARCHAR,
            hardware VARCHAR, batch INTEGER, seq_len INTEGER, commit VARCHAR, statement VARCHAR,
            model_root_bound BOOLEAN, status VARCHAR, source_id VARCHAR, provenance_type VARCHAR, notes VARCHAR
        );
        CREATE TABLE stage_metrics (
            run_id VARCHAR, stage VARCHAR, metric VARCHAR, value DOUBLE, unit VARCHAR,
            timing_scope VARCHAR, source_id VARCHAR, provenance_type VARCHAR
        );
        CREATE TABLE graph_nodes (
            graph_id VARCHAR, node_id VARCHAR, op VARCHAR, shape VARCHAR, proof_method VARCHAR,
            source_id VARCHAR, provenance_type VARCHAR
        );
        CREATE TABLE graph_edges (graph_id VARCHAR, src VARCHAR, dst VARCHAR);
        CREATE TABLE performance_events (
            run_id VARCHAR, event_id VARCHAR, device VARCHAR, category VARCHAR, name VARCHAR,
            start_ns BIGINT, duration_ns BIGINT, node_id VARCHAR, source_id VARCHAR
        );
        CREATE TABLE correctness_tests (
            run_id VARCHAR, test_id VARCHAR, mutation VARCHAR, expected VARCHAR, actual VARCHAR,
            verifier_exit INTEGER, source_id VARCHAR, created_at VARCHAR
        );
        CREATE TABLE group_notes (group_id VARCHAR PRIMARY KEY, note VARCHAR);
        """
    )
    con.executemany(
        "INSERT INTO sources VALUES(?,?,?,?,?,?,?)",
        [(s["source_id"], s["path"], s["sha256"], s["collected_at"], s["parser_version"], s["provenance_type"], s["note"]) for s in seed.SOURCES],
    )
    con.executemany(
        "INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                e["run_id"], e["group_id"], e["model"], e["protocol"], e["field"], e["hardware"], e["batch"],
                e["seq_len"], e["commit"], e["statement"], e["model_root_bound"], e["status"], e["source_id"],
                e["provenance_type"], e["notes"],
            )
            for e in seed.EXPERIMENTS
        ],
    )
    con.executemany(
        "INSERT INTO stage_metrics VALUES(?,?,?,?,?,?,?,?)",
        [
            (
                run_id,
                stage,
                "elapsed" if unit == "s" else "size",
                value,
                unit,
                scope,
                source_id,
                "provided_summary",
            )
            for run_id, stage, value, unit, scope, source_id in seed.STAGE_METRICS
        ],
    )
    nodes, edges = seed.build_graph()
    con.executemany(
        "INSERT INTO graph_nodes VALUES(?,?,?,?,?,?,?)",
        [(g, n, op, shape, pm, "src_doc_project", seed.GRAPH_PROVENANCE) for g, n, op, shape, pm in nodes],
    )
    con.executemany("INSERT INTO graph_edges VALUES(?,?,?)", edges)
    con.executemany("INSERT INTO group_notes VALUES(?,?)", list(seed.GROUP_NOTES.items()))

    # 同时导出 Parquet，作为"列式存储"环节的真实产物。
    for table in ("sources", "experiments", "stage_metrics", "graph_nodes", "graph_edges", "correctness_tests"):
        con.execute(f"COPY {table} TO '{(PARQUET_DIR / (table + '.parquet')).as_posix()}' (FORMAT PARQUET)")
    stats = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("sources", "experiments", "stage_metrics", "graph_nodes", "graph_edges")}
    con.close()
    return stats


def main() -> None:
    print("knowledge:", build_knowledge())
    print("analytics:", build_analytics())


if __name__ == "__main__":
    main()
