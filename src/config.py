"""全局路径与运行参数。所有可调项集中在此，便于演示时说明成本控制。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
ARTIFACTS = ROOT / "artifacts"
DOCS = ROOT / "docs"
PROOF_DIR = ROOT / "tools_proof" / "work"
NODE_MODULES_BIN = ROOT / "tools_proof" / "node_modules" / ".bin"

AGENT_DB = DATA_PROCESSED / "agent.db"
KNOWLEDGE_DB = DATA_PROCESSED / "knowledge.db"
ANALYTICS_DB = DATA_PROCESSED / "zkml.duckdb"
PARQUET_DIR = DATA_PROCESSED / "parquet"

# 模型与服务：默认与本机 CodeBuddy 配置一致，可用环境变量覆盖，不写死收费模型。
MODEL = os.environ.get("ZKML_MODEL", "deepseek-v4.1-flash")
REQUEST_TIMEOUT_S = int(os.environ.get("ZKML_TIMEOUT_S", "180"))

# 预算：应用层计数，用于避免单次演示成本失控。
MAX_MODEL_TURNS = 10
MAX_TOOL_CALLS = 16
MAX_SUBAGENTS = 2
MAX_RETRY = 1
TOOL_OUTPUT_LIMIT = 12_000  # 字符；超出写盘并返回引用


def ensure_dirs() -> None:
    for path in (DATA_RAW, DATA_PROCESSED, ARTIFACTS, PARQUET_DIR):
        path.mkdir(parents=True, exist_ok=True)
