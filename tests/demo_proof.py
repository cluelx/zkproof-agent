from src.workspace import workspace, run_code, store
from src.tools.definitions import Recorder
import uuid

store.init_db()
root = workspace("test_" + uuid.uuid4().hex[:10])
rec = Recorder(root.name, "main")


def test(circuit, inputs, ref):
    for name, value in zip(
        ["main.circom", "input.json", "reference.py"], [circuit, inputs, ref]
    ):
        (root / name).write_text(value, "utf8")
    ap = run_code(root, rec, "main.circom")["approval_id"]
    store.approve_approval(ap)
    res = run_code(root, rec, "main.circom", ap)
    print(root.name, res, flush=True)
    assert res["exit_code"] == 0


test(
    "pragma circom 2.0.0; template Dot(){signal input a[3];signal input b[3];signal output y;signal t[3];for(var i=0;i<3;i++){t[i]<==a[i]*b[i];}y<==t[0]+t[1]+t[2];}component main=Dot();",
    '{"a":[1,2,3],"b":[3,4,5]}',
    'import json; d=json.load(open("/src/input.json"));print([sum(a*b for a,b in zip(d["a"],d["b"]))])',
)
for a, b in [(3, 5), (7, 7)]:
    test(
        "pragma circom 2.0.0; template Arg(){signal input a;signal input b;signal output idx; a*(a-1)===0; b*(b-1)===0;idx<==(1-a)*b;}component main=Arg();",
        '{"a":%d,"b":%d}' % (int(a > 3), int(b > 3)),
        'import json;d=json.load(open("/src/input.json"));print([int(d["b"]>d["a"])])',
    )
