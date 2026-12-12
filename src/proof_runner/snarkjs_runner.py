"""真实 groth16 证明执行器（circom2 + snarkjs）。

设计约束：
- 不接受模型生成的命令、路径或参数，只接受模板 ID + 审批 ID。
- 所有子进程 shell=False、固定参数列表、独立临时目录、显式超时。
- 判定「接受/拒绝」只来自 snarkjs 进程的退出码与原始输出，不交给 LLM。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import ARTIFACTS, PROOF_DIR, ROOT
from .. import store

NODE = shutil.which("node") or "node"
SNARKJS_JS = ROOT / "tools_proof" / "node_modules" / "snarkjs" / "build" / "cli.cjs"
SNARKJS = [NODE, str(SNARKJS_JS)]
STEP_TIMEOUT_S = 300

TEMPLATES: dict[str, dict[str, Any]] = {
    "matmul2_bn254_groth16": {
        "template_id": "matmul2_bn254_groth16",
        "title": "2x2 矩阵乘法 groth16 教学证明（BN254）",
        "circuit": "tools_proof/work/matmul2.circom",
        "a": [[1, 2], [3, 4]],
        "b": [[5, 6], [7, 8]],
        "c": [[19, 22], [43, 50]],
        "public_signals": ["19", "22", "43", "50"],
        "public_signal_order": "c 展平（行优先）：[C00,C01,C10,C11]",
        "private": ["a", "b"],
        "field": "BN254",
        "protocol": "groth16",
        "range_constraints": False,
        "input_note": "input.json 只包含私有输入 a、b；c 由电路计算后作为 public.json 输出，不是输入信号。",
        "limitations": [
            "A、B 作为私有见证，C 作为公开输出；示例数值本身已公开，因此不证明输入保密。",
            "未加入整数范围约束，只声明有限域上的关系成立，不等价于整数矩阵乘法语义。",
            "与 GPT-2 完整协议的性能和安全性无关。",
        ],
    }
}


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clean(text: str | None) -> str:
    return ANSI.sub("", text or "").strip()


def _run(cmd: list[str], cwd: Path) -> dict[str, Any]:
    start = time.monotonic()
    proc = subprocess.run(  # noqa: S603 - 固定可执行文件与参数，shell=False
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=STEP_TIMEOUT_S,
        shell=False,
    )
    return {
        "cmd": [Path(str(cmd[0])).name, *[str(x) for x in cmd[1:]]],
        "returncode": proc.returncode,
        "elapsed_ms": round((time.monotonic() - start) * 1000),
        "stdout_tail": "\n".join(_clean(proc.stdout).splitlines()[-6:]),
        "stderr_tail": "\n".join(_clean(proc.stderr).splitlines()[-4:]),
    }


def _verify(run_dir: Path, vk: Path, public_file: Path, proof: Path) -> dict[str, Any]:
    def error(kind, detail):
        return dict(verdict=kind, verifier_exit=None, returncode=None, elapsed_ms=0,
                    stdout_tail="", stderr_tail=str(detail)[:500], cmd=[])
    for path in (vk, public_file, proof):
        if not path.is_file():
            return error("MISSING_FILE", path)
    try:
        result = _run([*SNARKJS, "groth16", "verify", *map(str, (vk.resolve(), public_file.resolve(), proof.resolve()))], run_dir)
    except OSError as exc:
        return error("ENV_ERROR", exc)
    except subprocess.SubprocessError as exc:
        return error("PROGRAM_ERROR", exc)
    text = (result["stdout_tail"] + "\n" + result["stderr_tail"]).strip()
    rc = result["returncode"]
    if "ENOENT" in text:
        verdict = "MISSING_FILE"
    elif re.search(r"MODULE_NOT_FOUND|Cannot find module|EACCES|EPERM|not recognized", text, re.I):
        verdict = "ENV_ERROR"
    elif rc == 0 and re.fullmatch(r"(?:\[INFO\]\s+snarkJS:\s*)?OK!", text, re.I):
        verdict = "ACCEPT"
    elif rc == 1 and re.fullmatch(r"(?:\[ERROR\]\s+snarkJS:\s*)?Invalid proof[.!]?", text, re.I):
        verdict = "REJECT"
    else:
        verdict = "PROGRAM_ERROR"
    return {**result, "verdict": verdict, "verifier_exit": rc}


def _record_correctness(run_id: str, rows: list[tuple], created_at: str) -> None:
    import duckdb

    from ..config import ANALYTICS_DB

    con = duckdb.connect(str(ANALYTICS_DB))
    try:
        con.executemany(
            "INSERT INTO correctness_tests VALUES(?,?,?,?,?,?,?,?)",
            [(run_id, tid, mut, exp, act, rc, "src_local_proof_run", created_at) for tid, mut, exp, act, rc in rows],
        )
    finally:
        con.close()


def template_params(template_id: str = "matmul2_bn254_groth16") -> dict[str, Any]:
    """审批绑定用的规范参数，UI 与执行器必须用同一份，避免"审批的是 A、跑的是 B"。"""
    template = TEMPLATES[template_id]
    return {"template_id": template_id, "a": template["a"], "b": template["b"]}


def run_proof_demo(approval_id: str, task_id: str | None = None, template_id: str = "matmul2_bn254_groth16") -> dict[str, Any]:
    template = TEMPLATES.get(template_id)
    if not template:
        raise ValueError(f"未知模板: {template_id}")
    params = template_params(template_id)
    # 后端审批校验：单次消费 + 模板与参数绑定。未审批直接抛 PermissionError。
    store.consume_approval(approval_id, template_id, params)

    run_id = f"proof_{uuid.uuid4().hex[:8]}"
    run_dir = ARTIFACTS / "proof_runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    vk_src = PROOF_DIR / "verification_key.json"
    zkey = PROOF_DIR / "matmul2_final.zkey"
    wasm = PROOF_DIR / "matmul2_js" / "matmul2.wasm"
    for path in (vk_src, zkey, wasm):
        if not path.exists():
            raise FileNotFoundError(f"证明脚手架缺失: {path}（请先运行 tools_proof/setup.py）")

    vk = run_dir / "verification_key.json"
    shutil.copy2(vk_src, vk)

    (run_dir / "input.json").write_text(json.dumps({"a": sum(template["a"], []), "b": sum(template["b"], [])}), encoding="utf-8")

    steps: list[dict[str, Any]] = []
    prove = _run(
        [*SNARKJS, "groth16", "fullprove", "input.json", str(wasm.resolve()), str(zkey.resolve()), "proof.json", "public.json"],
        run_dir,
    )
    steps.append({"step": "prove", **prove})
    if prove["returncode"] != 0:
        payload = {
            "run_id": run_id,
            "status": "PROVER_FAILED",
            "template": template,
            "steps": steps,
            "message": "Prover 进程失败，未生成证明；这不是篡改检测结果。",
        }
        store.save_proof_run(run_id, payload, task_id, approval_id, template_id, "PROVER_FAILED")
        return payload

    public_file = run_dir / "public.json"
    proof_file = run_dir / "proof.json"
    public_values = json.loads(public_file.read_text(encoding="utf-8"))

    verify_ok = _verify(run_dir, vk, public_file, proof_file)
    steps.append({"step": "verify_normal", **verify_ok})

    # 篡改：改 Verifier 实际读取的 public.json 第一个信号 C00
    tampered = list(public_values)
    tampered[0] = str(int(tampered[0]) + 1)
    tampered_file = run_dir / "public_tampered.json"
    tampered_file.write_text(json.dumps(tampered, ensure_ascii=False, indent=1), encoding="utf-8")
    verify_tampered = _verify(run_dir, vk, tampered_file, proof_file)
    steps.append(
        {
            "step": "verify_tampered",
            "mutated_signal_index": 0,
            "mutated_from": public_values[0],
            "mutated_to": tampered[0],
            **verify_tampered,
        }
    )

    expected_match = public_values == template["public_signals"]
    ok = verify_ok["verdict"] == "ACCEPT" and verify_tampered["verdict"] == "REJECT" and expected_match
    status = "PASS" if ok else "FAIL"

    created_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    _record_correctness(
        run_id,
        [
            ("normal_accept", "无篡改", "ACCEPT", verify_ok["verdict"], verify_ok["verifier_exit"]),
            ("tamper_c00", f"C[0] {public_values[0]} -> {tampered[0]}", "REJECT", verify_tampered["verdict"], verify_tampered["verifier_exit"]),
        ],
        created_at,
    )

    payload = {
        "run_id": run_id,
        "status": status,
        "template": template,
        "public_signals": public_values,
        "public_signals_match_expected": expected_match,
        "tampered_public_signals": tampered,
        "steps": steps,
        "verifier_reads": {
            "file": "artifacts/proof_runs/" + run_id + "/public_tampered.json",
            "note": "两次验证读取的是真实 public.json 文件；篡改发生在文件层，不是界面层。",
        },
        "artifacts_dir": str(run_dir),
        "artifact_files": sorted(p.name for p in run_dir.iterdir()),
        "prover_elapsed_ms": prove["elapsed_ms"],
        "verifier_elapsed_ms": verify_ok["elapsed_ms"],
        "created_at": created_at,
        "is_teaching_experiment": True,
        "conclusion": (
            "正常证明被接受、篡改公开信号后被拒绝，说明验证确实绑定到公开声明。"
            if ok
            else "结果与预期不符，必须如实报告失败原因，不得重试掩盖。"
        ),
    }
    store.save_proof_run(run_id, payload, task_id, approval_id, template_id, status)
    return payload


def get_proof_result(run_id: str) -> dict[str, Any]:
    return store.get_proof_run(run_id)["payload"]
