"""用 Playwright 打开本地 Streamlit 工作台并截图（界面验收）。"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8517"
OUT = Path(__file__).resolve().parent.parent / "artifacts"
OUT.mkdir(exist_ok=True)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until="networkidle", timeout=60_000)
        page.wait_for_selector("text=ZKML 科研 Agent", timeout=60_000)
        page.wait_for_timeout(2500)
        page.screenshot(path=str(OUT / "ui_home.png"), full_page=True)

        # 切到「证明实验」标签，检查模板与审批区域
        page.get_by_role("tab", name="证明实验").click()
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "ui_proof.png"), full_page=True)

        page.get_by_role("tab", name="报告与导出").click()
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / "ui_export.png"), full_page=True)

        body = page.inner_text("body")
        browser.close()

    print("page errors:", errors)
    for token in ("ZKML 科研 Agent", "案例A", "案例B", "2x2 矩阵乘法"):
        print(f"contains {token!r}:", token in body)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
