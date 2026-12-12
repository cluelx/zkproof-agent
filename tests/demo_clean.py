"""Run on an isolated local copy. No live model or network."""
from pathlib import Path
import shutil,subprocess,sys,tempfile

def main():
    with tempfile.TemporaryDirectory(dir=Path("artifacts").resolve()) as tmp:
        dest=Path(tmp)
        for item in ["src","research_skills","tests","tools_proof/node_modules","tools_proof/work","artifacts/runtime/node_modules/node-linux-x64/bin"]:
            shutil.copytree(item,dest/item,ignore=shutil.ignore_patterns("__pycache__"))
        for item in [Path("app.py"),Path("tools_proof/package-lock.json"),*Path.cwd().glob("ZKML*.md")]:
            shutil.copyfile(item,dest/item.relative_to(Path.cwd()) if item.is_absolute() else dest/item)
        def run(*args):
            subprocess.run([sys.executable,"-X","utf8",*args],cwd=dest,check=True)
        run("-c","from streamlit.testing.v1 import AppTest; a=AppTest.from_file('app.py',default_timeout=30).run();assert not a.exception;print('blank UI OK')")
        run("-m","tests.demo_proof")
        run("-m","tests.demo_multi")
        assert not (dest/"data/processed/knowledge.db").exists()
        assert not (dest/"data/processed/zkml.duckdb").exists()
        run("-m","unittest","tests.test_research","tests.test_demo")
        run("-m","src.data_pipeline.build")  # legacy fixtures only, after blank checks
        run("-m","tests.run_offline_tests")

if __name__=="__main__":main()

