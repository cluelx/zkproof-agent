"""Small real public API checks. No external code execution."""

from src.resources import Resources
from src.workspace import workspace
from src.tools.definitions import Recorder
from src import store


def main():
    store.init_db()
    api = Resources(workspace("public_smoke"), Recorder("public_smoke", "main"))
    failed = []
    for src, q in [
        ("iacr", "zkGPT"),
        ("openalex", "zkGPT"),
        ("work", "W7165433366"),
        ("citing", "W7165433366"),
        ("arxiv", "zkml"),
        ("github", "zkml"),
        ("hf", "mnist"),
        ("zenodo", "zkml"),
    ]:
        try:
            r = api.search(src, q, 2)
            assert r["items"]
            print(src, r["source"]["bytes"], str(r["items"])[:280], flush=True)
        except Exception as e:
            failed.append((src, str(e)))
    for url in [
        "https://eprint.iacr.org/2025/1184",
        "https://www.usenix.org/system/files/usenixsecurity25-qu-zkgpt.pdf",
        "https://arxiv.org/pdf/2607.08095v1",
        "https://ddkang.github.io/papers/2024/zkml-eurosys.pdf",
        "https://zenodo.org/api/records/21266805/files/zk_cost_aware_model_training_report.pdf/content",
        "https://codeload.github.com/octocat/Hello-World/zip/refs/heads/master",
        "https://huggingface.co/datasets/ylecun/mnist/resolve/main/README.md",
        "https://huggingface.co/datasets/lhoestq/demo1/resolve/main/data/train.csv",
    ]:
        try:
            r = api.fetch(url)
            if ".pdf" in url:
                assert r["pages"] and r["text"]
            print(
                url,
                r["bytes"],
                r.get("pages"),
                str(r.get("text", ""))[:150],
                flush=True,
            )
            if "codeload" in url:
                assert api.fetch(
                    url, member=next(n for n in r["files"] if n.endswith("README"))
                )["text"]
            assert api.fetch(url)["cached"]
        except Exception as e:
            failed.append((url, str(e)))
    print("failures", failed)
    assert not failed


if __name__ == "__main__":
    main()
