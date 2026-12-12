"""Scoped native tools, read-only reference access and reviewed snapshots."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from . import store
from .config import ARTIFACTS, MAX_TOOL_CALLS

NATIVE = ["Read", "Write", "Edit", "Glob", "Grep", "WebSearch"]
TEXT = {
    ".py",
    ".cpp",
    ".c",
    ".cu",
    ".h",
    ".hpp",
    ".rs",
    ".md",
    ".txt",
    ".csv",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".circom",
    ".ts",
    ".js",
    ".go",
    ".sh",
}
JOB = "reviewed_code"


def workspace(key):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
        raise ValueError("invalid workspace")
    root = ARTIFACTS / "workspaces" / key
    root.mkdir(parents=True, exist_ok=True)
    if root.resolve() != root.absolute():
        raise PermissionError("workspace link")
    return root


def scoped(root, value, directory=False):
    if not isinstance(value, str) or not value or value.startswith(("\\", "//")):
        raise PermissionError("local paths only")
    path = root / value
    rel = path.relative_to(root)
    current = root
    for part in rel.parts:
        if (
            part.startswith((".", "~"))
            or part.endswith((" ", "."))
            or ":" in part
            or getattr(os.path, "isreserved", lambda x: False)(part)
        ):
            raise PermissionError(part)
        current /= part
        if current.is_symlink() or current.is_junction():
            raise PermissionError("link")
    if not path.resolve().is_relative_to(root) or (
        path.is_file() and path.stat().st_nlink != 1
    ):
        raise PermissionError("outside workspace or hard link")
    if not directory and (
        path.suffix.lower() not in TEXT
        or path.name.lower() in {"codebuddy.md", "agents.md"}
    ):
        raise PermissionError("unsupported file")
    return path


def guard(root, rec, allowed):
    async def check(event, call_id, context):
        try:
            name, args = event["tool_name"], event["tool_input"]
            if name not in allowed:
                raise PermissionError("tool outside allowlist")
            if name in NATIVE:
                if rec.tool_calls >= getattr(rec, "limit", MAX_TOOL_CALLS):
                    rec.budget_hit = "tool_budget"
                    raise PermissionError("tool budget")
                rec.tool_calls += 1
                if name in ("Read", "Write", "Edit"):
                    p = scoped(root, args["file_path"])
                    if (
                        p.is_file()
                        and p.stat().st_size > 512000
                        or len(str(args)) > 128000
                    ):
                        raise ValueError("file too large")
                elif name in ("Glob", "Grep"):
                    scoped(root, args.get("path") or ".", True)
                    pattern = args.get("pattern" if name == "Glob" else "glob", "")
                    if (
                        "~" in pattern
                        or ".." in pattern
                        or pattern.startswith(("/", "\\"))
                        or ":" in pattern
                        or "\\" in pattern
                    ):
                        raise PermissionError("unsafe pattern")
            return {}
        except Exception as exc:
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": str(exc)[:200] or "invalid input",
                }
            }

    return check


def reference(path=".", query="", offset=0):
    if not os.getenv("ZKML_REFERENCE"):
        raise ValueError("请操作者设置 ZKML_REFERENCE 指向脱敏的本地只读项目")
    root = Path(os.environ["ZKML_REFERENCE"]).resolve(strict=True)
    p = scoped(root, path, True)
    if p.is_file():
        p = scoped(root, path)
        if p.stat().st_size > 2000000:
            raise ValueError("file too large")
        lines = p.read_text("utf8", errors="replace").splitlines()
        return {
            "path": path,
            "line": offset + 1,
            "text": "\n".join(lines[offset : offset + 100])[:6000],
        }
    rows = []
    for folder, dirs, files in os.walk(p):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in ("node_modules", "artifacts", "__pycache__", "target", "build")
            and not (Path(folder) / d).is_junction()
            and not (Path(folder) / d).is_symlink()
        ]
        for filename in sorted(files):
            rel = (Path(folder) / filename).relative_to(root)
            try:
                f = scoped(root, str(rel))
                if not query:
                    rows.append(str(rel))
                elif f.stat().st_size <= 2000000:
                    for n, line in enumerate(
                        f.read_text("utf8", errors="replace").splitlines(), 1
                    ):
                        if query.casefold() in line.casefold():
                            rows.append(f"{rel}:{n} {line[:180]}")
                            if len(rows) >= offset + 24:
                                break
            except (OSError, ValueError):
                continue
            if len(rows) >= offset + 24:
                return rows[offset:]
    return rows[offset:]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root, file, files=None):
    file = scoped(root, file).relative_to(root).as_posix()
    proof = file == "main.circom"
    if not proof and not file.endswith((".py", ".cpp", ".cu")):
        raise ValueError("invalid entry")
    names = [file, *(files or [])] + (["input.json", "reference.py"] if proof else [])
    if len(names) > 24:
        raise ValueError("24 files maximum")
    data = {}
    for name in names:
        if name == "metrics.csv":
            csv = ARTIFACTS / "jobs" / root.name / name
            if csv.resolve() != csv.absolute() or csv.stat().st_nlink != 1:
                raise PermissionError("untrusted metrics file")
            data[name] = csv.read_bytes()
            continue
        path = scoped(root, name)
        rel = path.relative_to(root).as_posix()
        if (
            not re.fullmatch(r"[A-Za-z0-9_][\w./-]*", rel)
            or path.stat().st_size > 128000
        ):
            raise ValueError("invalid filename or >128KB")
        data[rel] = path.read_bytes()
        data[rel].decode("utf8")
    if sum(map(len, data.values())) > 512000:
        raise ValueError("512KB maximum")
    config = ["src/isolated.py"]
    if proof:
        config += [
            "src/proof_runner/driver.py",
            "tools_proof/work/pot12_final.ptau",
            "tools_proof/package-lock.json",
            "artifacts/runtime/node_modules/node-linux-x64/bin/node",
        ]
    from .config import ROOT

    return dict(
        workspace=root.name,
        file=file,
        files=sorted(data),
        hashes={k: digest(v) for k, v in data.items()},
        runtime={k: digest((ROOT / k).read_bytes()) for k in config},
        timeout=120 if proof else 25,
    ), data


def run_code(root, rec, file, approval_id=None, files=None):
    from .config import ROOT

    params, data = snapshot(root, file, files)
    if not approval_id:
        item = store.create_approval(JOB, params, rec.task_id)
        rec.log("approval_requested", payload=item)
        return item
    store.consume_approval(approval_id, JOB, params)
    cmd = (["wsl.exe", "-d", "Ubuntu", "--exec"] if sys.platform == "win32" else []) + [
        "/usr/bin/python3",
        "-I",
        "-c",
    ]
    script = (ROOT / "src/isolated.py").read_text("utf8")
    payload = json.dumps(
        dict(
            entry=params["file"],
            files={k: base64.b64encode(v).decode() for k, v in data.items()},
        )
    )
    start = time.time()
    try:
        proc = subprocess.run(
            cmd + [script],
            cwd=ROOT,
            input=payload.encode(),
            capture_output=True,
            timeout=165,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode(errors="replace")[-1000:])
        result = json.loads(proc.stdout)
        if result.get("exit_code") == 124:
            result.update(status="timeout", log="隔离运行超时 " + result.get("log", ""))
        else:
            result["status"] = "completed" if result.get("exit_code") == 0 else "failed"
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        result = dict(
            exit_code=None, log=str(exc)[:1000], status="launcher_error", outputs={}
        )
    dest = ARTIFACTS / "jobs" / root.name / approval_id
    dest.mkdir(parents=True, exist_ok=False)
    for k, v in data.items():
        f = dest / "snapshot" / k
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(v)
    for k, v in result.pop("outputs").items():
        if k in {
            "figure.png",
            "figure.svg",
            "result.csv",
            "result.json",
            "proof.json",
            "vk.json",
            "changed.json",
            "public.json",
            "main.sym",
        }:
            (dest / k).write_bytes(base64.b64decode(v))
    result.update(
        run_id=approval_id,
        approval_id=approval_id,
        task_id=rec.task_id,
        started=start,
        ended=time.time(),
        snapshot=params,
        files=[x.name for x in dest.iterdir() if x.is_file()],
    )
    (dest / "run.json").write_text(json.dumps(result, ensure_ascii=False), "utf8")
    return {k: v for k, v in result.items() if k not in ("steps", "snapshot")} | {
        "checks": [
            (x["stage"], x.get("verdict", x["rc"])) for x in result.get("steps", [])
        ]
    }
