"""在已启动的本机订单应用上验收金额排序，仅读取 HTTP 响应和页面。"""
import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def local_origin(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https")
            or parts.hostname not in ("127.0.0.1", "localhost", "::1")
            or parts.username is not None or parts.path not in ("", "/")
            or parts.query or parts.fragment):
        raise ValueError("请提供本机应用根地址，例如 http://127.0.0.1:8765")
    host = "[::1]" if parts.hostname == "::1" else parts.hostname
    default = 443 if parts.scheme == "https" else 80
    suffix = "" if parts.port in (None, default) else f":{parts.port}"
    return f"{parts.scheme}://{host}{suffix}"


def read_orders(request, origin):
    response = request.get(origin + "/api/orders", max_redirects=0, timeout=5000)
    require(response.ok, f"读取订单失败，HTTP {response.status}")
    orders = response.json()["orders"]
    cents = [order["total_cents"] for order in orders]
    require(all(type(value) is int for value in cents), "金额必须是整数分")
    require(len({o["id"] for o in orders}) == len(orders), "接口返回的订单号重复")
    require(1 < len(set(cents)) < len(orders), "样本需同时包含同价和不同价的订单")
    return orders


def fields(order):
    yuan, fen = divmod(order["total_cents"], 100)
    return [order["id"], f"¥{yuan}.{fen:02}", order["customer"], order["time"],
            order["status"], f'{order["product"]}×{order["quantity"]}']


def check_rows(rows, expected):
    # 按可见行的 DOM 顺序读回每个字段，避免仅移动金额或只更新表头也能通过。
    actual = rows.evaluate_all("""rows => rows.map(row =>
        ['.id', '.amount', '.customer', '.time', '.badge', '.product'].map(selector => {
            const cell = row.querySelector(selector);
            if (!cell || (['.id', '.amount'].includes(selector) && !cell.checkVisibility()))
                return null;
            return selector === '.product' ? cell.innerText.replace(/\\s/g, '') : cell.innerText.trim();
        }))""")
    require(len(actual) == len(expected), f"预期 {len(expected)} 行，实际 {len(actual)} 行")
    for index, (row, order) in enumerate(zip(actual, expected), 1):
        require(row == fields(order), f"第 {index} 行预期 {fields(order)}，实际 {row}")
    return [row[0] for row in actual]


def inspect_button(page, button, state):
    require(button.count() == 1, "找不到唯一可用的订单金额排序按钮")
    box = button.bounding_box()
    width = page.viewport_size["width"]
    require(box and box["x"] >= 0 and box["x"] + box["width"] <= width, "排序按钮超出视口")
    require(button.is_enabled(), "排序按钮不可操作")
    # 支持按钮名称、关联说明、表头 aria-sort 和动态播报区域。
    label = button.aria_snapshot() + " " + button.evaluate("""element => [
        document.querySelector('th.amount[aria-sort]')?.getAttribute('aria-sort'),
        element.getAttribute('aria-sort'),
        element.getAttribute('aria-description'),
        ...(element.getAttribute('aria-describedby') || '').split(' ').map(
            id => id && document.getElementById(id)?.textContent),
        ...Array.from(document.querySelectorAll('[role=status], [aria-live]'),
            node => node.textContent.trim())
    ].filter(Boolean).join(' ')""")
    patterns = {"original": "原|默认|未排序|不排序|无排序|none",
                "ascending": "升序|递增|低[到至]高|小[到至]大|ascending",
                "descending": "降序|递减|高[到至]低|大[到至]小|descending"}
    require(re.search(patterns[state], label), f"读屏信息缺少当前顺序 {state}，实际 {label}")
    return label


def observe_click(button):
    # 在真实点击冒泡到窗口时取样。等 Playwright 的 click 返回再看，会漏掉延迟渲染。
    return button.evaluate_handle("""button => {
        function appearance(target) {
            return [target?.outerHTML, document.querySelector('th.amount')?.getAttribute('aria-sort')];
        }
        const trace = {before: appearance(button)};
        window.addEventListener('click', event => {
            if (!event.isTrusted || !event.composedPath().includes(button)) return;
            const current = button.isConnected ? button :
                [...document.querySelectorAll('button, [role=button]')].find(node =>
                    node.checkVisibility() && /金额/.test(node.getAttribute('aria-label') || node.innerText));
            trace.after = appearance(current);
            trace.ids = [...document.querySelectorAll('#orders tr')].filter(row => row.checkVisibility())
                .map(row => row.querySelector('.id')?.innerText.trim());
        }, {once: true});
        return trace;
    }""")


def exercise(page, origin, orders, report, screenshots):
    mobile = page.viewport_size["width"] == 390
    rows = page.locator("#orders tr:visible")
    sort = page.get_by_role("button", name=re.compile("金额"))
    keyword = page.get_by_role("searchbox")
    pending_button = page.get_by_role("button", name="待配送", exact=True)
    all_button = page.get_by_role("button", name="全部", exact=True)
    ascending = sorted(orders, key=lambda order: order["total_cents"])
    descending = sorted(orders, key=lambda order: order["total_cents"], reverse=True)
    pending_original = [o for o in orders if o["status"] == "待配送"]
    pending = [o for o in ascending if o["status"] == "待配送"]
    pending_desc = [o for o in descending if o["status"] == "待配送"]
    matches = [o for o in pending if "林" in o["customer"]]
    require(1 < len(matches) < len(pending) < len(orders), "样本缺少可组合筛选的订单")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def click(button):
        if mobile:
            button.tap()
        else:
            button.click()

    def check(name, expected, capture=False):
        report["step"] = name
        require(not errors, f"页面异常 {errors}")
        require(page.evaluate("width => innerWidth === width && document.documentElement.scrollWidth <= width",
                              report["width"]), "页面超出指定视口宽度")
        ids = check_rows(rows, expected)
        if capture:
            report["orders"][name] = ids
            if screenshots:
                save_screen(page, report, screenshots, name)
        report["checks"].append(name)

    def sort_once(name, state, expected, capture=False):
        report["step"] = name
        trace = observe_click(sort)
        try:
            click(sort)
            event = trace.json_value()
        finally:
            trace.dispose()
        require("after" in event, "未观察到金额按钮的真实点击事件")
        require(event["ids"] == [o["id"] for o in expected],
                f"点击事件结束前行序未更新，实际 {event['ids']}")
        require(event["before"] != event["after"] and event["after"][0], "点击事件结束前按钮未更新")
        require(event["after"][0] == sort.evaluate("node => node.outerHTML"), "按钮在点击事件结束后才完成更新")
        label = inspect_button(page, sort, state)
        report["labels"].setdefault(state, label)
        check(name, expected, capture)

    page.goto(origin)
    rows.first.wait_for()
    check("original", orders, True)
    report["step"] = "button-original"
    report["labels"]["original"] = inspect_button(page, sort, "original")
    images = {sort.screenshot()}
    for state, expected in [("ascending", ascending), ("descending", descending)]:
        sort_once(state, state, expected, True)
        images.add(sort.screenshot())
    require(len(images) == 3, "排序按钮未呈现三种可区分的状态")
    require(len(set(report["labels"].values())) == 3, "读屏不能区分三种排序状态")
    sort_once("restored", "original", orders)

    click(pending_button)
    check("subset", pending_original)
    sort_once("subset-ascending", "ascending", pending)
    sort_once("subset-descending", "descending", pending_desc)
    sort_once("subset-restored", "original", pending_original)
    click(all_button)
    check("full-restored", orders)

    page.reload()
    rows.first.wait_for()
    report["step"] = "keyboard"
    for _ in range(32):
        page.keyboard.press("Tab")
        if sort.evaluate("button => button === document.activeElement"):
            break
    else:
        raise AssertionError("Tab 无法到达金额排序按钮")
    page.keyboard.press("Enter")
    check("enter", ascending)

    click(pending_button)
    check("status", pending)
    keyword.fill("林")
    check("search", matches)
    click(rows.first.get_by_role("button", name=re.compile("详情")))
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    check_rows(dialog, matches[:1])
    click(dialog.get_by_role("button", name="返回列表"))
    dialog.wait_for(state="hidden")
    check("back", matches)
    keyword.fill("")
    check("clear-search", pending)
    click(all_button)
    check("all", ascending)
    keyword.fill("没有这笔订单")
    page.locator("#reset").wait_for()
    check("empty", [])
    sort_once("empty-sorted", "descending", [], True)
    keyword.fill("")
    check("recovered", descending)
    click(pending_button)
    check("descending-status", pending_desc)
    keyword.fill("没有这笔订单")
    check("empty-with-status", [])
    report["step"] = "reset-filters"
    click(page.get_by_role("button", name="清空筛选"))
    require(keyword.input_value() == "" and all_button.get_attribute("aria-pressed") == "true",
            "清空筛选后仍有状态或关键词限制")
    inspect_button(page, sort, "descending")
    check("reset-filters", descending)
    sort.press("Space")
    check("space", orders)
    sort_once("before-refresh", "ascending", ascending)
    page.reload()
    rows.first.wait_for()
    check("refresh", orders)

    report["step"] = "load-failure"
    page.route("**/api/orders", lambda route: route.abort(), times=1)
    page.reload()
    retry = page.get_by_role("button", name="重新加载")
    retry.wait_for()
    require(sort.count() == 1 and sort.is_disabled(), "首次加载失败时排序应禁用")
    check("load-failure", [])
    report["step"] = "retry"
    click(retry)
    rows.first.wait_for()
    check("retry", orders)
    sort_once("after-retry", "ascending", ascending)
    report["step"] = "retry-status"
    click(pending_button)
    check("retry-status", pending)
    report["step"] = "retry-search"
    keyword.fill("林")
    check("retry-search", matches)
    keyword.fill("")

    report["step"] = "empty-api"
    page.route("**/api/orders", lambda route: route.fulfill(json={"orders": []}), times=1)
    page.reload()
    page.get_by_text("暂无订单", exact=True).wait_for()
    inspect_button(page, sort, "original")
    check("empty-api", [])
    for state in ("ascending", "descending", "original"):
        sort_once(f"empty-api-{state}", state, [])
    del report["step"]


def save_screen(page, report, directory, name):
    path = directory / f'{report["width"]}-{name}.png'
    page.screenshot(path=path, full_page=True)
    report["screenshots"].append(str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="本机应用根地址")
    parser.add_argument("--screenshots", type=Path, help="保存页面截图的目录")
    args = parser.parse_args()
    result = {"ok": False, "views": []}
    try:
        origin = local_origin(args.url)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            orders = read_orders(playwright.request.new_context(), origin)
            for width, height in [(1280, 800), (390, 844)]:
                report = {"width": width, "height": height, "checks": [],
                          "orders": {}, "labels": {}, "screenshots": []}
                result["views"].append(report)
                page = browser.new_page(viewport={"width": width, "height": height},
                                        has_touch=width == 390, is_mobile=width == 390,
                                        service_workers="block")
                page.set_default_timeout(5000)
                page.context.route("**/*", lambda route: route.continue_()
                                   if route.request.method == "GET" and route.request.url.startswith(origin + "/")
                                   else route.abort())
                try:
                    exercise(page, origin, orders, report, args.screenshots)
                except Exception as exc:
                    report["error"] = str(exc)
                    if args.screenshots:
                        save_screen(page, report, args.screenshots, "failure")
                finally:
                    page.close()
            browser.close()
        result["ok"] = all("error" not in view for view in result["views"])
    except Exception as exc:
        result["error"] = str(exc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if "error" in result else int(not result["ok"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
