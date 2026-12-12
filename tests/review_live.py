"""Opt-in real Streamlit + SDK test. Only authorizes the fixed offline sum below."""

from pathlib import Path
from streamlit.testing.v1 import AppTest
from src import store
from src.chat import ChatSession
from src.config import MODEL, ARTIFACTS
from src.tools.definitions import Recorder
from src.workspace import workspace, run_code


def main():
    store.init_db()
    cid = ChatSession().create("隔离执行验收 · sum")["conv_id"]
    root = workspace(cid)
    code = "print(sum(range(11)))\n"
    (root / "sum.py").write_text(code, encoding="utf8")
    tid = store.new_task("main", "sum fixture", MODEL)
    apv = run_code(root, Recorder(tid, "main"), "sum.py")["approval_id"]
    store.finish_task(tid, "completed", {})
    store.add_message(cid, "assistant", "测试审批 " + apv, task_id=tid)
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=120)
    app.session_state["conv_id"] = cid
    app.run()
    assert not app.exception and any(c.value.strip() == code.strip() for c in app.code)
    print(cid, apv, flush=True)
    app.button(key="stale_" + apv).click().run()
    assert not app.exception, app.exception
    path = ARTIFACTS / "jobs" / cid / apv / "run.json"
    print(path.read_text() if path.exists() else str(app.error), flush=True)
    assert path.exists() and store.get_approval(apv)["status"] == "consumed"
    assert '"log": "55' in path.read_text()


if __name__ == "__main__":
    main()
