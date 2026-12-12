import asyncio
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src import store
from src.proof_runner import snarkjs_runner as runner
from src.resources import validate, Resources
from src.tools.definitions import Recorder, build_server
from src.workspace import guard, NATIVE, reference, run_code, scoped
from src.agents import tools_for_role


class Research(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.p = self.root / "test.py"
        self.p.write_text("print(1)")
        self.rec = Recorder("research", "main")
        for module, key, value in [
            (store, "AGENT_DB", self.root / "test.db"),
            ("src.resources", "ARTIFACTS", self.root),
        ]:
            change = (
                patch.object(module, key, value)
                if module is store
                else patch(module + "." + key, value)
            )
            change.start()
            self.addCleanup(change.stop)
        store.init_db()

    def verify(self):
        return runner._verify(self.root, self.p, self.p, self.p)["verdict"]

    def test_error_is_not_reject(self):
        for code, out, expected in [
            (1, "", "PROGRAM_ERROR"),
            (1, "TypeError", "PROGRAM_ERROR"),
            (1, "Invalid proof", "REJECT"),
            (1, "Invalid proof\nstack", "PROGRAM_ERROR"),
            (1, "ENOENT", "MISSING_FILE"),
            (1, "Cannot find module", "ENV_ERROR"),
            (0, "Invalid proof", "PROGRAM_ERROR"),
            (0, "OK!", "ACCEPT"),
            (2, "Invalid proof", "PROGRAM_ERROR"),
        ]:
            with (
                self.subTest(out=out, code=code),
                patch.object(
                    runner,
                    "_run",
                    return_value=dict(stdout_tail=out, stderr_tail="", returncode=code),
                ),
            ):
                self.assertEqual(self.verify(), expected)

    def test_missing_file(self):
        self.p.unlink()
        self.assertEqual(self.verify(), "MISSING_FILE")

    def test_verifier_exception(self):
        for exc, expected in [
            (FileNotFoundError(), "ENV_ERROR"),
            (subprocess.TimeoutExpired("node", 2), "PROGRAM_ERROR"),
        ]:
            with patch.object(runner, "_run", side_effect=exc):
                self.assertEqual(self.verify(), expected)

    def test_paths(self):
        for value in (
            "../bad.py",
            ".codebuddy/settings.json",
            "a:bad.py",
            "~/x.py",
            "//server/file.py",
            "x.exe",
        ):
            with (
                self.subTest(path=value),
                self.assertRaises((PermissionError, ValueError)),
            ):
                scoped(self.root, value)
        self.assertEqual(scoped(self.root, "test.py"), self.p)

    def test_hardlink(self):
        os.link(self.p, self.root / "other.py")
        with self.assertRaises(PermissionError):
            scoped(self.root, "other.py")

    def test_reference(self):
        with patch.dict(os.environ, ZKML_REFERENCE=str(self.root)):
            self.assertEqual(reference(query="print"), ["test.py:1 print(1)"])
            self.assertEqual(reference("test.py")["text"], "print(1)")
            with self.assertRaises((PermissionError, ValueError)):
                reference("../bad.py")

    def test_guard(self):
        check = guard(self.root, self.rec, NATIVE)
        for name, args in [
            ("Write", dict(file_path="../p.py")),
            ("Glob", dict(pattern="../*")),
            ("Grep", dict(path="../", pattern="x")),
            ("Bash", {}),
            ("PowerShell", {}),
        ]:
            val = asyncio.run(check(dict(tool_name=name, tool_input=args), "id", None))
            self.assertEqual(val["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(
            asyncio.run(
                check(
                    dict(tool_name="Read", tool_input={"file_path": "test.py"}),
                    "id",
                    None,
                )
            )
        )
        self.rec.tool_calls = 16
        self.assertTrue(
            asyncio.run(check(dict(tool_name="WebSearch", tool_input={}), "id", None))
        )

    def test_review_signature(self):
        apv = run_code(self.root, self.rec, "test.py")["approval_id"]
        with self.assertRaises(PermissionError):
            run_code(self.root, self.rec, "test.py", apv)
        store.approve_approval(apv)
        self.p.write_text("print(2)")
        with self.assertRaises(PermissionError):
            run_code(self.root, self.rec, "test.py", apv)

    def test_https(self):
        for url in (
            "http://arxiv.org",
            "https://127.0.0.1",
            "https://arxiv.org@evil.com",
            "https://github.com.evil.com",
            "https://github.com:9000",
            "https://arxiv.org/?token=x",
        ):
            with self.assertRaises(PermissionError):
                validate(url)

    def test_quota(self):
        api = Resources(self.root, self.rec)
        api.remaining = 0
        approval = api.fetch("https://arxiv.org/")
        self.assertEqual(approval["status"], "pending")
        store.approve_approval(approval["approval_id"])
        with self.assertRaises(PermissionError):
            api.fetch("https://github.com/", approval_id=approval["approval_id"])

    def test_registration(self):
        _, names = build_server(self.rec, allow_proof=True, root=self.root)
        self.assertEqual(len(tools_for_role("main", names)), 7)
        self.assertFalse(any(x.endswith("dispatch_subagent") for x in names))
        self.assertFalse(
            any(x.endswith("run_code") for x in tools_for_role("literature", names))
        )
