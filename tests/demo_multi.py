"""Known local fixtures only. Exercise a failed import, correction and fresh approval."""

from src.workspace import *
from src.tools.definitions import Recorder
import uuid

store.init_db()
root = workspace("test_" + uuid.uuid4().hex[:10])
rec = Recorder(root.name, "main")
(root / "main.py").write_text("from helper import square\nprint(square(7))")
for code, expected in [("pass", 1), ("def square(x):return x*x", 0)]:
    (root / "helper.py").write_text(code)
    ap = run_code(root, rec, "main.py", files=["helper.py"])["approval_id"]
    store.approve_approval(ap)
    result = run_code(root, rec, "main.py", ap, ["helper.py"])
    print(root.name, ap, result["log"][-170:])
    assert result["exit_code"] == expected
    if not expected:
        assert result["log"].strip() == "49"
    try:
        run_code(root, rec, "main.py", ap, ["helper.py"])
    except PermissionError:
        pass
    else:
        raise AssertionError("replay")
