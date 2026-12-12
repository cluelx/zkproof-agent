from src.workspace import workspace, run_code, store

store.init_db()


class Events:
    task_id = None

    def log(self, *a, **k):
        pass


r = workspace("sandbox_test")
for f, s in [
    (
        "sum.py",
        "import os;print(sum(range(11)),os.path.exists('/mnt/d'),os.path.exists('/home'));open('result.csv','w').write('55')",
    ),
    ("sum.cpp", "#include<iostream>\nint main(){std::cout<<55;}"),
]:
    (r / f).write_text(s)
    item = run_code(r, Events(), f)
    store.approve_approval(item["approval_id"])
    result = run_code(r, Events(), f, item["approval_id"])
    print(result)
    assert result["exit_code"] == 0
    assert result["log"].strip() == ("55 False False" if f.endswith(".py") else "55")
