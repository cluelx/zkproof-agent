"""Runs inside the offline sandbox. Only trusted executables receive argv."""
import hashlib,json,re,secrets,subprocess,time
from pathlib import Path

steps=[]
def run(label,*args):
    cmd=["/node","--disable-wasm-trap-handler","--max-old-space-size=512","--require","/cpu.cjs",*args]
    t=time.monotonic()
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
    log=re.sub(r"\x1b\[[0-9;]*m","",p.stdout.decode(errors="replace")).strip()
    step=dict(stage=label,command=cmd if label!="contribution" else cmd[:-1],elapsed_ms=round((time.monotonic()-t)*1000),rc=p.returncode,log=log[-1400:])
    steps.append(step)
    if label in ("normal","negative"):
        verdict="PROGRAM_ERROR"
        if p.returncode==0 and re.fullmatch(r"(?:\[INFO\]\s+snarkJS:\s*)?OK!",log,re.I): verdict="ACCEPT"
        if p.returncode==1 and re.fullmatch(r"(?:\[ERROR\]\s+snarkJS:\s*)?Invalid proof[.!]?",log,re.I): verdict="REJECT"
        if "ENOENT" in log: verdict="MISSING_FILE"
        if "MODULE_NOT_FOUND" in log: verdict="ENV_ERROR"
        step["verdict"]=verdict
        if verdict!=("ACCEPT" if label=="normal" else "REJECT"): raise ValueError(label+" "+verdict)
    elif p.returncode: raise ValueError(label+" failed")

def sn(label,*args):run(label,"/node_modules/snarkjs/build/cli.cjs",*args)
def sha(name):return hashlib.sha256(Path(name).read_bytes()).hexdigest()
result=dict(steps=steps,exit_code=1)
try:
    for f in Path("/src").rglob("*"):
        if f.is_file():
            target=f.relative_to("/src")
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(f.read_bytes())
    run("compile","/node_modules/circom2/cli.js","main.circom","--r1cs","--wasm","--sym")
    sn("constraints","r1cs","info","main.r1cs")
    sn("witness","wtns","calculate","main_js/main.wasm","input.json","w.wtns")
    sn("check","wtns","check","main.r1cs","w.wtns")
    sn("setup","groth16","setup","main.r1cs","/pot","initial.zkey")
    sn("contribution","zkey","contribute","initial.zkey","final.zkey","--name=local","-e="+secrets.token_hex(32))
    sn("key","zkey","export","verificationkey","final.zkey","vk.json")
    sn("prove","groth16","prove","final.zkey","w.wtns","proof.json","public.json")
    public=json.loads(Path("public.json").read_text())
    expected=json.loads(Path("/expected").read_text())
    result.update(public=public,expected=expected,proof_bytes=Path("proof.json").stat().st_size)
    if not public or list(map(str,expected))!=public:raise ValueError("reference mismatch")
    bad=public.copy()
    bad[0]="1" if public[0]=="0" else "0"
    Path("changed.json").write_text(json.dumps(bad))
    result["changed"]=bad
    result["hashes"]={f:sha(f) for f in ("main.r1cs","final.zkey","vk.json","proof.json","public.json","changed.json")}
    sn("normal","groth16","verify","vk.json","public.json","proof.json")
    sn("negative","groth16","verify","vk.json","changed.json","proof.json")
    result.update(exit_code=0,log="reference matched, ACCEPT / REJECT")
except Exception as exc:
    result["log"]=str(exc)[:240]+" "+(steps[-1]["log"] if steps else "")
print(json.dumps(result))


