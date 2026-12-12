import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src import demo, store
from src.workspace import snapshot, run_code, workspace
from src.tools.definitions import Recorder, build_server
from src.chat import ChatSession


class Demo(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name).resolve()
        for name, value in [
            ("src.workspace.ARTIFACTS", self.base),
            ("src.demo.ARTIFACTS", self.base),
            ("src.store.AGENT_DB", self.base / "test.db"),
        ]:
            change = patch(name, value)
            change.start()
            self.addCleanup(change.stop)
        store.init_db()
        self.root = workspace("demo")
        self.rec = Recorder("tid", "main")
        for name in ["helper.py", "app.py"]:
            (self.root / name).write_text("print(0)")

    def test_legacy_absent(self):
        _, names = build_server(self.rec, allow_proof=True, root=self.root)
        self.assertEqual(
            {x.split("__")[-1] for x in names},
            {
                "research_method",
                "resource_search",
                "resource_fetch",
                "reference_code",
                "run_code",
                "run_metrics",
                "export_report",
            },
        )
        self.assertEqual(demo.metrics("demo")["count"], 0)
        self.rec.historical = True
        self.assertTrue(
            any(
                x.endswith("historical_summary")
                for x in build_server(self.rec, allow_proof=False, root=self.root)[1]
            )
        )

    def test_helper_mutation(self):
        ap = run_code(self.root, self.rec, "app.py", files=["helper.py"])["approval_id"]
        with self.assertRaises(PermissionError):
            ChatSession().approve("other", ap)
        store.approve_approval(ap)
        (self.root / "helper.py").write_text("print(1)")
        with self.assertRaises(PermissionError):
            run_code(self.root, self.rec, "app.py", ap, ["helper.py"])
        with self.assertRaises((PermissionError, ValueError)):
            snapshot(self.root, "app.py", ["../helper.py"])

    def test_reject(self):
        ap = run_code(self.root, self.rec, "app.py")["approval_id"]
        ChatSession().reject("demo", ap)
        with self.assertRaises(PermissionError):
            store.approve_approval(ap)

    def test_scope(self):
        d = self.base / "jobs" / "demo" / "a"
        d.mkdir(parents=True)
        (d / "run.json").write_text(
            '{"workspace":"demo","started":1,"ended":2,"exit_code":0}'
        )
        self.assertEqual(len(list(demo.artifacts("demo"))), 1)
        self.assertFalse(list(demo.artifacts("other")))
        self.assertEqual(demo.metrics("demo")["rows"][0]["elapsed_ms"], 1000)
        self.assertTrue((d.parent / "metrics.parquet").exists())

    def test_svg(self):
        self.assertTrue(
            demo.preview(
                b'<svg xmlns="http://www.w3.org/2000/svg" width="42" height="20"><rect width="42" height="20"/></svg>'
            ).startswith(b"\x89PNG")
        )
        for tag in ["<image/>", "<script/>", "<use/>"]:
            with self.assertRaises(ValueError):
                demo.preview(("<svg>" + tag + "</svg>").encode())

    def test_skills(self):
        for name in demo.SKILLS:
            self.assertIn(name, demo.skill(name)["method"])
        with self.assertRaises(ValueError):
            demo.skill("../x")
