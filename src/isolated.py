"""Linux launcher. No model-controlled command strings or host output paths."""
import base64,json,platform,subprocess,sys,tempfile
from pathlib import Path

req=json.load(sys.stdin)
entry=req["entry"]
proof=entry=="main.circom"
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    src=root/"src"
    for name,value in req["files"].items():
        f=src/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_bytes(base64.b64decode(value))
    base=["/usr/bin/timeout","-k","1","120" if proof else "25","/usr/bin/bwrap",
        "--unshare-all","--die-with-parent","--new-session","--clearenv","--setenv","PATH","/usr/bin",
        "--setenv","HOME","/tmp","--ro-bind","/usr","/usr","--symlink","usr/bin","/bin",
        "--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64","--dev","/dev","--proc","/proc",
        "--size","268435456","--tmpfs","/tmp","--chdir","/tmp","--ro-bind",str(src),"/src"]
    def invoke(args, mounts, big=False):
        cmd=base+mounts+["prlimit","--cpu=40","--nproc=96","--fsize=16777216",
            "--as=8589934592" if big else "--as=1073741824","--"]+args
        with tempfile.TemporaryFile() as log:
            proc=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            log.seek(0)
            return proc.returncode,log.read(64000).decode(errors="replace")
    outputs=["proof.json","public.json","changed.json","vk.json","main.sym"] if proof else ["figure.png","figure.svg","result.csv","result.json"]
    mounts=[]
    for n in outputs:
        (root/n).touch()
        mounts+=["--bind",str(root/n),"/tmp/"+n]
    def py(file):
        return ["python3","-I","-c","import sys,runpy;sys.path.insert(0,'/src');runpy.run_path(sys.argv[1],run_name='__main__')","/src/"+file]
    if proof:
        rc,ref=invoke(py("reference.py"),[])
        if rc: raise RuntimeError(ref[-900:])
        expected=json.loads(ref)
        if not isinstance(expected,list):raise ValueError("reference must print JSON array")
        (root/"expected").write_text(json.dumps(expected))
        (root/"cpu").write_text("const os=require('os');const cpus=os.cpus().slice(0,2);os.cpus=()=>cpus;os.availableParallelism=()=>2;")
        for path,target in [(root/"expected","expected"),(root/"cpu","cpu.cjs"),
            ("artifacts/runtime/node_modules/node-linux-x64/bin/node","node"),("tools_proof/node_modules","node_modules"),
            ("tools_proof/work/pot12_final.ptau","pot"),("src/proof_runner/driver.py","driver.py")]:
            mounts+=["--ro-bind",str(Path(path).resolve()),"/"+target]
        cmd=["python3","-I","/driver.py"]
    else:
        if entry.endswith(".py"):cmd=py(entry)
        else:
            cc="g++" if entry.endswith(".cpp") else "nvcc"
            cmd=["/bin/sh","-c",cc+' -std=c++17 "$1" -o main && ./main',"compile","/src/"+entry]
    rc,out=invoke(cmd,mounts,proof)
    data=json.loads(out) if proof and rc==0 else dict(exit_code=rc,log=out[-4500:])
    data.update(command=cmd,kernel=platform.release(),outputs={n:base64.b64encode((root/n).read_bytes()).decode() for n in outputs if (root/n).stat().st_size})
    print(json.dumps(data))

