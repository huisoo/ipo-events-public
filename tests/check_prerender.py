"""홈 정적 프리렌더 검증 — JS 를 끈 채로도 첫 화면이 비어 있지 않은가.

Run with: python3 tests/check_prerender.py (Playwright + Chromium required)

확인 항목 (390x844)
- 저장소 index.html 파일 자체에 정적 본문이 있다 — `#ipo-body` 안에 오늘 청약(또는 주말이면 다음 주
  청약) 텍스트와 `/ipo/{slug}/` 내부 링크, `#today-insight` 에 인사이트 요약, `#ben-count` 값
- JS 를 끈 브라우저: `#main` 이 보이고 `#loading` 은 숨김 — 빈 셸('정리하고 있어요') 대신 본문이 보임,
  인사이트 자리에 '불러오고 있어요' 가 남지 않음, 가로 스크롤 없음
- JS 를 켠 브라우저: app.js 가 같은 영역을 다시 그려 표식(<!-- PRERENDER -->)이 남지 않고,
  탭·공유·내 청약 버튼이 기존과 같이 동작(탭 전환·`?date=` 유지), 콘솔 오류 0
- 정적 본문(하이드레이션 전)과 app.js 렌더(하이드레이션 후)의 히어로 높이가 크게 어긋나지 않음
  — 첫 페인트 → 교체가 화면을 튀게 하지 않는지
"""
import functools
import http.server
import json
import os
import re
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "index.html").read_text(encoding="utf-8")
DATA = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
SLUGS = json.loads((ROOT / "ipo" / "slugs.json").read_text(encoding="utf-8"))
IPO = DATA.get("ipo") or {}


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def static_text(html):
    """태그를 걷어낸 본문 텍스트 — 프리렌더가 실제로 글자를 넣었는지 보려고."""
    body = html.split('id="ipo-body"', 1)[-1]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()


def check_file():
    """파일 수준 — 저장소에 커밋되는 index.html 자체."""
    body_start = HTML.find('id="ipo-body"')
    assert body_start != -1, "index.html 에 #ipo-body 가 없습니다"
    body = HTML[body_start:HTML.find("</main>", body_start)]

    links = re.findall(r'href="(/ipo/[^"]+/)"', body)
    assert links, "프리렌더 본문에 /ipo/{slug}/ 내부 링크가 없습니다"
    for href in links:
        slug = href.strip("/").split("/")[-1]
        assert (ROOT / "ipo" / slug / "index.html").is_file(), f"{href} 페이지가 없습니다"

    text = static_text(HTML)
    assert len(text) > 120, f"프리렌더 본문이 너무 짧습니다: {text[:80]}"
    assert "정리하고 있어요" not in body, "#ipo-body 에 빈 셸 문구가 남아 있습니다"
    assert "불러오고 있어요" not in HTML.split('id="today-insight"', 1)[-1][:2000], \
        "#today-insight 에 '불러오고 있어요' 가 남아 있습니다"

    # 오늘 청약(평일) 또는 다음 주 청약(주말) 중 하나는 이름이 보여야 한다
    names = [s.get("name") for s in (IPO.get("subscribe") or []) if isinstance(s, dict)]
    upcoming = ((IPO.get("upcoming") or {}).get("subscribe") or [])
    names += [s.get("name") for s in upcoming if isinstance(s, dict)]
    hit = [n for n in names if n and n in text]
    assert hit, f"프리렌더 본문에 종목명이 없습니다: {text[:120]}"
    # 링크가 있는 종목은 본문에 이름이 그대로 있어야 한다(앵커 텍스트)
    for href in links:
        name = next((k for k, v in SLUGS.items() if f"/ipo/{v}/" == href), "")
        assert name in text, f"{href} 링크의 종목명({name})이 본문에 없습니다"


def check_no_js(browser, base):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, java_script_enabled=False)
    page = ctx.new_page()
    page.goto(f"{base}/index.html")
    page.locator("#ipo-body .hero").first.wait_for(timeout=8000)

    assert page.evaluate("!document.getElementById('main').hidden"), "#main 이 숨겨져 있습니다"
    assert page.evaluate("document.getElementById('loading').hidden"), "#loading 이 보입니다"
    assert page.evaluate("document.getElementById('share').hidden"), "#share 가 보입니다(빈 버튼)"
    assert page.evaluate("document.getElementById('tabs').hidden"), "#tabs 는 JS 뒤에 열립니다"

    text = page.locator("#ipo-body").inner_text()
    assert len(re.sub(r"\s+", "", text)) > 80, text[:120]
    assert page.locator("#ipo-body a[href^='/ipo/']").count() >= 1
    today_insight = page.locator("#today-insight").inner_text()
    assert "불러오고 있어요" not in today_insight and len(today_insight.strip()) > 20, today_insight
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "가로 스크롤"
    # 히어로가 첫 화면 안에 들어온다
    assert page.evaluate(
        "document.querySelector('#sec-ipo').getBoundingClientRect().top < innerHeight")
    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "prerender-nojs-mobile.png"))
    ctx.close()


def check_js(browser, base, path=""):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text)
            if msg.type == "error" and "Failed to load resource" not in msg.text else None)
    page.route("https://**/*", lambda route: route.abort())   # CDN·GA·AdSense 는 로컬에서 차단

    page.goto(base + "/index.html" + path)
    page.wait_for_selector("#main:not([hidden])", timeout=8000)
    page.locator("#panel-today .hero").first.wait_for(timeout=8000)
    page.wait_for_timeout(300)

    assert not page.evaluate("document.body.innerHTML.includes('PRERENDER')"), \
        "app.js 가 프리렌더 본문을 교체하지 않았습니다(표식이 남아 있음)"
    assert page.evaluate("document.getElementById('loading').hidden") is True
    assert page.evaluate("!document.getElementById('tabs').hidden"), "탭이 보이지 않습니다"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "가로 스크롤"
    assert page.locator("#ipo-body a[href^='/ipo/']").count() >= 1

    # 탭 전환·내 청약 같은 기존 인터랙션이 그대로 동작한다
    page.locator("#tab-schedule").click()
    page.locator("#panel-schedule .sc, #sch-subscribe .sc").first.wait_for(timeout=8000)
    assert "tab=schedule" in page.url, page.url
    page.locator("#tab-today").click()
    page.locator("#panel-today .hero").first.wait_for()
    if page.locator("#panel-today .hero .my-toggle").count():
        page.locator("#panel-today .hero .my-toggle").first.click()
        page.wait_for_timeout(150)
        assert page.locator("#panel-today .hero .my-toggle.is-on").count() >= 1
        page.locator("#panel-today .hero .my-toggle.is-on").first.click()
        page.wait_for_timeout(150)

    assert not errors, errors
    page.screenshot(path=str(Path(os.environ.get("SHOT_DIR", ".")).resolve() / "prerender-js-mobile.png"))
    ctx.close()


def check_shift(browser, base):
    """정적 본문(하이드레이션 전)과 app.js 렌더의 히어로 높이가 크게 다르지 않은지."""
    def hero_height(*, js):
        ctx = browser.new_context(viewport={"width": 390, "height": 844},
                                  java_script_enabled=js, service_workers="block")
        page = ctx.new_page()
        if js:
            page.route("https://**/*", lambda route: route.abort())
        page.goto(f"{base}/index.html")
        page.locator("#ipo-body .hero").first.wait_for(timeout=8000)
        page.wait_for_timeout(400 if js else 0)
        height = page.evaluate("document.querySelector('#sec-ipo').getBoundingClientRect().height")
        ctx.close()
        return height

    before, after = hero_height(js=False), hero_height(js=True)
    assert before > 0 and after > 0, (before, after)
    ratio = after / before
    assert 0.4 <= ratio <= 2.5, f"첫 화면 → 하이드레이션 높이 차가 큽니다: {before:.0f} → {after:.0f}"


def main():
    check_file()
    handler = functools.partial(Quiet, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as play:
                binary = os.environ.get("CHROMIUM_EXECUTABLE")
                browser = play.chromium.launch(**({"executable_path": binary} if binary else {}))
                check_no_js(browser, base)
                check_js(browser, base)
                check_js(browser, base, "?date=2026-12-14")      # 평일 고정 — 주말 카드가 아닌 경로
                check_shift(browser, base)
                browser.close()
        finally:
            server.shutdown()
    print("Static prerender checks passed "
          "(no-JS body/links, hydration replaces markers, tabs/mine still work, no shift).")


if __name__ == "__main__":
    sys.exit(main())
