"""事件、任务、审批与结果存储（SQLite, WAL）。

设计要点：
1. 每个工具调用都落一条 event，UI 与报告只引用这里的真实记录。
2. 大结果不塞进事件，写 payloads 表并返回 result_id，模型只拿到摘要与引用。
3. 审批在后端校验（单次消费、参数绑定），不依赖提示词自律。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from .config import AGENT_DB, ensure_dirs

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL,
    model TEXT,
    created_at REAL NOT NULL,
    finished_at REAL,
    result_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    event_type TEXT NOT NULL,
    tool_call_id TEXT,
    args_json TEXT,
    status TEXT,
    elapsed_ms INTEGER,
    result_ref TEXT,
    payload_json TEXT,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, seq);
CREATE TABLE IF NOT EXISTS payloads (
    result_id TEXT PRIMARY KEY,
    task_id TEXT,
    content TEXT NOT NULL,
    nbytes INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    result_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    task_id TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    task_id TEXT,
    template_id TEXT NOT NULL,
    params_json TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL,
    used_at REAL
);
CREATE TABLE IF NOT EXISTS proof_runs (
    run_id TEXT PRIMARY KEY,
    task_id TEXT,
    approval_id TEXT,
    template_id TEXT,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    task_id TEXT,
    title TEXT,
    content_md TEXT,
    created_at REAL NOT NULL
);
-- 会话：session_id 是 SDK CLI 的真实会话标识，后续轮用 --resume 继承上下文。
CREATE TABLE IF NOT EXISTS conversations (
    conv_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    session_id TEXT,
    model TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    msg_id TEXT PRIMARY KEY,
    conv_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT,
    task_id TEXT,
    meta_json TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, created_at);
"""


def init_db() -> None:
    ensure_dirs()
    with connect() as con:
        con.executescript(SCHEMA)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(AGENT_DB, timeout=15.0)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=15000")
        yield con
        con.commit()
    finally:
        con.close()


def new_task(kind: str, prompt: str, model: str) -> str:
    task_id = f"task_{uuid.uuid4().hex[:12]}"
    with connect() as con:
        con.execute(
            "INSERT INTO tasks(task_id,kind,prompt,status,model,created_at) VALUES(?,?,?,?,?,?)",
            (task_id, kind, prompt, "running", model, time.time()),
        )
    return task_id


def finish_task(task_id: str, status: str, result: dict[str, Any] | None = None, error: str | None = None) -> None:
    with connect() as con:
        con.execute(
            "UPDATE tasks SET status=?,finished_at=?,result_json=?,error=? WHERE task_id=?",
            (status, time.time(), json.dumps(result, ensure_ascii=False) if result is not None else None, error, task_id),
        )


def log_event(task_id: str, agent: str, event_type: str, **fields: Any) -> int:
    payload = fields.pop("payload", None)
    with connect() as con:
        cur = con.execute(
            "INSERT INTO events(task_id,agent,event_type,tool_call_id,args_json,status,elapsed_ms,result_ref,payload_json,ts)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                task_id,
                agent,
                event_type,
                fields.get("tool_call_id"),
                json.dumps(fields.get("args"), ensure_ascii=False) if fields.get("args") is not None else None,
                fields.get("status"),
                fields.get("elapsed_ms"),
                fields.get("result_ref"),
                json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                time.time(),
            ),
        )
        return int(cur.lastrowid)


def task_events(task_id: str) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute("SELECT * FROM events WHERE task_id=? ORDER BY seq", (task_id,)).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["args"] = json.loads(item.pop("args_json") or "null")
        item["payload"] = json.loads(item.pop("payload_json") or "null")
        out.append(item)
    return out


def list_tasks(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def save_payload(content: str, task_id: str | None = None) -> tuple[str, int]:
    result_id = f"res_{uuid.uuid4().hex[:12]}"
    nbytes = len(content.encode("utf-8"))
    with connect() as con:
        con.execute(
            "INSERT INTO payloads(result_id,task_id,content,nbytes,created_at) VALUES(?,?,?,?,?)",
            (result_id, task_id, content, nbytes, time.time()),
        )
    return result_id, nbytes


def load_payload(result_id: str) -> str:
    with connect() as con:
        row = con.execute("SELECT content FROM payloads WHERE result_id=?", (result_id,)).fetchone()
    if not row:
        raise KeyError(f"result_id 不存在: {result_id}")
    return row["content"]


def save_result(kind: str, payload: dict[str, Any], task_id: str | None = None) -> str:
    result_id = f"qr_{uuid.uuid4().hex[:10]}"
    with connect() as con:
        con.execute(
            "INSERT INTO results(result_id,kind,payload_json,task_id,created_at) VALUES(?,?,?,?,?)",
            (result_id, kind, json.dumps(payload, ensure_ascii=False), task_id, time.time()),
        )
    return result_id


def get_result(result_id: str) -> dict[str, Any]:
    with connect() as con:
        row = con.execute("SELECT * FROM results WHERE result_id=?", (result_id,)).fetchone()
    if not row:
        raise KeyError(f"结果不存在: {result_id}")
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    return item


# ---------------- 审批 ----------------

def params_hash(params: dict[str, Any]) -> str:
    raw = json.dumps(params, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def create_approval(template_id: str, params: dict[str, Any], task_id: str | None = None) -> dict[str, Any]:
    approval_id = f"apv_{uuid.uuid4().hex[:10]}"
    with connect() as con:
        con.execute(
            "INSERT INTO approvals(approval_id,task_id,template_id,params_json,params_hash,status,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (approval_id, task_id, template_id, json.dumps(params, ensure_ascii=False), params_hash(params), "pending", time.time()),
        )
    return {"approval_id": approval_id, "template_id": template_id, "params": params, "params_hash": params_hash(params), "status": "pending"}


def get_approval(approval_id: str) -> dict[str, Any]:
    with connect() as con:
        row = con.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
    if not row:
        raise KeyError(f"审批不存在: {approval_id}")
    item = dict(row)
    item["params"] = json.loads(item.pop("params_json"))
    return item


def consume_approval(approval_id: str, template_id: str, params: dict[str, Any]) -> dict[str, Any]:
    """单次消费 + 参数绑定校验。只有"已批准"的审批单能被消费。

    pending 状态意味着用户还没点批准 —— 即便是模型自己创建的审批单也不能执行，
    否则等于模型自我授权运行真实实验。
    """
    item = get_approval(approval_id)
    if item["status"] == "pending":
        raise PermissionError(f"审批 {approval_id} 尚未获得用户批准（status=pending）")
    if item["status"] != "approved":
        raise PermissionError(f"审批 {approval_id} 已使用或已失效（status={item['status']}）")
    if item["template_id"] != template_id:
        raise PermissionError(f"审批模板不匹配：审批={item['template_id']} 请求={template_id}")
    if item["params_hash"] != params_hash(params):
        raise PermissionError("审批参数与请求参数不一致，拒绝执行")
    with connect() as con:
        cur = con.execute(
            "UPDATE approvals SET status='consumed',used_at=? WHERE approval_id=? AND status='approved'",
            (time.time(), approval_id),
        )
        if cur.rowcount != 1:
            raise PermissionError("审批已被并发消费")
    return item


def approve_approval(approval_id: str) -> dict[str, Any]:
    """用户点「批准」才调用这里：pending -> approved。不改参数，只改状态。"""
    with connect() as con:
        cur = con.execute(
            "UPDATE approvals SET status='approved' WHERE approval_id=? AND status='pending'",
            (approval_id,),
        )
        if cur.rowcount != 1:
            current = con.execute("SELECT status FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
            if not current:
                raise KeyError(f"审批不存在: {approval_id}")
            raise PermissionError(f"审批 {approval_id} 状态为 {current['status']}，不能再次批准")
    return get_approval(approval_id)


# ---------------- 会话与消息 ----------------

def new_conversation(title: str, model: str, conv_id: str | None = None) -> dict[str, Any]:
    conv_id = conv_id or f"conv_{uuid.uuid4().hex[:10]}"
    now = time.time()
    with connect() as con:
        con.execute(
            "INSERT INTO conversations(conv_id,title,session_id,model,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (conv_id, title.strip()[:80] or "新会话", None, model, now, now),
        )
    return get_conversation(conv_id)


def get_conversation(conv_id: str) -> dict[str, Any]:
    with connect() as con:
        row = con.execute("SELECT * FROM conversations WHERE conv_id=?", (conv_id,)).fetchone()
    if not row:
        raise KeyError(f"会话不存在: {conv_id}")
    return dict(row)


def list_conversations(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute("SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def update_conversation(conv_id: str, *, session_id: str | None = None, title: str | None = None) -> None:
    sets, args = ["updated_at=?"], [time.time()]
    if session_id:
        sets.append("session_id=?")
        args.append(session_id)
    if title:
        sets.append("title=?")
        args.append(title.strip()[:80])
    args.append(conv_id)
    with connect() as con:
        con.execute(f"UPDATE conversations SET {','.join(sets)} WHERE conv_id=?", args)


def add_message(conv_id: str, role: str, content: str, task_id: str | None = None, meta: dict[str, Any] | None = None) -> str:
    msg_id = f"msg_{uuid.uuid4().hex[:10]}"
    with connect() as con:
        con.execute(
            "INSERT INTO messages(msg_id,conv_id,role,content,task_id,meta_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (msg_id, conv_id, role, content, task_id, json.dumps(meta or {}, ensure_ascii=False), time.time()),
        )
        con.execute("UPDATE conversations SET updated_at=? WHERE conv_id=?", (time.time(), conv_id))
    return msg_id


def list_messages(conv_id: str, limit: int = 200) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            "SELECT * FROM messages WHERE conv_id=? ORDER BY created_at, rowid LIMIT ?", (conv_id, limit)
        ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["meta"] = json.loads(item.pop("meta_json") or "{}")
        out.append(item)
    return out


def save_proof_run(run_id: str, payload: dict[str, Any], task_id: str | None, approval_id: str | None, template_id: str, status: str) -> None:
    with connect() as con:
        con.execute(
            "INSERT OR REPLACE INTO proof_runs(run_id,task_id,approval_id,template_id,status,payload_json,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (run_id, task_id, approval_id, template_id, status, json.dumps(payload, ensure_ascii=False), time.time()),
        )


def get_proof_run(run_id: str) -> dict[str, Any]:
    with connect() as con:
        row = con.execute("SELECT * FROM proof_runs WHERE run_id=?", (run_id,)).fetchone()
    if not row:
        raise KeyError(f"证明运行不存在: {run_id}")
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    return item


def list_proof_runs(limit: int = 20) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute("SELECT * FROM proof_runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        out.append(item)
    return out


def save_report(task_id: str, title: str, content_md: str) -> str:
    report_id = f"rep_{uuid.uuid4().hex[:10]}"
    with connect() as con:
        con.execute(
            "INSERT INTO reports(report_id,task_id,title,content_md,created_at) VALUES(?,?,?,?,?)",
            (report_id, task_id, title, content_md, time.time()),
        )
    return report_id
