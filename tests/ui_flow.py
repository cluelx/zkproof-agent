"""界面验收（不调用模型）：加载历史会话 → 看回答与卡片 → 切到证据页。

只读历史会话，因此零模型成本；页面报错会被捕获并判失败。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8517"
OUT = Path(__file__).resolve().parent.parent / "artifacts"


def main() -> int:
    errors: list[str] = []
    checks: dict[str, bool] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 1250})
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until="networkidle", timeout=90_000)
        page.wait_for_selector("text=直接问，不用挑案例", timeout=90_000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "ui2_idle.png"), full_page=True)
        checks["空状态引导"] = True

        target = page.get_by_role("button", name=re.compile("我们的科研项目主要在研究什么"))
        if target.count():
            target.first.click()
            page.wait_for_timeout(4000)
        body = page.inner_text("body")
        checks["加载历史会话"] = ("结论" in body) and ("历史摘要" in body)
        checks["显示真实数值"] = ("13.78" in body) or ("1782" in body)
        page.screenshot(path=str(OUT / "ui2_chat.png"), full_page=True)

        page.get_by_role("tab", name="证据与图表").click()
        page.wait_for_timeout(2500)
        page.screenshot(path=str(OUT / "ui2_evidence.png"), full_page=True)

        page.get_by_role("tab", name="对话与工具").click()
        page.wait_for_timeout(800)
        proof_conv = page.get_by_role("button", name=re.compile("帮我做一个 2x2"))
        if proof_conv.count():
            proof_conv.first.click()
            page.wait_for_timeout(4000)
        body2 = page.inner_text("body")
        checks["证明卡片"] = ("PASS" in body2) and ("verify" in body2.lower())
        page.screenshot(path=str(OUT / "ui2_proof.png"), full_page=True)

        browser.close()

    print("page errors:", errors)
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if (not errors and all(checks.values())) else 1


if __name__ == "__main__":
    sys.exit(main())
