"""카드 → 종목별 상세 페이지(/ipo/{slug}/) 링크 검증.

Run with: python3 tests/check_detail_links.py (Playwright + Chromium required)

확인 항목 (390x844 모바일)
- ipo/slugs.json 에 있는 종목: 오늘 청약·오늘 상장 카드, 전체 일정 카드, 주말 다음 주 미리보기의
  종목명이 그 종목 상세 페이지로 가는 링크(a.nm-link, href '/ipo/{slug}/')이고, 누르면 실제로 이동한다
- slugs.json 에 없는 종목: 링크가 아니라 글자로 남는다(404 방지)
- 카드의 '+ 내 청약 체크'·'공유' 버튼은 링크가 아니며, 눌러도 상세 페이지로 이동하지 않는다
- 종목명 옆 › 는 CSS(::after)라 종목명 텍스트·복사 내용에 섞이지 않는다
- 390px 에서 가로 스크롤이 생기지 않는다
"""

import functools
import http.server
import json
import os
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data.json").read_text())
SLUGS = json.loads((ROOT / "ipo" / "slugs.json").read_text())

KNOWN = "엔키화이트햇"          # slugs.json 에 있는 종목
UNKNOWN = "예제미상장"          # 아직 페이지가 없는 종목
KNOWN_HREF = "/ipo/" + SLUGS[KNOWN] + "/"

DAY = "2026-12-10"             # 목요일 — 오늘 청약·상장 카드
SAT = "2026-12-12"             # 토요일 — 다음 주 청약 미리보기


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def fixture():
    ipo = dict(DATA["ipo"])
    ipo["subscribe"] = [
        {"name": KNOWN, "market": "코스닥", "period": "12/9(수) ~ 12/10(목)",
         "dayBadge": "2일차 · 마감", "price": "10,000원", "priceNote": "확정",
         "brokers": "대신증권", "refund": "12/14(월)", "closeDate": DAY},
        {"name": UNKNOWN, "market": "코스닥", "period": "12/9(수) ~ 12/10(목)",
         "dayBadge": "2일차 · 마감", "price": "8,000원", "priceNote": "확정",
         "brokers": "한국투자증권", "refund": "12/14(월)", "closeDate": DAY},
    ]
    ipo["listing"] = {"name": KNOWN, "hasListing": True, "ipoPrice": "10,000원",
                      "openPrice": "12,000원", "openChange": "+20%",
                      "brokers": "대신증권", "code": "123456"}
    ipo["cancelled"] = []
    ipo["next"] = None
    ipo["upcoming"] = {
        "subscribe": [
            {"name": KNOWN, "start": "2026-12-14", "end": "2026-12-15",
             "refund": "2026-12-17", "price": "확정 10,000원", "brokers": "대신증권"},
            {"name": UNKNOWN, "start": "2026-12-14", "end": "2026-12-15",
             "refund": "2026-12-17", "price": "확정 8,000원", "brokers": "한국투자증권"},
        ],
        "listing": [],
        "windowLabel": "12/14(월)~12/18(금)",
    }
    return {**DATA, "ipo": ipo}


def tag(page, selector):
    return page.evaluate("s => { const e = document.querySelector(s); return e ? e.tagName.toLowerCase() : null; }", selector)


def href(page, selector):
    return page.evaluate("s => { const e = document.querySelector(s); return e ? e.getAttribute('href') : null; }", selector)


def check(browser, base):
    context = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data.json*", lambda route: route.fulfill(json=fixture()))
    page.route("https://**/*", lambda route: route.abort())
    page.add_init_script("""
        window.testFlow = {shared: null, copied: null};
        Object.defineProperty(navigator, 'clipboard', { value: {
          writeText: text => { testFlow.copied = text; return Promise.resolve(); }
        }});
        Object.defineProperty(navigator, 'share', {configurable: true, value: p => {
          testFlow.shared = {text: p.text};
          return Promise.resolve();
        }});
    """)

    # ── 오늘 요약 — 히어로 청약 카드 2장 + 상장 카드 ──────────────────
    page.goto(f"{base}/?date={DAY}")
    page.locator("#panel-today .hero").first.wait_for()

    heroes = page.locator("#panel-today .hero:not(.is-list)")
    assert heroes.count() == 2, heroes.count()
    assert tag(page, "#panel-today .hero:nth-of-type(1) .hname a") == "a"
    assert href(page, "#panel-today .hero:nth-of-type(1) .hname a") == KNOWN_HREF
    assert page.locator("#panel-today .hero:nth-of-type(1) .hname a").inner_text() == KNOWN
    # 표에 없는 종목은 링크가 아니라 글자
    assert page.locator("#panel-today .hero:nth-of-type(2) .hname a").count() == 0
    assert page.locator("#panel-today .hero:nth-of-type(2) .hname .hname-t").count() == 1
    # 상장 카드도 같은 종목 페이지로
    assert href(page, "#panel-today .hero.is-list .hname a") == KNOWN_HREF
    # 종목명 텍스트에 › 가 섞이지 않는다(CSS 로만 그린다)
    assert page.evaluate("document.querySelector('#panel-today .hname a').textContent.trim()") == KNOWN

    # 카드 버튼은 링크가 아니고, 눌러도 이동하지 않는다
    assert page.locator("#panel-today .hero .my-toggle").count() >= 1
    toggle = page.locator("#panel-today .hero").first.locator(".my-toggle")
    assert toggle.evaluate("el => el.tagName.toLowerCase()") == "button"
    toggle.click()
    page.wait_for_timeout(200)
    assert page.url.endswith(f"?date={DAY}"), page.url
    assert page.locator("#panel-today .hero").first.locator(".my-toggle.is-on").count() == 1
    page.locator("#panel-today .hero").first.locator(".my-toggle").click()
    page.wait_for_timeout(150)

    share_btn = page.locator("#panel-today .hero").first.locator(".card-share")
    assert share_btn.evaluate("el => el.tagName.toLowerCase()") == "button"
    share_btn.click()
    page.wait_for_timeout(200)
    assert page.url.endswith(f"?date={DAY}"), page.url
    assert page.evaluate("testFlow.shared && testFlow.shared.text") \
        and KNOWN_HREF.split('/')[2] in page.evaluate("testFlow.shared.text")

    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "detail-links-today.png"))

    # ── 종목명을 누르면 상세 페이지로 이동 ───────────────────────────
    page.locator("#panel-today .hero").first.locator(".hname a").click()
    page.wait_for_url(f"**{KNOWN_HREF}")
    page.locator("h1").first.wait_for()
    assert KNOWN in page.locator("h1").first.inner_text()
    assert page.locator('link[rel="canonical"]').get_attribute("href") == \
        "https://ipo.mydon.kr" + KNOWN_HREF
    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "detail-links-page.png"), full_page=True)
    page.go_back()
    page.locator("#panel-today .hero").first.wait_for()

    # ── 전체 일정 탭 — 목록 카드의 종목명 ────────────────────────────
    page.goto(f"{base}/?date={DAY}&tab=schedule")
    page.locator("#sch-subscribe .sc").first.wait_for()
    assert href(page, "#sch-subscribe .sc:nth-child(1) .sc-name") == KNOWN_HREF
    assert tag(page, "#sch-subscribe .sc:nth-child(1) .sc-name") == "a"
    assert tag(page, "#sch-subscribe .sc:nth-child(2) .sc-name") == "span"
    assert page.locator("#sch-subscribe .sc:nth-child(1) .sc-name").inner_text() == KNOWN
    assert page.locator("#sch-subscribe .sc:nth-child(1) .my-toggle").evaluate("el => el.tagName.toLowerCase()") == "button"
    assert page.locator("#sch-subscribe .sc:nth-child(1) .card-share").evaluate("el => el.tagName.toLowerCase()") == "button"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "detail-links-schedule.png"), full_page=True)

    # ── 주말 다음 주 청약 미리보기 ───────────────────────────────────
    page.goto(f"{base}/?date={SAT}")
    page.locator("#hero-weekend #wk-list").wait_for()
    assert href(page, "#wk-list .wk-i:nth-child(1) .wk-name") == KNOWN_HREF
    assert tag(page, "#wk-list .wk-i:nth-child(2) .wk-name") == "b"
    assert page.locator("#hero-weekend .wk-toggle, #hero-weekend .my-toggle").first.evaluate("el => el.tagName.toLowerCase()") == "button"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "detail-links-weekend.png"))

    assert not errors, errors
    context.close()


def main():
    handler = functools.partial(Quiet, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as play:
                binary = os.environ.get("CHROMIUM_EXECUTABLE")
                browser = play.chromium.launch(**({'executable_path': binary} if binary else {}))
                check(browser, f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
    print("Detail link checks passed (390px, hero/listing/schedule/weekend, unknown name safe, buttons unaffected).")


if __name__ == "__main__":
    main()
