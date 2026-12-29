"""Chrome 冒烟。使用临时数据库和独立浏览器上下文，不访问外部站点。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from server import make_server


def check(browser, url, width, height, output):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(url)
    ids = page.locator("#orders .id")
    expect(ids).to_have_text([f"QY-{n}" for n in range(1024, 1000, -1)])
    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
        raise ValueError("页面横向溢出")
    if output:
        page.screenshot(path=output / f"orders-{width}.png")
    page.locator('[data-status="待配送"]').first.click()
    expect(ids).to_have_count(8)
    search = page.locator("#keyword")
    search.fill("QY-1024")
    expect(ids).to_have_text(["QY-1024"])
    page.locator("#orders .details").click()
    expect(page.locator("dialog .id")).to_have_text("QY-1024")
    page.get_by_role("button", name="返回列表").click()
    expect(ids).to_have_text(["QY-1024"])
    search.fill("不存在")
    expect(ids).to_have_count(0)
    page.locator("#reset").click()
    expect(ids).to_have_count(24)
    page.close()
    print(f"Chrome {browser.version} {width}x{height} 通过")


def main(output):
    with TemporaryDirectory() as tmp, make_server(tmp) as server, sync_playwright() as pw:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            browser = pw.chromium.launch(channel="chrome")
            for width, height in [(1280, 800), (390, 844)]:
                check(browser, f"http://127.0.0.1:{server.server_port}", width, height, output)
            browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    main(parser.parse_args().screenshots)
