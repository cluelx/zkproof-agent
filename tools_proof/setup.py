"""一键重建教学证明脚手架：编译电路 -> 本地 powers of tau -> phase2 -> 验证密钥。

只使用本机 node + circom2 + snarkjs，不下载任何第三方仪式文件。
重新运行会覆盖 tools_proof/work 下的产物（讲义中用于说明"为何必须做 phase2 贡献"）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
BIN = ROOT / "node_modules" / ".bin"
CIRCOM = BIN / ("circom2.cmd" if (BIN / "circom2.cmd").exists() else "circom2")
NODE = shutil.which("node") or "node"
SNARKJS_JS = ROOT / "node_modules" / "snarkjs" / "build" / "cli.cjs"

CIRCUIT = """pragma circom 2.0.0;

/*
 教学电路：2x2 矩阵乘法 C = A * B，在 BN254 素域上成立。
 A、B 为私有见证，C 为公开输出。
 展平约定（行优先）：a=[a00,a01,a10,a11]。
 R1CS 只接受二次约束，所以每个 C_ij 的两项乘积先落到中间信号 t，
 再由 t + t 组合成输出，这正对应文档中 "t=a+b 型约束" 的教学点。
*/
template MatMul2() {
    signal input a[4];
    signal input b[4];
    signal output c[4];

    signal t0; signal t1;
    signal t2; signal t3;
    signal t4; signal t5;
    signal t6; signal t7;

    t0 <== a[0]*b[0];
    t1 <== a[1]*b[2];
    t2 <== a[0]*b[1];
    t3 <== a[1]*b[3];
    t4 <== a[2]*b[0];
    t5 <== a[3]*b[2];
    t6 <== a[2]*b[1];
    t7 <== a[3]*b[3];

    c[0] <== t0 + t1;
    c[1] <== t2 + t3;
    c[2] <== t4 + t5;
    c[3] <== t6 + t7;
}

component main = MatMul2();
"""


def run(cmd: list[str], cwd: Path = WORK, quiet: bool = True) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, shell=False)
    if proc.returncode != 0:
        print(proc.stdout[-1500:], proc.stderr[-1500:])
        raise SystemExit(f"命令失败: {' '.join(cmd)}")
    if not quiet:
        print(proc.stdout[-400:])


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "matmul2.circom").write_text(CIRCUIT, encoding="utf-8")
    (WORK / "input.json").write_text(json.dumps({"a": [1, 2, 3, 4], "b": [5, 6, 7, 8]}), encoding="utf-8")
    shutil.rmtree(WORK / "matmul2_js", ignore_errors=True)

    print("[1/6] 编译电路（circom2，cwd 必须为输出目录：-o 在 Windows 下有写入 bug）")
    run([str(CIRCOM), "matmul2.circom", "--r1cs", "--wasm", "--sym"])

    print("[2/6] 本地 powers of tau（bn128, 2^12）")
    run([NODE, str(SNARKJS_JS), "powersoftau", "new", "bn128", "12", "pot12_0.ptau"])
    run([NODE, str(SNARKJS_JS), "powersoftau", "contribute", "pot12_0.ptau", "pot12_1.ptau",
         "--name=zkml-demo", f"-e=zkml-demo-{time.time()}"])
    run([NODE, str(SNARKJS_JS), "powersoftau", "prepare", "phase2", "pot12_1.ptau", "pot12_final.ptau"])

    print("[3/6] groth16 setup")
    run([NODE, str(SNARKJS_JS), "groth16", "setup", "matmul2.r1cs", "pot12_final.ptau", "matmul2_0.zkey"])

    print("[4/6] phase2 贡献（必需：跳过会被 snarkjs 判定为不安全并拒绝导出 vk）")
    run([NODE, str(SNARKJS_JS), "zkey", "contribute", "matmul2_0.zkey", "matmul2_final.zkey",
         "--name=zkml-demo-phase2", f"-e=zkml-demo-phase2-{time.time()}"])
    run([NODE, str(SNARKJS_JS), "zkey", "export", "verificationkey", "matmul2_final.zkey", "verification_key.json"])

    print("[5/6] 自检：生成证明 + 正常验证")
    run([NODE, str(SNARKJS_JS), "groth16", "fullprove", "input.json", "matmul2_js/matmul2.wasm",
         "matmul2_final.zkey", "proof.json", "public.json"])
    run([NODE, str(SNARKJS_JS), "groth16", "verify", "verification_key.json", "public.json", "proof.json"])

    print("[6/6] 自检：篡改公开信号 C00 19->20 后应被拒绝")
    public = json.loads((WORK / "public.json").read_text(encoding="utf-8"))
    tampered = list(public)
    tampered[0] = str(int(tampered[0]) + 1)
    (WORK / "public_tampered.json").write_text(json.dumps(tampered), encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(SNARKJS_JS), "groth16", "verify", "verification_key.json", "public_tampered.json", "proof.json"],
        cwd=str(WORK), capture_output=True, text=True, shell=False,
    )
    ok = proc.returncode != 0
    print(f"     public_signals={public} tampered={tampered} reject_ok={ok}")
    if not ok:
        raise SystemExit("篡改后仍被接受，脚手架不可用")
    print("\n完成。产物：matmul2_final.zkey / verification_key.json / matmul2_js/matmul2.wasm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
