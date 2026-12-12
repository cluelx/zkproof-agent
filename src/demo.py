"""Conversation-local evidence and curated methods. No global project settings."""

import hashlib, json
import re
from .config import ARTIFACTS, ROOT

SKILLS = ("research-planning", "literature-review", "circuit-development")


def skill(name):
    if name not in SKILLS:
        raise ValueError(name)
    return {"method": (ROOT / "research_skills" / name / "SKILL.md").read_text("utf8")}


def jobs(cid):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid):
        raise ValueError("invalid conversation")
    base = ARTIFACTS / "jobs" / cid
    for f in sorted(base.glob("*/run.json"), reverse=True):
        if f.resolve() != f.absolute() or f.stat().st_nlink != 1:
            continue
        try:
            r = json.loads(f.read_text("utf8"))
        except (OSError, ValueError):
            continue
        if r.get("snapshot", r).get("workspace") != cid:
            continue
        yield f.parent, r


def artifacts(cid):
    for folder, r in jobs(cid):
        for f in folder.iterdir():
            if not f.is_file() or f.resolve() != f.absolute() or f.stat().st_nlink != 1:
                continue
            yield (
                f,
                dict(
                    artifact_id=folder.name + "/" + f.name,
                    conv_id=cid,
                    task_id=r.get("task_id"),
                    run_id=folder.name,
                    bytes=f.stat().st_size,
                    sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
                    created=r["ended"],
                    type=f.suffix,
                    source="isolation",
                    exit_code=r["exit_code"],
                ),
            )


def metrics(cid):
    import polars as pl
    import duckdb

    rows = []
    for folder, r in jobs(cid):
        for s in r.get("steps", []) or [
            dict(
                stage="program",
                elapsed_ms=round((r["ended"] - r["started"]) * 1000),
                rc=r["exit_code"],
            )
        ]:
            rows.append(
                dict(
                    run_id=folder.name,
                    stage=s["stage"],
                    elapsed_ms=s["elapsed_ms"],
                    rc=s["rc"],
                    verdict=s.get("verdict"),
                    proof_bytes=r.get("proof_bytes"),
                    success=r["exit_code"] == 0,
                )
            )
    if not rows:
        return dict(count=0, rows=[])
    base = ARTIFACTS / "jobs" / cid
    file = base / "metrics.parquet"
    pl.DataFrame(rows, infer_schema_length=None).write_parquet(file)
    with duckdb.connect() as db:
        frame = db.execute(
            "select * from read_parquet(?) order by run_id,stage", [str(file)]
        ).fetchall()
        keys = [x[0] for x in db.description]
    csv = base / "metrics.csv"
    pl.read_parquet(file).write_csv(csv)
    return dict(
        count=len(frame),
        rows=[dict(zip(keys, x)) for x in frame[:32]],
        export="metrics.csv",
    )


def preview(svg):
    import xml.etree.ElementTree as ET
    import resvg_py

    if len(svg) > 1500000 or b"<!" in svg:
        raise ValueError("不支持声明或超大 SVG")
    tree = ET.fromstring(svg.decode("utf8"))
    for node in tree.iter():
        if node.tag.split("}")[-1].lower() in (
            "script",
            "image",
            "foreignobject",
            "use",
            "feimage",
            "style",
        ):
            raise ValueError("SVG 含嵌入资源或样式块")
        for key, value in node.attrib.items():
            if key.lower().endswith("href") or "url(" in value.lower():
                raise ValueError("SVG 外部引用")
    return resvg_py.svg_to_bytes(
        svg_string=ET.tostring(tree, encoding="unicode"), width=900, height=600
    )
